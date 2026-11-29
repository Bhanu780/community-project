"""Video -> ordered steps. Uses Claude (vision) when a key is set, else a transcript heuristic."""
from __future__ import annotations

import logging
import re
import traceback
from pathlib import Path

from . import config, db, llm
from .models import Plan, Step
from .video import Frame, VideoBundle, extract_frames, fetch_youtube, video_duration, whisper_transcribe

log = logging.getLogger("saksham.extract")


def run_youtube_job(plan_id: str, url: str, site_hint: str, transcript: list[dict] | None = None) -> None:
    plan = db.get_plan(plan_id)
    assert plan

    def progress(msg: str) -> None:
        plan.progress = msg
        db.save_plan(plan)

    try:
        bundle = fetch_youtube(url, plan_id, progress, transcript)
        _finish(plan, bundle, site_hint, progress)
    except Exception as e:
        log.error("job %s failed: %s", plan_id, traceback.format_exc())
        plan.status, plan.error, plan.progress = "error", str(e), ""
        db.save_plan(plan)


def run_upload_job(plan_id: str, video_path: Path, captions: list[dict] | None, site_hint: str) -> None:
    plan = db.get_plan(plan_id)
    assert plan

    def progress(msg: str) -> None:
        plan.progress = msg
        db.save_plan(plan)

    try:
        b = VideoBundle(title=plan.title, upload_date=plan.video_date, video_path=video_path)
        b.duration = video_duration(video_path)
        progress("Sampling key frames")
        b.frames = extract_frames(video_path, plan_id, b.duration)
        if captions:
            b.transcript = captions
        else:
            progress("Transcribing speech (Whisper)")
            t = whisper_transcribe(video_path)
            if t is None:
                b.warnings.append("No captions uploaded and faster-whisper not installed: using frames only")
            else:
                b.transcript = t
        _finish(plan, b, site_hint, progress)
    except Exception as e:
        log.error("upload job %s failed: %s", plan_id, traceback.format_exc())
        plan.status, plan.error, plan.progress = "error", str(e), ""
        db.save_plan(plan)


def _finish(plan: Plan, b: VideoBundle, site_hint: str, progress) -> None:
    plan.title = b.title or plan.title
    plan.video_date = b.upload_date or plan.video_date
    plan.transcript = b.transcript
    plan.warnings = list(b.warnings)
    steps: list[Step] = []
    llm_error = ""
    if config.llm_available():
        progress(f"Extracting steps with {config.CLAUDE_MODEL}")
        try:
            out = llm.extract_steps(plan.title, plan.video_date, b.transcript, b.frames, site_hint)
            steps = _steps_from_llm(out.get("steps", []), b.frames)
            plan.extractor = f"claude:{config.CLAUDE_MODEL}"
            if not site_hint and out.get("target_site"):
                plan.target_site = out["target_site"]
        except Exception as e:
            llm_error = _friendly_llm_error(e)
            plan.warnings.append(f"Claude extraction failed ({llm_error}); used the offline heuristic")
            log.warning("llm extraction failed: %s", traceback.format_exc())
    if not steps:
        progress("Extracting steps (offline heuristic)")
        steps = heuristic_steps(b.transcript, b.frames)
        plan.extractor = "heuristic"
        if not config.llm_available():
            plan.warnings.append("No ANTHROPIC_API_KEY set: steps came from the transcript heuristic, not the vision model")
    if not steps and llm_error:
        raise RuntimeError(f"Claude couldn't extract the steps: {llm_error}")
    if not steps:
        text = " ".join(s["text"] for s in b.transcript)
        if text and sum(c.isascii() for c in text) < 0.7 * len(text) and not config.llm_available():
            raise RuntimeError(
                "No steps found: the narration isn't in English and YouTube couldn't translate it. "
                "The offline heuristic only understands English, so add ANTHROPIC_API_KEY to backend/.env "
                "(Claude reads any language and the video frames)."
            )
        if not b.transcript and not config.llm_available():
            raise RuntimeError("No transcript, and without ANTHROPIC_API_KEY frames alone can't be turned into steps.")
        raise RuntimeError("No UI steps found in this video. Is it a screen-recorded how-to tutorial?")
    plan.steps = steps
    if site_hint:
        plan.target_site = site_hint
    plan.status, plan.progress = "ready", ""
    db.save_plan(plan)


def _friendly_llm_error(e: Exception) -> str:
    """Turn common Anthropic API errors into something a user can act on."""
    msg = str(e)
    if "credit balance is too low" in msg:
        return "your Anthropic account has no API credits. Add credits at console.anthropic.com → Plans & Billing"
    if "authentication_error" in msg or "invalid x-api-key" in msg or "401" in msg[:20]:
        return "the API key was rejected. Check ANTHROPIC_API_KEY in backend/.env"
    if "rate_limit" in msg or "429" in msg[:20]:
        return "rate limited by the Anthropic API. Wait a minute and try again"
    if "overloaded" in msg or "529" in msg[:20]:
        return "the Anthropic API is overloaded right now. Try again shortly"
    return msg[:300]


def _nearest_frame(frames: list[Frame], t: float | None) -> Frame | None:
    if not frames:
        return None
    if t is None:
        return None
    return min(frames, key=lambda f: abs(f.timestamp - t))


def _steps_from_llm(raw: list[dict], frames: list[Frame]) -> list[Step]:
    steps = []
    for i, s in enumerate(raw):
        fi = s.get("frame_index", -1)
        frame = frames[fi] if isinstance(fi, int) and 0 <= fi < len(frames) else _nearest_frame(frames, s.get("timestamp"))
        steps.append(
            Step(
                index=i,
                action=s.get("action", "click"),
                target_text=s.get("target_text", ""),
                target_description=s.get("target_description", ""),
                input_value=s.get("input_value") or None,
                page_hint=s.get("page_hint", ""),
                timestamp=s.get("timestamp"),
                screenshot=frame.url if frame else None,
                sensitive=bool(s.get("sensitive")),
                notes=s.get("notes", ""),
            )
        )
    return steps


# ---------------------------------------------------------------- offline heuristic

_VERBS = {
    "click": "click", "tap": "click", "press": "click", "hit": "click", "open": "click",
    "select": "select", "choose": "select", "pick": "select",
    "enter": "type", "type": "type", "fill": "type", "input": "type", "write": "type",
    "tick": "check", "check": "check",
    "go to": "navigate", "visit": "navigate", "navigate to": "navigate",
}
_VERB_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, _VERBS), key=len, reverse=True)) + r")\b(?:\s+on)?\s+(.*)", re.I)
# quotes, but not apostrophes inside words ("Let's Get Started")
_QUOTED = re.compile(r"(?<!\w)[\"'‘“](.{2,60}?)[\"'’”](?!\w)")
_UI_NOUN = re.compile(r"\s+(button|link|tab|option|menu|field|box|checkbox|dropdown|icon|radio(?: button)?)\b.*", re.I)
_SENSITIVE = re.compile(r"\b(password|otp|pin|cvv|one[- ]time)\b", re.I)
_URL = re.compile(r"(https?://\S+|\b[a-z0-9.-]+\.(?:gov\.in|com|in|org|net)\S*)", re.I)


def _sentences(text: str) -> list[str]:
    """Split narration into clauses on '.', 'and', 'then' ... but never inside quotes."""
    quoted: list[str] = []

    def keep(m):
        quoted.append(m.group(0))
        return f"\x00{len(quoted) - 1}\x00"

    masked = _QUOTED.sub(keep, text)
    # auto-generated YouTube captions have no punctuation, so filler words also end a clause
    parts = re.split(
        r"(?<=[.!?])\s+|,?\s+(?:and then|then|and|after that|next|so|now|okay|ok|alright|um|uh)\s+", masked, flags=re.I
    )
    return [re.sub(r"\x00(\d+)\x00", lambda m: quoted[int(m.group(1))], p) for p in parts if p.strip()]


# where an unquoted target ends: "click create new repository I have set up..." -> "create new repository"
_CUT = re.compile(
    r"\s+(?:which|because|but|i|i'm|i've|i'll|we|we're|we'll|you|you're|you'll|it|it's|that's|this is|"
    r"just|to|if|when|like|right|again|first|finally|then|next|after that|real quick|over|once|twice|below|above)\b.*",
    re.I,
)
# lowercase only, so a button called "Login Here" keeps its name
_CUT_HERE = re.compile(r"\s+(?:here|there|over here|over there)\b.*")
# "tick the box to confirm X" -> the checkbox is identified by X
_BOX_FOR = re.compile(r"^(?:the\s+)?(?:check\s*box|box|button|link|option)\s+(?:to|that says|for|next to)\s+(.+)", re.I)
_FILLER = {
    "it", "this", "that", "these", "those", "is", "be", "going", "gonna", "now", "i", "you", "we", "they",
    "it's", "its", "so", "just", "um", "uh", "what", "here", "there", "one", "good", "done", "was", "are",
    "will", "can", "a", "an", "the", "on", "my", "your", "our", "out", "up", "in", "and", "of", "all", "some",
}
_GENERIC = {"list", "case", "dropdown", "drop down", "drop-down", "menu", "options", "option", "navigation", "box", "page", "screen"}
_NAME_IT =re.compile(r"\b(?:name|call|title)\s+it\s+(.{2,60})", re.I)


def _looks_like_ui_text(target: str) -> bool:
    """Reject spoken filler that the verb regex caught ("enter now this one is going to be")."""
    words = re.findall(r"[\w'-]+", target.lower())
    if not words or len(words) > 7:
        return False
    content = [w for w in words if w not in _FILLER]
    return len(content) >= max(1, len(words) / 2)


def _parse_clause(sent: str) -> list[tuple[str, str, str | None]]:
    """All (action, target, value) found in one clause of narration."""
    found: list[tuple[str, str, str | None]] = []
    q = _QUOTED.findall(sent)
    n = _NAME_IT.search(sent)
    if n and not q:  # "name it week three" -> type the value into the name field
        value = _CUT.sub("", " " + n.group(1)).strip(" .,")
        if _looks_like_ui_text(value):
            found.append(("type", "name", value))
    pos = 0
    while (m := _VERB_RE.search(sent, pos)) is not None:
        pos = m.end(1)
        verb = m.group(1).lower()
        action = _VERBS[verb]
        if verb == "check" and not re.search(r"box|tick|checkbox", sent, re.I):
            continue  # "check the summary" is reading, not an action
        if verb == "open" and not q and re.search(r"\b(portal|site|website|page|browser|command|terminal|prompt|app)\b", sent, re.I):
            continue  # "open the portal" / "open command prompt" - no element to click on the page
        rest = m.group(2).strip().rstrip(".!?,")
        if not q:
            b = _BOX_FOR.match(rest)
            if b:
                rest = b.group(1)
            rest = _CUT_HERE.sub("", _CUT.sub("", " " + rest)).strip()
            nxt = _VERB_RE.search(rest)  # stop before the next instruction in the same clause
            if nxt and nxt.start() > 0:
                rest = rest[: nxt.start()].strip()
        value = None
        if action == "navigate":
            u = _URL.search(rest)
            target = u.group(1) if u else rest
            if not u and not re.search(r"[A-Z]", target):
                continue  # "go to this side" / "go to step two": not a place we can open
        elif action in ("type", "select"):
            # "enter 2024-25 in the assessment year field" / "select 'ITR-1' from the dropdown"
            mm = re.match(r"(?:your\s+)?(.+?)\s+(?:in|into|from|under|as|for)\s+(?:the\s+)?(.+)", rest, re.I)
            if q:
                value = q[0]
                # "select 'Individual' as your status" -> the radio's visible text is the value
                target = value if not mm or action == "select" else _UI_NOUN.sub("", mm.group(2)).strip()
            elif mm:
                value, target = mm.group(1), _UI_NOUN.sub("", mm.group(2)).strip()
            else:
                target = _UI_NOUN.sub("", rest).strip()
        else:
            target = q[0] if q else _UI_NOUN.sub("", re.sub(r"^(the|on|a)\s+", "", rest, flags=re.I)).strip()
        lead = r"^(?:(?:the|on|a|an|your|my|that|this|these|those|in|into)\s+)+"
        target = re.sub(lead, "", target, flags=re.I).strip(" '\"‘’“”,.;:")[:80]
        if value and not q:
            value = re.sub(lead, "", value, flags=re.I).strip(" ,.;:") or None
        # "select the MIT license from this list": the list is just where it is, the option is the target
        if value and action == "select" and target.lower() in _GENERIC:
            target = value
        if not target or (not q and action != "navigate" and not _looks_like_ui_text(target)):
            continue
        found.append((action, target, value))
        if q:
            break  # quoted clauses are already precise: one instruction each
    return found


def heuristic_steps(transcript: list[dict], frames: list[Frame]) -> list[Step]:
    # read the captions as one text: auto-captions cut sentences across lines ("click create new" | "repository")
    full, starts = "", []
    for seg in transcript:
        starts.append((len(full), seg["start"]))
        full += seg["text"].strip() + " "

    def time_at(offset: int) -> float:
        t = starts[0][1] if starts else 0.0
        for off, st in starts:
            if off > offset:
                break
            t = st
        return t

    steps: list[Step] = []
    cursor = 0
    for sent in _sentences(full):
        at = full.find(sent[:40], cursor)
        if at >= 0:
            cursor = at
        base = max(at, cursor)
        low = full.lower()
        for action, target, value in _parse_clause(sent):
            # unpunctuated auto-captions make one long "sentence": time each step by where its target is said
            hit = low.find((target or "").lower(), base) if target else -1
            if hit >= 0:
                base = hit
            t = time_at(base)
            sensitive = bool(_SENSITIVE.search(sent))
            frame = _nearest_frame(frames, t)
            steps.append(
                Step(
                    index=len(steps),
                    action=action,  # type: ignore[arg-type]
                    target_text=target,
                    target_description=sent.strip()[:160],
                    input_value=None if sensitive else value,
                    timestamp=t,
                    screenshot=frame.url if frame else None,
                    sensitive=sensitive,
                )
            )
    # drop consecutive duplicates (narrators repeat themselves: "Aadhaar number once", "Aadhaar number")
    out: list[Step] = []
    for s in steps:
        if out and out[-1].action == s.action:
            a, b = out[-1].target_text.lower(), s.target_text.lower()
            if a == b or a.startswith(b) or b.startswith(a):
                if len(b) < len(a):
                    out[-1].target_text = s.target_text
                continue
        s.index = len(out)
        out.append(s)
    return out
