"""Video side of the pipeline: YouTube metadata + transcript, download, key frames, captions, Whisper."""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .config import FRAMES_DIR, MAX_FRAMES, VIDEOS_DIR, ffmpeg_path

log = logging.getLogger("saksham.video")

YT_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})")


def youtube_id(url: str) -> str | None:
    url = url.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", url):
        return url
    m = YT_ID_RE.search(url)
    return m.group(1) if m else None


@dataclass
class Frame:
    index: int
    timestamp: float
    path: Path

    @property
    def url(self) -> str:
        return f"/files/frames/{self.path.parent.name}/{self.path.name}"


@dataclass
class VideoBundle:
    title: str = ""
    upload_date: str | None = None  # YYYY-MM-DD
    duration: float = 0.0
    transcript: list[dict] = field(default_factory=list)  # [{start, text}]
    frames: list[Frame] = field(default_factory=list)
    video_path: Path | None = None
    warnings: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- YouTube

def fetch_youtube(url: str, plan_id: str, progress=lambda s: None, transcript: list[dict] | None = None) -> VideoBundle:
    vid = youtube_id(url)
    if not vid:
        raise ValueError("That doesn't look like a YouTube URL")
    b = VideoBundle()

    progress("Fetching transcript")
    try:
        # a transcript the user pasted (YouTube -> "Show transcript") beats asking YouTube,
        # which often blocks cloud servers
        b.transcript = transcript or youtube_transcript(vid)
    except Exception as e:  # captions disabled, region blocked, etc.
        if type(e).__name__ in ("VideoUnavailable", "InvalidVideoId"):
            raise RuntimeError("This YouTube video is unavailable (deleted, private or wrong link). Try another link.")
        b.warnings.append(f"No transcript from YouTube ({type(e).__name__}); relying on frames only")
        log.warning("transcript failed: %s", e)

    progress("Downloading video (low resolution) for key frames")
    try:
        info = _ytdlp_download(vid)
        b.title = info.get("title") or ""
        d = info.get("upload_date")
        if d and len(d) == 8:
            b.upload_date = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        b.duration = float(info.get("duration") or 0)
        b.video_path = Path(info["_path"]) if info.get("_path") else None
    except Exception as e:
        b.warnings.append(f"Could not download the video ({type(e).__name__}: {str(e)[:160]}); no screenshots")
        log.warning("yt-dlp failed: %s", e)
        b.title = b.title or _oembed_title(vid)

    if b.video_path and b.video_path.exists():
        progress("Sampling key frames")
        try:
            b.frames = extract_frames(b.video_path, plan_id, b.duration)
        except Exception as e:
            b.warnings.append(f"Frame extraction failed: {e}")

    if not b.transcript and not b.frames:
        why = " ".join(b.warnings).lower()
        if any(k in why for k in ("videounavailable", "video is unavailable", "private video", "has been removed")):
            raise RuntimeError("This YouTube video is unavailable (deleted, private or blocked in your region). Try another link.")
        if "sign in to confirm" in why or "age" in why and "restricted" in why:
            raise RuntimeError("YouTube blocked this server (it asks for a sign-in / bot check). "
                               "Paste the video's transcript below instead: on YouTube open the video, click ...more → Show transcript, select it all and copy.")
        raise RuntimeError("Got neither a transcript nor frames from this video. " + " | ".join(b.warnings))
    return b


def _oembed_title(video_id: str) -> str:
    """Title from YouTube's public oEmbed endpoint (works when downloads are blocked)."""
    try:
        import json, urllib.request
        u = f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video_id}&format=json"
        with urllib.request.urlopen(u, timeout=10) as r:
            return json.load(r).get("title", "")
    except Exception:
        return ""


def youtube_transcript(video_id: str) -> list[dict]:
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    try:
        fetched = api.fetch(video_id, languages=["en", "en-IN", "en-US", "en-GB"])
    except Exception:
        # no English captions (e.g. a Hindi tutorial): ask YouTube to translate them to English,
        # because the offline heuristic only understands English ("click X", "enter Y")
        t = next(iter(api.list(video_id)))
        try:
            fetched = t.translate("en").fetch() if t.is_translatable else t.fetch()
        except Exception as e:
            log.warning("caption translation failed (%s); using %s captions", e, t.language_code)
            fetched = t.fetch()
    return [{"start": round(float(s.start), 2), "text": s.text.replace("\n", " ").strip()} for s in fetched if s.text.strip()]


def _ytdlp_download(video_id: str) -> dict:
    import yt_dlp

    out = VIDEOS_DIR / f"{video_id}.%(ext)s"
    opts = {
        # video only (frames don't need audio, and no merge step); 720p so UI labels stay readable
        "format": "bv*[height<=720][vcodec^=avc1]/bv*[height<=720]/18/b[height<=720]/bv*/b",
        "outtmpl": str(out),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "ffmpeg_location": ffmpeg_path() or None,
        # YouTube now needs a JavaScript runtime to solve its download challenges, otherwise
        # stream URLs randomly fail with "HTTP Error 403". Uses Deno or Node, whichever is installed
        # (plus the yt-dlp-ejs package from requirements.txt).
        "js_runtimes": {"deno": {}, "node": {}},
        "retries": 5,
    }
    url = f"https://www.youtube.com/watch?v={video_id}"
    last: Exception | None = None
    for attempt in range(3):  # 403s are often transient: a fresh extraction gets new stream URLs
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
                info["_path"] = ydl.prepare_filename(info)
            return info
        except Exception as e:
            last = e
            log.warning("yt-dlp attempt %d failed: %s", attempt + 1, e)
    raise last  # type: ignore[misc]


# ---------------------------------------------------------------- frames

def video_duration(path: Path) -> float:
    try:
        import imageio_ffmpeg

        _, secs = imageio_ffmpeg.count_frames_and_secs(str(path))
        return float(secs)
    except Exception:
        return 0.0


def extract_frames(video: Path, plan_id: str, duration: float = 0.0, max_frames: int = MAX_FRAMES) -> list[Frame]:
    ff = ffmpeg_path()
    if not ff:
        raise RuntimeError("ffmpeg not found (pip install imageio-ffmpeg)")
    duration = duration or video_duration(video)
    if duration <= 0:
        duration = 60.0
    interval = max(duration / max_frames, 1.0)
    out_dir = FRAMES_DIR / plan_id
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.jpg"):
        old.unlink()
    # sample in the middle of each interval so we skip fades at the boundaries
    cmd = [
        ff, "-hide_banner", "-loglevel", "error", "-ss", f"{interval / 2:.2f}", "-i", str(video),
        "-vf", f"fps=1/{interval:.3f},scale='min(960,iw)':-2", "-q:v", "4", "-frames:v", str(max_frames),
        str(out_dir / "%03d.jpg"),
    ]
    subprocess.run(cmd, check=True, capture_output=True, timeout=600)
    frames = []
    for i, p in enumerate(sorted(out_dir.glob("*.jpg"))):
        frames.append(Frame(index=i, timestamp=round(interval / 2 + i * interval, 2), path=p))
    return frames


# ---------------------------------------------------------------- uploads: captions & speech

_TS = r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"


def parse_captions(text: str) -> list[dict]:
    """Parse .srt / .vtt, or plain text lines like '00:12 Click Login'."""
    out: list[dict] = []
    blocks = re.split(r"\n\s*\n", text.replace("\r", ""))
    for blk in blocks:
        m = re.search(_TS + r"\s*-->", blk)
        if m:
            h, mi, s, ms = (int(x) for x in m.groups())
            start = h * 3600 + mi * 60 + s + ms / 1000
            lines = [ln for ln in blk.split("\n") if "-->" not in ln and not ln.strip().isdigit() and ln.strip() and ln.strip() != "WEBVTT"]
            body = re.sub(r"<[^>]+>", "", " ".join(lines)).strip()
            if body:
                out.append({"start": round(start, 2), "text": body})
    if out:
        return out
    # plain text: "00:12 Click Login", or YouTube's "Show transcript" copy (a timestamp line, then the text)
    pending: float | None = None
    youtube_style = bool(re.search(r"^\s*(?:\d+:)?\d{1,2}:\d{2}\s*$", text, re.M))
    for ln in text.splitlines():
        ln = ln.strip()
        if not ln or _SPOKEN_TIME.match(ln):  # skip blanks and screen-reader labels like "2 minutes, 5 seconds"
            continue
        m = re.match(r"(?:(\d+):)?(\d{1,2}):(\d{2})(?:\s+(.*))?$", ln)
        if m:
            start = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            if m.group(4):
                out.append({"start": float(start), "text": m.group(4).strip()})
            else:
                pending = float(start)
            continue
        if pending is None and youtube_style and out:
            out[-1]["text"] += " " + ln  # a wrapped line of the previous timestamped segment
            continue
        out.append({"start": pending if pending is not None else float(len(out) * 5), "text": ln})
        pending = None
    return out


_SPOKEN_TIME = re.compile(r"^\d+\s+(?:hours?|minutes?|seconds?)(?:,\s*\d+\s+(?:minutes?|seconds?))*$", re.I)


def whisper_transcribe(video: Path) -> list[dict] | None:
    """Optional: speech-to-text with faster-whisper if it is installed."""
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except Exception:
        return None
    model = WhisperModel("base", device="auto", compute_type="int8")
    segments, _ = model.transcribe(str(video), vad_filter=True)
    return [{"start": round(seg.start, 2), "text": seg.text.strip()} for seg in segments if seg.text.strip()]


def whisper_installed() -> bool:
    try:
        import faster_whisper  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False
