"""Builds every demo asset from ONE spec of the ITR flow:

  backend/seed/plans/demo-itr-2022.json   step plan of the "2022 tutorial" (recorded on demo-site/2022)
  backend/seed/plans/demo-itr-2025.json   step plan of a "2025 tutorial" (recorded on today's demo-site)
  backend/seed/frames/demo-itr-2022/*.png screenshots of the 2022 site (headless Edge/Chrome)
  eval/dataset.json                       labelled grounding dataset for both plans
  demo-video/itr-2022-tutorial.mp4 + .srt a narrated slideshow "tutorial video" to test the upload pipeline

Run:  python tools/make_demo_assets.py         (screenshots/video need Edge or Chrome; skipped otherwise)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "demo-site"
SEED = ROOT / "backend" / "seed"
FRAMES = SEED / "frames" / "demo-itr-2022"

# page in 2022 site, page in today's site, action, 2022 label, description, value, sensitive,
# narration, today's label (None = gone), expected drift status on today's site
FLOW = [
    ("index", "index", "click", "Login Here", "Orange button at the top right of the header", None, False,
     "First open the portal and click on the Login Here button at the top right.", "Login", "moved"),
    ("login", "login", "type", "Enter PAN / User ID", "Text field on the login page", "<your PAN>", False,
     "Enter your PAN in the User ID field.", "PAN / Aadhaar / Other User ID", "moved"),
    ("login", "login", "click", "Continue", "Blue button below the User ID field", None, False,
     "Then click Continue.", "Continue", "match"),
    ("login-password", "login-password", "check", "Please confirm your secure access message", "Checkbox above the password", None, False,
     "Tick the box to confirm your secure access message.", "Please confirm your secure access message", "match"),
    ("login-password", "login-password", "type", "Password", "Password field", None, True,
     "Now type your password.", "Password", "match"),
    ("login-password", "login-password", "click", "Continue", "Blue button below the password", None, False,
     "Click Continue to log in.", "Continue", "match"),
    ("dashboard#menu", "dashboard", "click", "e-File", "e-File menu in the top navigation bar", None, False,
     "On the dashboard, click on the e-File menu.", "e-File", "match"),
    ("dashboard#menu", "dashboard", "click", "Income Tax Returns", "Item in the e-File dropdown", None, False,
     "Click Income Tax Returns.", "Income Tax Returns", "match"),
    ("dashboard#menu", "dashboard", "click", "Filing of Income Tax Return", "Sub-menu link under Income Tax Returns", None, False,
     "Then click on 'Filing of Income Tax Return'.", "File Income Tax Return", "moved"),
    ("file-itr", "file-itr", "select", "Select Assessment Year", "Dropdown at the top of the form", "AY 2022-23", False,
     "Select 'AY 2022-23' from the Assessment Year dropdown.", "Select Assessment Year", "match"),
    ("file-itr", "file-itr", "select", "Online", "Mode of Filing radio option", "Online", False,
     "Choose 'Online' as the mode of filing.", "Online", "match"),
    ("file-itr", "file-itr", "click", "Continue", "Blue button at the bottom of the form", None, False,
     "Click Continue.", "Continue", "match"),
    ("start", "itr-status", "click", "Let's Get Started", "Blue button on the Start new filing page", None, False,
     "Click on 'Let's Get Started'.", None, "removed"),
    ("itr-status", "itr-status", "select", "Individual", "Status radio option", "Individual", False,
     "Select 'Individual' as your status.", "Individual", "match"),
    ("itr-status", "itr-status", "click", "Proceed", "Blue button below the status options", None, False,
     "Click on the Proceed button.", "Continue", "moved"),
    ("itr-type", "itr-type", "select", "ITR Form Name", "Dropdown listing ITR-1 to ITR-4", "ITR-1", False,
     "Select 'ITR-1' from the ITR Form Name dropdown.", None, "removed"),
    ("itr-type", "itr-type", "click", "Proceed with ITR-1", "Blue button below the dropdown", None, False,
     "Click 'Proceed with ITR-1'.", "Proceed with ITR-1", "match"),
    ("reason", "reason", "select", "Taxable income is more than basic exemption limit", "Reason for filing radio option",
     "Taxable income is more than basic exemption limit", False,
     "Select 'Taxable income is more than basic exemption limit' as the reason.",
     "Taxable income is more than basic exemption limit", "match"),
    ("reason", "reason", "click", "Continue", "Blue button below the reasons", None, False,
     "Click Continue.", "Continue", "match"),
    ("summary", "summary", "click", "Preview and Submit Return", "Blue button below the return summary", None, False,
     "Check the summary and click 'Preview and Submit Return'.", "Proceed to Validation", "moved"),
    ("verify", "verify", "select", "e-Verify now", "Verification radio option", "e-Verify now", False,
     "Choose 'e-Verify now'.", "e-Verify now", "match"),
    ("verify", "verify", "click", "Continue", "Blue button at the bottom", None, False,
     "Click Continue to finish.", "Continue", "match"),
]
# steps the 2025 tutorial has instead of removed ones
NEW_STEPS_2025 = {
    15: [("itr-type", "click", "I know which ITR form I need to file", "Card on the right", None),
         ("itr-type", "select", "Select ITR", "Dropdown that appears after choosing the card", "ITR-1")],
}
SECONDS_PER_STEP = 4


def seed_plans() -> None:
    (SEED / "plans").mkdir(parents=True, exist_ok=True)
    steps22 = []
    for i, (p22, _, act, label, desc, val, sens, narr, _, _) in enumerate(FLOW):
        shot = p22.replace("#menu", "-menu")
        steps22.append(dict(index=i, action=act, target_text=label, target_description=desc, input_value=val,
                            page_hint=p22.split("#")[0].replace("-", " ").title(), timestamp=i * SECONDS_PER_STEP + 1,
                            screenshot=f"/seed/frames/demo-itr-2022/{shot}.png", sensitive=sens, notes=""))
    plan22 = dict(id="demo-itr-2022", title="How to file ITR-1 online, step by step (2022 tutorial, demo)",
                  source_url="demo-video/itr-2022-tutorial.mp4", source_type="demo", video_date="2022-07-15",
                  target_site="", extractor="hand-labelled seed",
                  warnings=["Demo plan: recorded on the 2022 version of the fictional TaxEase portal"],
                  transcript=[{"start": s["timestamp"], "text": FLOW[s["index"]][7]} for s in steps22], steps=steps22)
    steps25 = []
    for i, (_, pnow, act, _, desc, val, sens, _, now, status) in enumerate(FLOW):
        if i in NEW_STEPS_2025:
            for (pg, a, lab, d, v) in NEW_STEPS_2025[i]:
                steps25.append(dict(action=a, target_text=lab, target_description=d, input_value=v,
                                    page_hint=pg.replace("-", " ").title(), sensitive=False))
            continue
        if now is None:
            continue
        steps25.append(dict(action=act, target_text=now, target_description=desc, input_value=val,
                            page_hint=pnow.replace("-", " ").title(), sensitive=sens))
    for i, s in enumerate(steps25):
        s.update(index=i, timestamp=i * SECONDS_PER_STEP + 1, screenshot=None, notes="")
    plan25 = dict(id="demo-itr-2025", title="File ITR-1 online in 2025 (current site, demo)", source_url="",
                  source_type="demo", video_date="2025-07-01", target_site="", extractor="hand-labelled seed",
                  warnings=["Demo plan: recorded on today's version of the fictional TaxEase portal"], transcript=[],
                  steps=steps25)
    for plan in (plan22, plan25):
        (SEED / "plans" / f"{plan['id']}.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
        print("wrote seed plan", plan["id"], len(plan["steps"]), "steps")

    # ---- eval dataset (pages are today's site; labels say which element is correct, or that it's gone)
    labels22 = []
    for i, (_, pnow, *_rest) in enumerate(FLOW):
        now, status = FLOW[i][8], FLOW[i][9]
        lab = {"step": i, "page": f"../demo-site/{pnow}.html", "expect": status}
        if now:
            lab["element_text"] = now
        if i == 12:
            lab["alternative_text"] = "Individual"
        if i == 15:
            lab["alternative_text"] = "I know which ITR form I need to file"
        labels22.append(lab)
    pages25 = []
    for (_, pnow, _a, _l, _d, _v, _s, _n, now, _st) in FLOW:
        if now is not None:
            pages25.append(pnow)
    labels25 = []
    j = 0
    for i, (_, pnow, *_r) in enumerate(FLOW):
        if i in NEW_STEPS_2025:
            for (pg, _a, lab, _d, _v) in NEW_STEPS_2025[i]:
                labels25.append({"step": j, "page": f"../demo-site/{pg}.html", "expect": "match", "element_text": lab})
                j += 1
            continue
        if FLOW[i][8] is None:
            continue
        labels25.append({"step": j, "page": f"../demo-site/{pnow}.html", "expect": "match", "element_text": FLOW[i][8]})
        j += 1
    dataset = {
        "description": "Grounding accuracy dataset. Each video = a step plan + labelled pages. "
                       "Add real videos with the same format (see eval/README.md).",
        "videos": [
            {"name": "ITR-1 tutorial from 2022 on today's site (drift)", "plan": "demo-itr-2022", "labels": labels22},
            {"name": "ITR-1 tutorial from 2025 on today's site (no drift)", "plan": "demo-itr-2025", "labels": labels25},
        ],
    }
    (ROOT / "eval").mkdir(exist_ok=True)
    (ROOT / "eval" / "dataset.json").write_text(json.dumps(dataset, indent=2), encoding="utf-8")
    print("wrote eval/dataset.json")


def find_browser() -> str | None:
    cands = [
        os.environ.get("BROWSER_PATH", ""),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "",
    ]
    return next((c for c in cands if c and Path(c).exists()), None)


def screenshots() -> bool:
    browser = find_browser()
    if not browser:
        print("No Edge/Chrome found: skipping screenshots and demo video")
        return False
    FRAMES.mkdir(parents=True, exist_ok=True)
    done = set()
    for (p22, *_r) in FLOW:
        if p22 in done:
            continue
        done.add(p22)
        name, _, frag = p22.partition("#")
        url = (SITE / "2022" / f"{name}.html").as_uri() + (f"#{frag}" if frag else "")
        out = FRAMES / f"{p22.replace('#menu', '-menu')}.png"
        subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--screenshot={out}",
                        "--window-size=1280,760", url], capture_output=True, timeout=60)
        print("screenshot", out.name, "ok" if out.exists() else "FAILED")
    return True


def demo_video() -> None:
    try:
        import imageio_ffmpeg

        ff = shutil.which("ffmpeg") or imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ff = shutil.which("ffmpeg")
    if not ff:
        print("No ffmpeg (pip install imageio-ffmpeg): skipping demo video")
        return
    out_dir = ROOT / "demo-video"
    out_dir.mkdir(exist_ok=True)
    lst = out_dir / "frames.txt"
    lines = []
    for (p22, *_r) in FLOW:
        img = FRAMES / f"{p22.replace('#menu', '-menu')}.png"
        lines.append(f"file '{img.as_posix()}'\nduration {SECONDS_PER_STEP}")
    lines.append(f"file '{(FRAMES / 'verify.png').as_posix()}'")
    lst.write_text("\n".join(lines), encoding="utf-8")
    mp4 = out_dir / "itr-2022-tutorial.mp4"
    subprocess.run([ff, "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst),
                    "-vf", "scale=1280:-2,format=yuv420p", "-r", "10", str(mp4)], check=True)
    lst.unlink()
    srt = []
    for i, row in enumerate(FLOW):
        a, b = i * SECONDS_PER_STEP, (i + 1) * SECONDS_PER_STEP - 0.5
        ts = lambda t: f"00:{int(t) // 60:02d}:{int(t) % 60:02d},{int((t % 1) * 1000):03d}"
        srt.append(f"{i + 1}\n{ts(a)} --> {ts(b)}\n{row[7]}\n")
    (out_dir / "itr-2022-tutorial.srt").write_text("\n".join(srt), encoding="utf-8")
    print("wrote", mp4.relative_to(ROOT), "and .srt")


if __name__ == "__main__":
    seed_plans()
    if "--no-media" not in sys.argv and screenshots():
        demo_video()
