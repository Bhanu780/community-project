"""Saksham API: video -> steps, and step -> live DOM element (with drift detection)."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import config, db, extract, grounding
from .models import CreatePlanRequest, GroundRequest, GroundResult, Plan, PlanSummary, Step, UpdatePlanRequest
from .video import parse_captions, whisper_installed, youtube_id

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger("saksham")

app = FastAPI(title="Saksham API", version="1.0.0",
              description="Turns tutorial videos into step plans and grounds each step on the live page.")

# The extension's service worker, the Vite dev server and the demo site all call this API.
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------- seed demo plans

def _seed() -> None:
    for f in sorted((config.SEED_DIR / "plans").glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        existing = db.get_plan(data["id"])
        if existing and existing.extractor == data.get("extractor") and len(existing.steps) == len(data.get("steps", [])):
            continue
        plan = Plan.model_validate({**data, "status": "ready"})
        if not plan.target_site:
            plan.target_site = f"{config.PUBLIC_BASE_URL}/demo/"
        db.save_plan(plan)
        log.info("seeded demo plan %s", plan.id)


_seed()


# ---------------------------------------------------------------- health

@app.get("/api/health")
def health():
    return {
        "ok": True,
        "llm": config.llm_available(),
        "model": config.CLAUDE_MODEL if config.llm_available() else None,
        "grounding_model": config.CLAUDE_GROUNDING_MODEL if config.llm_available() else None,
        "ffmpeg": bool(config.ffmpeg_path()),
        "whisper": whisper_installed(),
        "embeddings": config.USE_EMBEDDINGS,
        "mode": "claude" if config.llm_available() else "offline-heuristic",
    }


# ---------------------------------------------------------------- plans

@app.get("/api/plans", response_model=list[PlanSummary])
def list_plans():
    return db.list_plans()


@app.post("/api/plans", response_model=Plan)
def create_plan(req: CreatePlanRequest):
    vid = youtube_id(req.video_url)
    if not vid:
        raise HTTPException(400, "Paste a YouTube link (youtube.com/watch?v=..., youtu.be/..., or shorts/...)")
    plan_id = "yt-" + hashlib.sha1(vid.encode()).hexdigest()[:10]
    pasted = parse_captions(req.transcript) if req.transcript.strip() else None
    if req.transcript.strip() and not pasted:
        raise HTTPException(400, "Couldn't read that transcript. Copy it from YouTube's \"Show transcript\" panel and paste it as is.")
    existing = db.get_plan(plan_id)
    if existing and not req.force and not pasted and existing.status in ("ready", "processing"):
        if req.target_site and existing.target_site != req.target_site:
            existing.target_site = req.target_site
            db.save_plan(existing)
        return existing  # cached: each video is processed once
    plan = Plan(id=plan_id, title=f"YouTube video {vid}", source_url=f"https://www.youtube.com/watch?v={vid}",
                source_type="youtube", target_site=req.target_site, status="processing", progress="Queued")
    db.save_plan(plan)
    threading.Thread(target=extract.run_youtube_job, args=(plan_id, plan.source_url, req.target_site, pasted), daemon=True).start()
    return plan


@app.post("/api/plans/upload", response_model=Plan)
async def upload_plan(
    video: UploadFile = File(...),
    captions: UploadFile | None = File(None),
    title: str = Form(""),
    target_site: str = Form(""),
    video_date: str = Form(""),
):
    plan_id = "up-" + uuid.uuid4().hex[:10]
    suffix = Path(video.filename or "video.mp4").suffix or ".mp4"
    dest = config.VIDEOS_DIR / f"{plan_id}{suffix}"
    with dest.open("wb") as fh:
        while chunk := await video.read(1 << 20):
            fh.write(chunk)
    caps = None
    if captions is not None and captions.filename:
        caps = parse_captions((await captions.read()).decode("utf-8", errors="replace"))
    plan = Plan(id=plan_id, title=title or Path(video.filename or "Uploaded video").stem, source_url=video.filename or "",
                source_type="upload", target_site=target_site, video_date=video_date or None,
                status="processing", progress="Queued")
    db.save_plan(plan)
    threading.Thread(target=extract.run_upload_job, args=(plan_id, dest, caps, target_site), daemon=True).start()
    return plan


@app.get("/api/plans/{plan_id}", response_model=Plan)
def get_plan(plan_id: str):
    plan = db.get_plan(plan_id)
    if not plan:
        raise HTTPException(404, "No such plan")
    return plan


@app.put("/api/plans/{plan_id}", response_model=Plan)
def update_plan(plan_id: str, req: UpdatePlanRequest):
    plan = db.get_plan(plan_id)
    if not plan:
        raise HTTPException(404, "No such plan")
    if req.title is not None:
        plan.title = req.title
    if req.target_site is not None:
        plan.target_site = req.target_site
    if req.steps is not None:
        plan.steps = [s.model_copy(update={"index": i}) for i, s in enumerate(req.steps)]
    return db.save_plan(plan)


@app.delete("/api/plans/{plan_id}")
def delete_plan(plan_id: str):
    if not db.delete_plan(plan_id):
        raise HTTPException(404, "No such plan")
    return {"deleted": plan_id}


# ---------------------------------------------------------------- grounding

@app.post("/api/ground", response_model=GroundResult)
def ground(req: GroundRequest):
    plan = db.get_plan(req.plan_id) if req.plan_id else None
    if req.step is not None:
        step = req.step
    else:
        if not plan:
            raise HTTPException(404, "Send plan_id of an existing plan, or a step")
        if not 0 <= req.step_index < len(plan.steps):
            raise HTTPException(400, f"step_index must be 0..{len(plan.steps) - 1}")
        step = plan.steps[req.step_index]
    if not req.page.elements:
        raise HTTPException(400, "The page snapshot has no elements")
    return grounding.ground(plan, step, req.page, use_llm=req.use_llm)


# ---------------------------------------------------------------- static files

app.mount("/files/frames", StaticFiles(directory=config.FRAMES_DIR), name="frames")
if (config.SEED_DIR / "frames").exists():
    app.mount("/seed/frames", StaticFiles(directory=config.SEED_DIR / "frames"), name="seed-frames")
if config.DEMO_SITE_DIR.exists():
    app.mount("/demo", StaticFiles(directory=config.DEMO_SITE_DIR, html=True), name="demo")

if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(config.FRONTEND_DIST / "index.html")
else:
    @app.get("/", include_in_schema=False)
    def index():
        return RedirectResponse("/docs")
