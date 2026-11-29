"""Grounding-accuracy metric: % of steps correctly grounded across a set of tutorial videos.

A labelled step counts as correctly grounded when
  * expect = match | moved : Saksham returns match/moved AND points at the labelled element
  * expect = removed       : Saksham says "removed" (the step no longer exists on the live page)
Also reports drift detection (did we flag the steps that changed?) and "do this instead" accuracy.

Usage (from the repo root, with the backend venv):
  backend/.venv/Scripts/python eval/evaluate.py                    # offline heuristic grounding
  backend/.venv/Scripts/python eval/evaluate.py --llm              # + Claude re-rank (needs ANTHROPIC_API_KEY)
  backend/.venv/Scripts/python eval/evaluate.py --dataset my.json --out results.json

Dataset format (see eval/README.md):
{
  "videos": [
    {"name": "...", "plan": "<plan id in the backend DB or seed>"  |  "plan_file": "path/to/plan.json",
     "labels": [
        {"step": 0, "page": "snapshots/login.json" | "../demo-site/login.html" | "https://...",
         "expect": "match|moved|removed", "element_text": "Login", "alternative_text": "optional"}
     ]}
  ]
}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "backend"))

from app import config, db, grounding  # noqa: E402
from app.html_snapshot import snapshot_html  # noqa: E402
from app.models import PageSnapshot, Plan  # noqa: E402

_page_cache: dict[str, PageSnapshot] = {}


def load_page(ref: str, base: Path) -> PageSnapshot:
    if ref in _page_cache:
        return _page_cache[ref]
    if ref.startswith("http://") or ref.startswith("https://"):
        import httpx

        html = httpx.get(ref, follow_redirects=True, timeout=30).text
        snap = snapshot_html(html, ref)
    else:
        p = (base / ref).resolve()
        if p.suffix == ".json":  # snapshot exported from the extension
            snap = PageSnapshot.model_validate(json.loads(p.read_text(encoding="utf-8")))
        else:
            snap = snapshot_html(p.read_text(encoding="utf-8"), p.as_uri())
    _page_cache[ref] = snap
    return snap


def load_plan(v: dict, base: Path) -> Plan:
    if v.get("plan_file"):
        return Plan.model_validate({**json.loads((base / v["plan_file"]).read_text(encoding="utf-8")), "status": "ready"})
    plan = db.get_plan(v["plan"])
    if plan is None:
        seed = config.SEED_DIR / "plans" / f"{v['plan']}.json"
        if seed.exists():
            return Plan.model_validate({**json.loads(seed.read_text(encoding="utf-8")), "status": "ready"})
        raise SystemExit(f"Plan {v['plan']!r} not found. Create it in the app first, or use plan_file.")
    return plan


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def element_matches(page: PageSnapshot, element_id: str | None, expected: str) -> bool:
    if not element_id or not expected:
        return False
    el = next((e for e in page.elements if e.id == element_id), None)
    if el is None:
        return False
    exp = _norm(expected)
    for t in (el.text, el.label, el.placeholder):
        n = _norm(t)
        if n and (n == exp or exp in n and len(exp) / max(len(n), 1) > 0.5):
            return True
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HERE / "dataset.json"))
    ap.add_argument("--llm", action="store_true", help="use Claude re-rank (needs ANTHROPIC_API_KEY)")
    ap.add_argument("--out", default="")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    if args.llm and not config.llm_available():
        raise SystemExit("--llm needs ANTHROPIC_API_KEY in backend/.env")
    path = Path(args.dataset).resolve()
    data = json.loads(path.read_text(encoding="utf-8"))

    rows = []
    for v in data["videos"]:
        plan = load_plan(v, path.parent)
        correct = 0
        for lab in v["labels"]:
            step = plan.steps[lab["step"]]
            page = load_page(lab["page"], path.parent)
            res = grounding.ground(plan, step, page, use_llm=args.llm)
            exp = lab["expect"]
            if exp == "removed":
                ok = res.status == "removed"
            else:
                ok = res.status in ("match", "moved") and element_matches(page, res.element_id, lab.get("element_text", ""))
            alt_ok = None
            if exp == "removed" and lab.get("alternative_text"):
                alt_id = res.alternative.element_id if res.alternative else None
                alt_ok = element_matches(page, alt_id, lab["alternative_text"])
            correct += ok
            rows.append(dict(video=v["name"], step=lab["step"], target=step.target_text, expect=exp, got=res.status,
                             element=next((c.text for c in res.candidates if c.element_id == res.element_id), None),
                             confidence=round(res.confidence, 2), correct=ok, alternative_ok=alt_ok, method=res.method))
            if args.verbose or not ok:
                mark = "OK  " if ok else "MISS"
                print(f"  {mark} [{v['name'][:28]}] step {lab['step']:>2} {step.target_text[:34]:<34} expect={exp:<7} got={res.status:<7} -> {rows[-1]['element']}")
        print(f"{v['name']}: {correct}/{len(v['labels'])} steps grounded correctly")

    n = len(rows)
    acc = sum(r["correct"] for r in rows) / n if n else 0
    drift_true = [r for r in rows if r["expect"] in ("moved", "removed")]
    drift_flagged = [r for r in rows if r["got"] in ("moved", "removed")]
    tp = sum(1 for r in rows if r["expect"] in ("moved", "removed") and r["got"] in ("moved", "removed"))
    alt = [r for r in rows if r["alternative_ok"] is not None]
    summary = {
        "videos": len(data["videos"]),
        "steps": n,
        "grounding_accuracy": round(acc * 100, 1),
        "drift_recall": round(100 * tp / len(drift_true), 1) if drift_true else None,
        "drift_precision": round(100 * tp / len(drift_flagged), 1) if drift_flagged else None,
        "do_this_instead_accuracy": round(100 * sum(r["alternative_ok"] for r in alt) / len(alt), 1) if alt else None,
        "mode": "heuristic+claude" if args.llm else "heuristic",
    }
    print("\n=== Grounding accuracy: {grounding_accuracy}% of {steps} steps across {videos} videos ({mode})".format(**summary))
    print(f"    drift recall {summary['drift_recall']}%  precision {summary['drift_precision']}%  "
          f"'do this instead' correct {summary['do_this_instead_accuracy']}%")
    if args.out:
        Path(args.out).write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
        print("wrote", args.out)


if __name__ == "__main__":
    main()
