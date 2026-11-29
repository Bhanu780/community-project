"""App settings, read from environment variables (and an optional backend/.env file)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BACKEND_DIR.parent

load_dotenv(BACKEND_DIR / ".env")
load_dotenv(ROOT_DIR / ".env")


def _bool(name: str, default: bool = False) -> bool:
    v = os.getenv(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5").strip()
# Grounding re-rank runs once per step, so it can use a cheaper/faster model if you want.
CLAUDE_GROUNDING_MODEL = os.getenv("CLAUDE_GROUNDING_MODEL", CLAUDE_MODEL).strip()
USE_LLM = _bool("SAKSHAM_USE_LLM", True)
USE_EMBEDDINGS = _bool("SAKSHAM_USE_EMBEDDINGS", False)

DATA_DIR = Path(os.getenv("SAKSHAM_DATA_DIR", str(BACKEND_DIR / "data"))).resolve()
FRAMES_DIR = DATA_DIR / "frames"
VIDEOS_DIR = DATA_DIR / "videos"
DB_PATH = DATA_DIR / "saksham.db"
SEED_DIR = BACKEND_DIR / "seed"
DEMO_SITE_DIR = ROOT_DIR / "demo-site"
FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"

MAX_FRAMES = int(os.getenv("SAKSHAM_MAX_FRAMES", "20"))
# where this backend is reachable; Render sets RENDER_EXTERNAL_URL automatically
PUBLIC_BASE_URL = (
    os.getenv("SAKSHAM_PUBLIC_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000"
).rstrip("/")

for d in (DATA_DIR, FRAMES_DIR, VIDEOS_DIR):
    d.mkdir(parents=True, exist_ok=True)


def ffmpeg_path() -> str | None:
    """ffmpeg from PATH, else the copy bundled with the imageio-ffmpeg pip package."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def llm_available() -> bool:
    if not USE_LLM:
        return False
    if ANTHROPIC_API_KEY or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        return True
    return False
