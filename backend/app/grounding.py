"""Ground a video step onto a live DOM snapshot, and detect drift (match / moved / removed / unsure).

Stage 1 (always, offline): lexical + structural scoring of every element.
   - text similarity between the step's target text and the element's text/label/placeholder/aria
     (token F1 with synonyms + character trigram cosine + difflib ratio)
   - description/context similarity (section heading, nearby text)
   - action <-> element-type compatibility (type => input, select => select/radio, ...)
   - look-ahead: if this step is not on the page but a later step is, the step was probably removed
Stage 2 (optional): sentence embeddings blended into the text score (SAKSHAM_USE_EMBEDDINGS=1).
Stage 3 (optional): Claude re-ranks the top candidates with the video frame + live screenshot,
   decides the drift status and writes the "do this instead" message.
"""
from __future__ import annotations

import difflib
import logging
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from . import config
from .models import Alternative, Candidate, DomElement, GroundResult, PageSnapshot, Plan, Step

log = logging.getLogger("saksham.grounding")

MATCH_T = 0.72   # >= this: the element is (nearly) the same as in the video
MOVED_T = 0.45   # between MOVED_T and MATCH_T: probably the same step, label/position changed
LOOKAHEAD = 3

# canonical forms for words that mean the same thing on web UIs
_SYN = {
    "signin": "login", "sign": "login", "log": "login", "logon": "login", "logins": "login",
    "efile": "efile", "efiling": "efile",
    "proceed": "continue", "next": "continue", "go": "continue",
    "submit": "submit", "send": "submit",
    "itr": "itr", "return": "return", "returns": "return",
    "username": "userid", "user": "userid", "userid": "userid", "pan": "userid",
    "pwd": "password", "passcode": "password",
    "ay": "assessmentyear", "assessment": "assessmentyear",
    "dob": "birthdate",
    "verify": "verify", "everify": "verify", "verification": "verify",
    "register": "register", "signup": "register",
    "filing": "file", "filed": "file", "files": "file",
}
_STOP = {"the", "a", "an", "on", "in", "to", "of", "for", "your", "my", "and", "or", "here", "this", "that", "button",
         "link", "tab", "option", "field", "box", "menu", "click", "please", "now", "then", "it", "is", "with", "at", "from"}


def _norm(s: str) -> str:
    s = (s or "").lower()
    s = s.replace("e-file", "efile").replace("e-filing", "efiling").replace("e-verify", "everify")
    s = s.replace("sign in", "signin").replace("log in", "login").replace("sign up", "signup").replace("user id", "userid")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if len(w) > 4 and w.endswith(suf):
            return w[: -len(suf)]
    return w


@lru_cache(maxsize=8192)
def _tokens(s: str) -> tuple[str, ...]:
    out = []
    for w in _norm(s).split():
        if w in _STOP:
            continue
        w = _SYN.get(w, w)
        out.append(_SYN.get(_stem(w), _stem(w)))
    return tuple(out)


def _f1(a: tuple[str, ...], b: tuple[str, ...]) -> float:
    if not a or not b:
        return 0.0
    ca, cb = Counter(a), Counter(b)
    common = sum((ca & cb).values())
    if not common:
        return 0.0
    p, r = common / len(b), common / len(a)
    return 2 * p * r / (p + r)


def _trigrams(s: str) -> Counter:
    s = f"  {_norm(s)} "
    return Counter(s[i : i + 3] for i in range(len(s) - 2))


def _cos(a: Counter, b: Counter) -> float:
    if not a or not b:
        return 0.0
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    return dot / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())))


def text_sim(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return 1.0
    f1 = _f1(_tokens(a), _tokens(b))
    tri = _cos(_trigrams(a), _trigrams(b))
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    s = 0.5 * f1 + 0.3 * tri + 0.2 * ratio
    # a short target fully contained in a longer label ("Login" in "Login to e-Filing")
    if len(na) >= 3 and (f" {na} " in f" {nb} " or f" {nb} " in f" {na} "):
        s = max(s, 0.8 if min(len(na), len(nb)) / max(len(na), len(nb)) > 0.3 else 0.65)
    return min(s, 1.0)


# ---------------------------------------------------------------- optional embeddings

_embedder = None


def _embed_sim(a: str, b: str) -> float | None:
    global _embedder
    if not config.USE_EMBEDDINGS:
        return None
    try:
        if _embedder is None:
            from sentence_transformers import SentenceTransformer  # type: ignore

            _embedder = SentenceTransformer("all-MiniLM-L6-v2")
        va, vb = _embedder.encode([a, b], normalize_embeddings=True)
        return float((va * vb).sum())
    except Exception as e:  # not installed / no model download
        log.info("embeddings unavailable: %s", e)
        config.USE_EMBEDDINGS = False
        return None


# ---------------------------------------------------------------- scoring

_INPUT_TAGS = {"input", "textarea"}
_CLICKABLE = {"a", "button", "summary", "label", "li", "div", "span", "img"}


def _el_texts(el: DomElement) -> list[str]:
    return [t for t in (el.text, el.label, el.placeholder, el.name.replace("_", " ").replace("-", " ")) if t]


def _action_fit(step: Step, el: DomElement) -> float:
    t = (el.type or "").lower()
    role = (el.role or "").lower()
    is_text_input = (el.tag in _INPUT_TAGS and t not in {"checkbox", "radio", "submit", "button", "file"}) or role in {"textbox", "searchbox"}
    is_select = el.tag == "select" or role in {"combobox", "listbox", "option"} or t == "radio" or role == "radio"
    is_check = t in {"checkbox", "radio"} or role in {"checkbox", "radio", "switch"}
    is_click = el.tag in {"a", "button", "summary"} or role in {"button", "link", "tab", "menuitem"} or t in {"submit", "button"}
    a = step.action
    if a == "type":
        return 0.12 if is_text_input else (-0.25 if is_click else -0.1)
    if a == "select":
        return 0.12 if is_select else (0.0 if is_click else -0.1)
    if a == "check":
        return 0.12 if is_check else -0.05
    if a == "click":
        if is_text_input:
            return -0.2
        return 0.06 if (is_click or is_check) else 0.0
    return 0.0


def score_element(step: Step, el: DomElement) -> float:
    target = step.target_text or step.target_description
    best = max((text_sim(target, t) for t in _el_texts(el)), default=0.0)
    if step.action == "select" and step.input_value:
        # for radios / options the visible text is the *value* ("Individual"), not the field name
        best = max(best, max((text_sim(step.input_value, t) for t in _el_texts(el)), default=0.0) * 0.95)
        if el.tag == "select" and el.visible and el.nearby.startswith("options:") and _norm(step.input_value) in _norm(el.nearby):
            best = max(best, 0.8)  # the dropdown that offers the value we need
    emb = _embed_sim(target, " ".join(_el_texts(el))) if best < 0.95 else None
    if emb is not None:
        best = 0.7 * best + 0.3 * max(emb, 0.0)
    ctx = " ".join(filter(None, [el.section, el.nearby, el.label]))
    desc = _f1(_tokens(step.target_description), _tokens(ctx)) if step.target_description and ctx else 0.0
    s = 0.82 * best + 0.1 * desc + _action_fit(step, el)
    if step.page_hint and el.section and text_sim(step.page_hint, el.section) > 0.6:
        s += 0.03
    if not el.visible:
        s -= 0.15
    if el.disabled:
        s -= 0.1
    return max(0.0, min(1.0, s))


def rank(step: Step, page: PageSnapshot, k: int = 12) -> list[tuple[float, DomElement]]:
    scored = [(score_element(step, el), el) for el in page.elements]
    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[:k]


def _label(el: DomElement) -> str:
    return (el.text or el.label or el.placeholder or el.name or el.tag)[:80]


# ---------------------------------------------------------------- main entry

def ground(plan: Plan | None, step: Step, page: PageSnapshot, use_llm: bool = True) -> GroundResult:
    steps = plan.steps if plan else [step]
    ranked = rank(step, page)
    cands = [Candidate(element_id=el.id, score=round(s, 3), text=_label(el)) for s, el in ranked[:5]]
    top_s, top_el = ranked[0] if ranked else (0.0, None)

    # heuristic decision
    res = GroundResult(step_index=step.index, status="unsure", instruction=step.instruction, candidates=cands)
    if top_el is not None and top_s >= MATCH_T:
        res.element_id, res.confidence = top_el.id, top_s
        if _same_label(step, top_el):
            res.status, res.message = "match", "Matches the video."
        else:
            res.status = "moved"
            res.message = f"It was '{step.target_text}', now it's '{_label(top_el)}'."
    else:
        later = _lookahead(steps, step, page)
        if top_el is not None and top_s >= MOVED_T and not (later and later[0] >= MATCH_T and later[0] > top_s + 0.15):
            res.status, res.element_id, res.confidence = "moved", top_el.id, top_s
            res.message = f"It was '{step.target_text}', now it looks like '{_label(top_el)}'."
        elif later and later[0] >= MATCH_T:
            ls, lstep, lel = later
            res.status, res.confidence = "removed", round(1 - top_s, 3)
            res.message = f"This step ('{step.target_text}') no longer exists on this page."
            res.alternative = Alternative(element_id=lel.id, skip_to=lstep.index,
                                          message=f"Skip it. Do this instead: {lstep.instruction}")
        elif (primary := _lone_primary_button(step, page)) is not None:
            # the video's button was renamed, but the page has exactly one main action button
            res.status, res.element_id, res.confidence = "moved", primary.id, 0.5
            res.message = (f"The video's '{step.target_text}' button isn't here any more; "
                           f"the page's main button is now '{_label(primary)}'.")
        else:
            res.confidence = top_s
            if top_el is not None and top_s >= 0.3:
                res.element_id = top_el.id
                res.message = f"Not sure. Best guess highlighted ('{_label(top_el)}'). You may be on a different page than the video."
            else:
                res.message = "Couldn't find this on the current page. Check you're on the right page, or it may have been removed."

    if use_llm and config.llm_available() and ranked:
        try:
            return _llm_decide(plan, step, page, ranked, res)
        except Exception as e:
            log.warning("LLM re-rank failed, keeping heuristic: %s", e)
            res.method = "heuristic (claude unavailable)"
    return res


_GENERIC = {"continue", "submit", "ok", "back", "save", "close", "cancel", "yes", "no", "done", "finish"}


def _is_generic(step: Step) -> bool:
    toks = set(_tokens(step.target_text or ""))
    return not toks or toks <= _GENERIC


def _same_label(step: Step, el: DomElement) -> bool:
    """True if the element still carries (nearly) the label seen in the video."""
    targets = [t for t in (step.target_text, step.input_value if step.action == "select" else None) if t]
    for t in targets:
        nt = _norm(t)
        for lab in _el_texts(el):
            nl = _norm(lab)
            if not nl:
                continue
            if nt == nl:
                return True
            short, long_ = sorted((nt, nl), key=len)
            if f" {short} " in f" {long_} " and len(short) / len(long_) >= 0.6:
                return True
    return False


def _lone_primary_button(step: Step, page: PageSnapshot) -> DomElement | None:
    if step.action != "click" or "button" not in (step.target_description + " " + step.target_text).lower():
        return None
    main = [el for el in page.elements if el.section and el.visible and not el.disabled
            and (el.tag == "button" or el.type in {"submit", "button"} or el.role == "button")]
    return main[0] if len(main) == 1 else None


def _lookahead(steps: list[Step], step: Step, page: PageSnapshot):
    best = None
    for nxt in steps[step.index + 1 : step.index + 1 + LOOKAHEAD]:
        if _is_generic(nxt):
            continue  # "Continue"/"Next" exist on almost every page: they say nothing about where we are
        r = [x for x in rank(nxt, page, k=3) if x[1].visible][:1]  # a hidden element is no use as "do this instead"
        if r and (best is None or r[0][0] > best[0]):
            best = (r[0][0], nxt, r[0][1])
    return best


def _frame_path(step: Step) -> Path | None:
    if step.screenshot and step.screenshot.startswith("/files/frames/"):
        return config.FRAMES_DIR / step.screenshot[len("/files/frames/"):]
    if step.screenshot and step.screenshot.startswith("/seed/"):
        return config.SEED_DIR / step.screenshot[len("/seed/"):]
    return None


def _llm_decide(plan: Plan | None, step: Step, page: PageSnapshot, ranked, heuristic: GroundResult) -> GroundResult:
    from . import llm

    steps = plan.steps if plan else [step]
    # top lexical candidates + later steps' best elements, so Claude can spot "skip ahead"
    pool: dict[str, DomElement] = {el.id: el for _, el in ranked[:12]}
    for nxt in steps[step.index + 1 : step.index + 1 + LOOKAHEAD]:
        for _, el in rank(nxt, page, k=2):
            pool.setdefault(el.id, el)
    cand_json = [
        {"id": el.id, "tag": el.tag, "role": el.role, "type": el.type, "text": el.text[:100], "label": el.label[:80],
         "placeholder": el.placeholder[:60], "section": el.section[:60], "nearby": el.nearby[:100]}
        for el in pool.values()
    ]
    nxt = [{"index": s.index, "action": s.action, "target_text": s.target_text} for s in steps[step.index + 1 : step.index + 1 + LOOKAHEAD]]
    out = llm.rerank(
        step.model_dump(exclude={"screenshot"}), nxt, plan.video_date if plan else None, cand_json,
        page.url, page.title, _frame_path(step), page.screenshot,
    )
    ids = set(pool)
    eid = out.get("element_id") or None
    if eid not in ids:
        eid = None
    res = GroundResult(
        step_index=step.index,
        status=out.get("status", "unsure"),
        element_id=eid,
        confidence=float(out.get("confidence", 0.5)),
        message=out.get("message", ""),
        instruction=step.instruction,
        candidates=heuristic.candidates,
        method=f"heuristic+claude:{config.CLAUDE_GROUNDING_MODEL}",
    )
    alt_id = out.get("alternative_element_id") or None
    skip = out.get("skip_to", -1)
    if res.status == "removed" and (alt_id in ids or (isinstance(skip, int) and skip > step.index)):
        res.alternative = Alternative(
            element_id=alt_id if alt_id in ids else None,
            message=out.get("alternative_message", ""),
            skip_to=skip if isinstance(skip, int) and skip > step.index else None,
        )
    if res.status in ("match", "moved") and not res.element_id:
        res.status = "unsure"
    return res
