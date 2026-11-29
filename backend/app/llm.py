"""Claude calls: step extraction from video, and grounding re-rank / drift judgement.

Everything here is optional - when no API key is set the pipeline falls back to heuristics.
"""
from __future__ import annotations

import base64
import json
import time
import logging
from pathlib import Path
from typing import Any

from . import config

log = logging.getLogger("saksham.llm")

_client = None


def client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
    return _client


def _image_block_from_file(path: Path) -> dict:
    data = base64.standard_b64encode(path.read_bytes()).decode()
    media = {".png": "image/png", ".webp": "image/webp"}.get(path.suffix.lower(), "image/jpeg")
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": data}}


def _image_block_from_data_url(data_url: str) -> dict | None:
    if not data_url or not data_url.startswith("data:image/"):
        return None
    head, _, b64 = data_url.partition(",")
    media = head[5:].split(";")[0]
    if media not in {"image/jpeg", "image/png", "image/webp"}:
        return None
    return {"type": "image", "source": {"type": "base64", "media_type": media, "data": b64}}


def _call_json(model: str, system: str, content: list[dict], schema: dict, effort: str, max_tokens: int = 16000) -> dict:
    """One Messages call that must return JSON matching `schema` (structured outputs)."""
    import anthropic

    global _blocked_until, _blocked_reason
    if time.time() < _blocked_until:
        # account-level failure seen recently (no credits / bad key): don't wait on another doomed request
        raise RuntimeError(_blocked_reason)
    try:
        return _call_json_once(model, system, content, schema, effort, max_tokens)
    except Exception as e:
        msg = str(e)
        if "credit balance is too low" in msg or "authentication_error" in msg or "invalid x-api-key" in msg:
            _blocked_until, _blocked_reason = time.time() + 600, msg
            log.warning("Claude unavailable for 10 minutes (account problem): %s", msg[:200])
        raise


_blocked_until = 0.0
_blocked_reason = ""


def _call_json_once(model: str, system: str, content: list[dict], schema: dict, effort: str, max_tokens: int) -> dict:
    import anthropic

    kwargs: dict[str, Any] = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": content}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    try:
        # server-side fallback: if the request is declined by a safety classifier, the API retries on another model
        resp = client().beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    except (TypeError, anthropic.BadRequestError) as e:
        log.info("retrying without fallbacks: %s", e)
        resp = client().messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        raise RuntimeError("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise RuntimeError("Claude's answer was cut off (max_tokens)")
    text = next((b.text for b in resp.content if getattr(b, "type", "") == "text"), "")
    return json.loads(text)


# ---------------------------------------------------------------- extraction

STEP_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "target_site": {"type": "string", "description": "Base URL of the website the tutorial uses, or empty"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["click", "type", "select", "check", "navigate", "scroll", "wait", "verify", "other"]},
                    "target_text": {"type": "string"},
                    "target_description": {"type": "string"},
                    "input_value": {"type": "string"},
                    "page_hint": {"type": "string"},
                    "timestamp": {"type": "number"},
                    "frame_index": {"type": "integer"},
                    "sensitive": {"type": "boolean"},
                    "notes": {"type": "string"},
                },
                "required": ["action", "target_text", "target_description", "input_value", "page_hint", "timestamp", "frame_index", "sensitive", "notes"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "target_site", "steps"],
    "additionalProperties": False,
}

EXTRACT_SYSTEM = """You turn a screen-recorded website tutorial into an ordered list of concrete UI actions a learner will repeat on the live site.

Rules:
- One step per user action on the page (click, type, select, check, navigate to URL). Skip chit-chat, intros, "like and subscribe".
- target_text: the exact visible label of the element as seen in the frames (button text, link text, field label). Prefer what is on screen over what is said.
- target_description: short description of the element and where it is ("blue button at top right of header", "text field under 'User ID'").
- input_value: what to type/select. Use a placeholder like "<your PAN>" for personal data. Empty string if none.
- sensitive=true for passwords, OTPs, PINs, card numbers. Never invent their values.
- page_hint: the page/screen name the step happens on ("Login page", "Dashboard").
- timestamp: seconds into the video where the action happens; frame_index: index of the frame that best shows the element, or -1.
- notes: tips or warnings the narrator gives for this step, otherwise empty."""


def extract_steps(title: str, upload_date: str | None, transcript: list[dict], frames: list, site_hint: str = "") -> dict:
    content: list[dict] = []
    head = f"Video title: {title or 'unknown'}\nUploaded: {upload_date or 'unknown'}\n"
    if site_hint:
        head += f"The learner will use this site: {site_hint}\n"
    if transcript:
        lines = "\n".join(f"[{t['start']:.0f}s] {t['text']}" for t in transcript)
        head += f"\nTranscript:\n{lines}\n"
    else:
        head += "\n(No transcript available - use the frames.)\n"
    content.append({"type": "text", "text": head})
    for f in frames:
        content.append({"type": "text", "text": f"Frame {f.index} at {f.timestamp:.0f}s:"})
        content.append(_image_block_from_file(f.path))
    content.append({"type": "text", "text": "Extract the ordered steps."})
    return _call_json(config.CLAUDE_MODEL, EXTRACT_SYSTEM, content, STEP_SCHEMA, effort="high")


# ---------------------------------------------------------------- grounding re-rank

GROUND_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["match", "moved", "removed", "unsure"]},
        "element_id": {"type": "string", "description": "id of the element that performs this step now, or empty"},
        "confidence": {"type": "number"},
        "message": {"type": "string", "description": "One short sentence for the learner"},
        "alternative_element_id": {"type": "string", "description": "When removed: element to use instead, or empty"},
        "alternative_message": {"type": "string", "description": "When removed: 'do this instead' guidance, or empty"},
        "skip_to": {"type": "integer", "description": "When removed and a later step is already on screen: its index, else -1"},
    },
    "required": ["status", "element_id", "confidence", "message", "alternative_element_id", "alternative_message", "skip_to"],
    "additionalProperties": False,
}

GROUND_SYSTEM = """You ground one step of an (often outdated) video tutorial onto the live web page the learner has open.

You get: the step as seen in the video, the next steps, optionally the video frame and a screenshot of the live page, and a list of candidate elements from the live DOM (with ids).

Decide:
- "match": an element does exactly what the step needs and its label is (nearly) the same.
- "moved": the step still exists but the element was renamed, restyled or moved - give its id and say what changed ("'Filing of ITR' is now called 'File Income Tax Return'").
- "removed": nothing on this page performs this step any more, because the site changed. If the learner should do something else, give alternative_element_id + alternative_message ("This step no longer exists. Do this instead: ..."). If a later step's element is already on screen, set skip_to to that step index.
- "unsure": probably the wrong page or not enough evidence; say what the learner should check.
Only use ids from the candidate list. Messages are short, friendly and concrete. Never ask for passwords or OTPs."""


def rerank(step: dict, next_steps: list[dict], video_date: str | None, candidates: list[dict], page_url: str,
           page_title: str, frame_path: Path | None, live_screenshot: str | None) -> dict:
    content: list[dict] = []
    info = {
        "video_date": video_date,
        "page": {"url": page_url, "title": page_title},
        "step": step,
        "next_steps": next_steps,
        "candidates": candidates,
    }
    content.append({"type": "text", "text": json.dumps(info, ensure_ascii=False)})
    if frame_path and frame_path.exists():
        content.append({"type": "text", "text": "Frame from the video for this step:"})
        content.append(_image_block_from_file(frame_path))
    shot = _image_block_from_data_url(live_screenshot or "")
    if shot:
        content.append({"type": "text", "text": "Screenshot of the live page now:"})
        content.append(shot)
    content.append({"type": "text", "text": "Ground the step."})
    return _call_json(config.CLAUDE_GROUNDING_MODEL, GROUND_SYSTEM, content, GROUND_SCHEMA, effort="low", max_tokens=4000)
