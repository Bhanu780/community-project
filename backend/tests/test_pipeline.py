"""Offline tests (no API key, no network): grounding, drift detection, caption parsing, heuristic extraction, API."""
import os

os.environ["SAKSHAM_USE_LLM"] = "0"  # never call Claude in tests

from pathlib import Path  # noqa: E402

from fastapi.testclient import TestClient  # noqa: E402

from app import grounding  # noqa: E402
from app.extract import heuristic_steps  # noqa: E402
from app.html_snapshot import snapshot_html  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Step  # noqa: E402
from app.video import parse_captions, youtube_id  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "demo-site"
client = TestClient(app)


def page(name: str):
    return snapshot_html((SITE / f"{name}.html").read_text(encoding="utf-8"))


def el_text(snap, eid):
    el = next(e for e in snap.elements if e.id == eid)
    return el.text or el.label


def test_youtube_id():
    assert youtube_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=1") == "dQw4w9WgXcQ"
    assert youtube_id("https://youtu.be/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube_id("https://youtube.com/shorts/dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert youtube_id("not a url") is None


def test_snapshot_finds_labels():
    snap = page("login")
    field = next(e for e in snap.elements if e.tag == "input")
    assert "User ID" in field.label
    assert any(e.text == "Continue" for e in snap.elements)


def test_exact_match():
    snap = page("login")
    r = grounding.ground(None, Step(index=0, action="click", target_text="Continue"), snap, use_llm=False)
    assert r.status == "match" and el_text(snap, r.element_id) == "Continue"


def test_renamed_link_is_moved():
    snap = page("dashboard")
    r = grounding.ground(None, Step(index=0, action="click", target_text="Filing of Income Tax Return"), snap, use_llm=False)
    assert r.status == "moved"
    assert el_text(snap, r.element_id) == "File Income Tax Return"


def test_removed_step_skips_ahead():
    from app.models import Plan

    steps = [
        Step(index=0, action="click", target_text="Let's Get Started", target_description="Blue button"),
        Step(index=1, action="select", target_text="Individual", input_value="Individual"),
    ]
    plan = Plan(id="t", steps=steps, status="ready")
    snap = page("itr-status")
    r = grounding.ground(plan, steps[0], snap, use_llm=False)
    assert r.status == "removed"
    assert r.alternative and r.alternative.skip_to == 1


def test_type_prefers_inputs():
    snap = page("login-password")
    r = grounding.ground(None, Step(index=0, action="type", target_text="Password", sensitive=True), snap, use_llm=False)
    el = next(e for e in snap.elements if e.id == r.element_id)
    assert el.tag == "input" and el.type == "password"


def test_captions_and_heuristic():
    caps = parse_captions("1\n00:00:01,000 --> 00:00:03,000\nClick on the 'Login Here' button.\n\n"
                          "2\n00:00:04,000 --> 00:00:06,000\nSelect 'Individual' as your status and then click Proceed.\n")
    assert caps[0]["start"] == 1.0
    steps = heuristic_steps(caps, [])
    assert [(s.action, s.target_text) for s in steps] == [("click", "Login Here"), ("select", "Individual"), ("click", "Proceed")]


def test_api_ground_demo_plan():
    snap = page("index")
    r = client.post("/api/ground", json={"plan_id": "demo-itr-2022", "step_index": 0, "page": snap.model_dump(), "use_llm": False})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] in ("match", "moved")
    assert el_text(snap, body["element_id"]) == "Login"


def test_api_health_and_plans():
    assert client.get("/api/health").json()["ok"] is True
    ids = {p["id"] for p in client.get("/api/plans").json()}
    assert {"demo-itr-2022", "demo-itr-2025"} <= ids
