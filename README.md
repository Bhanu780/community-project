# Saksham: watch the tutorial, then do it for real

**wHACKiest 2026 · Track 2 · Team Mild Autism (DSCE)**

People learn online tasks (filing ITR, applying for a passport) from YouTube videos, then get lost because the real site no longer looks like the video.
Saksham **watches the tutorial, extracts the steps, grounds each step on the live website, and draws a guided overlay on the real page.**
It says "click here, enter this", and it flags drift: *"this step no longer exists (the video is from 2022), do this instead"*.

```
 YouTube URL / uploaded video                 live website (any tab)
            │                                          │
            ▼                                          ▼
 ┌──────────────────────┐   steps + frames   ┌──────────────────────────┐
 │  Video pipeline       │ ─────────────────▶ │  Chrome extension (MV3)  │
 │  yt-dlp · ffmpeg ·    │                    │  DOM snapshot ──▶ backend │
 │  transcript/Whisper · │                    │  Shadow-DOM overlay:      │
 │  Claude vision        │◀── /api/ground ─── │  highlight, tooltip,      │
 └──────────┬───────────┘   (step, DOM, shot) │  drift alerts, next/back  │
            ▼                                  └──────────────────────────┘
 ┌──────────────────────┐   ┌──────────────────────┐
 │ Grounding engine      │   │ SQLite plan cache     │  each video is processed once
 │ lexical + structure + │   └──────────────────────┘
 │ look-ahead → Claude   │
 │ re-rank → match /     │   React web app: paste a video, see the steps, "Start guide"     
 │ moved / removed       │
 └──────────────────────┘
```

| Folder | What it is |
|---|---|
| `backend/` | Python **FastAPI**: video → steps, and step + DOM snapshot → element + drift status |
| `extension/` | **Chrome extension** (Manifest V3, TypeScript, Shadow-DOM overlay) |
| `frontend/` | **React + Vite** web app: paste a video, see the steps, launch guidance |
| `eval/` | Grounding-accuracy metric + labelled dataset ([eval/README.md](eval/README.md)) |
| `demo-site/` | A **fictional** tax portal ("TaxEase") in two versions: today's and `2022/`, for the drift demo |
| `demo-video/` | A narrated "2022 tutorial" video (+ `.srt`) recorded on the old portal, to test uploads |
| `tools/` | Generators for the demo site/assets, plus a harness to test the overlay without installing the extension |

---

## Setup (Windows, about 5 minutes)

You need **Python 3.10+**, **Node 18+** and **Chrome** (or Edge). ffmpeg is installed automatically via pip (`imageio-ffmpeg`).
Node is also used by yt-dlp to solve YouTube's download checks; without it, YouTube downloads fail with "HTTP Error 403".

**Non-English videos:** offline mode only understands English narration. For a Hindi or other-language video it uses YouTube's English translation if there is one. Otherwise it needs the API key, because Claude reads any language.

**1. Backend**

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

Open `backend\.env` and paste your Anthropic API key after `ANTHROPIC_API_KEY=`. You get it from https://console.anthropic.com.
It's optional: without a key everything runs in **offline mode** (see below).

```powershell
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

Check http://localhost:8000/api/health. API docs are at http://localhost:8000/docs.

**2. Web app** (new terminal)

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173. Or run `npm run build`: the backend then serves the built app at http://localhost:8000.

**3. Extension** (new terminal)

```powershell
cd extension
npm install
npm run build
```

Then open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked** and pick the `extension\dist` folder. Reload the web app tab: the status at the top right should say **Ready**.

---

## Demo script (the 2-minute "wow")

1. In the web app, pick **"How to file ITR-1 online… (2022 tutorial, demo)"**. That's a tutorial recorded on the 2022 version of the fictional portal ([demo-site/2022/](demo-site/2022/index.html)).
2. Click **Start guide →**. The current portal opens in a new tab. A **ghost cursor** flies to the exact button or field and taps it, like the person in the video doing it for you. A small glass label says what to do ("Click 'Login'", "Type your PAN here"), and a slim dock at the bottom holds ‹ › controls. There's no backdrop and no box over the page: the label fades when your mouse comes near and never blocks clicks.
3. Follow along. Highlights auto-advance when you click, type or select. Watch for:
   - **Step 1 "Login Here"** → amber *Changed*: "It was 'Login Here', now it's 'Login'"
   - **Step 9 "Filing of Income Tax Return"** → *Changed*: now "File Income Tax Return"
   - **Step 13 "Let's Get Started"** → red ***Step removed***: "This step no longer exists (the video is from 2022). Do this instead: Select 'Individual'", with the old video frame shown for comparison
   - **Step 16 "ITR Form Name"** → offline mode says *Not sure*. After you click "I know which ITR form…" it re-scans and finds the new dropdown. With Claude on, it tells you to click that card first.
   - **Step 20 "Preview and Submit Return"** → *Changed*: now "Proceed to Validation"
4. Passwords: the password step is marked 🔒. The overlay never reads input values and the DOM snapshot never includes them.

To try the **video pipeline**: in the web app click **or upload a video file** and select `demo-video\itr-2022-tutorial.mp4` together with its `.srt` file.
Or paste any YouTube tutorial link (that needs internet; extraction quality needs the API key).

## What works without an API key, and what needs one

| Feature | Offline mode (no key) | With `ANTHROPIC_API_KEY` |
|---|---|---|
| YouTube transcript, download, key frames | ✅ | ✅ |
| Step extraction | transcript heuristic ("click X", "enter Y in Z"), so frames are only attached as screenshots | **Claude vision** reads the frames + transcript: exact labels, values, sensitive fields |
| Grounding | lexical + structural matcher with synonyms, action/element fit and look-ahead | + **Claude re-rank** with the video frame and a live screenshot; writes the "do this instead" advice |
| Drift flags | renamed (`moved`), skipped screens (`removed` → skip ahead), lone renamed buttons | also "hidden behind another control", "do X instead" in plain words |
| Uploaded video without captions | frames only | frames → Claude (install `faster-whisper` for speech-to-text) |

Model defaults to `claude-opus-5-5` (set `CLAUDE_MODEL` / `CLAUDE_GROUNDING_MODEL` in `.env`). Requests use structured outputs and server-side refusal fallback.

## API

| Endpoint | What it does |
|---|---|
| `GET /api/health` | mode (claude / offline), ffmpeg, whisper |
| `POST /api/plans` `{video_url, target_site}` | start extraction from a YouTube link (cached per video; `force: true` to redo) |
| `POST /api/plans/upload` (multipart: `video`, optional `captions`, `title`, `target_site`, `video_date`) | extraction from a video file |
| `GET /api/plans`, `GET/PUT/DELETE /api/plans/{id}` | list, read, edit steps, delete |
| `POST /api/ground` `{plan_id, step_index, page: {url, title, elements[], screenshot?}}` | → `{status: match\|moved\|removed\|unsure, element_id, confidence, message, alternative: {element_id, message, skip_to}}` |

A step looks like `{action, target_text, target_description, input_value, page_hint, timestamp, screenshot, sensitive, notes}`.

## How grounding works (the hard part)

1. **Snapshot**: the extension walks the live DOM and sends a compact list of interactive elements: text, label (`<label for>`, wrapping label, `aria-label`), placeholder, role, type, nearest heading ("section"), nearby text, visibility. It tags each with `data-saksham-id`. No input values.
2. **Score** every element against the video step: token F1 with web-UI synonyms (`sign in = login`, `proceed = continue`, `e-file`…), character-trigram cosine, edit ratio, plus action fit (typing needs an input, selecting needs a select/radio), context match and a visibility penalty.
3. **Decide drift**: high score with the same label → `match`; high/medium score with a different label → `moved`; the step isn't here but a *later* step is → `removed` + skip ahead; a renamed lone main button → `moved`; otherwise `unsure`.
4. **Claude re-rank** (with key): the top candidates plus the next steps' candidates, the video frame and a live screenshot go to Claude. It picks the element and the status and writes the guidance.
5. The overlay re-grounds on page changes (new page, SPA route, menu opened), so hidden menus and revealed sections are handled.

## Evaluation

```powershell
backend\.venv\Scripts\python eval\evaluate.py
```

On the 2 bundled demo videos (44 steps): **97.7% grounded correctly offline**. This set is optimistic because it was built alongside the matcher.
The track metric is **10 real videos**. [eval/README.md](eval/README.md) explains how to label them with the extension's *Export page snapshot* button.

## Tests

```powershell
cd backend
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest -q
```

## Testing the overlay without installing the extension

`tools/ext-harness.js` loads the built extension into any page with a fake `chrome.*` API (instructions are at the top of the file). `tools/e2e-driver.js` uses it to click through the whole demo flow automatically.

## Regenerating the demo assets

```powershell
python tools\build_demo_site.py
backend\.venv\Scripts\python tools\make_demo_assets.py
```

These rebuild the demo site, the seed plans, `eval/dataset.json`, the 2022 screenshots (headless Edge/Chrome) and the demo video.

## Deploy (Render, free tier)

The whole app runs as **one Docker service**: the backend also serves the web app at `/` and the demo portal at `/demo/`.

1. Sign in at https://render.com with GitHub.
2. **New → Blueprint**, pick this repository. Render reads [`render.yaml`](render.yaml) and builds the [`Dockerfile`](Dockerfile).
3. When asked, paste your `ANTHROPIC_API_KEY` (optional: without it the app runs in offline mode). Click **Apply**.
4. After the first build (about 5 minutes), open `https://<your-service>.onrender.com`.
5. In the Chrome extension popup → **Settings**, set the backend URL to that address and **Save**. The web app's *Start guide* button then works on the deployed site.

Good to know:
- The free tier sleeps after 15 minutes idle; the first request after that takes about a minute to wake up.
- Its disk is temporary: tutorials you add disappear on redeploy (the demo tutorials always come back).
- YouTube often blocks cloud servers ("Sign in to confirm you're not a bot"), for both the transcript and the download. With the extension installed, Saksham then reads the transcript **through your own browser** (it opens the video in a background tab, clicks *Show transcript* and closes it), which YouTube doesn't block. Without the extension the web app shows a **Paste the transcript instead** box: on YouTube click *...more → Show transcript*, copy it all and paste it. You get the steps, without screenshots. Uploading the video file always works too, and running the backend on your own PC avoids the block.

Any Docker host works the same way: `docker build -t saksham . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY=... saksham`.

## Privacy and safety

- Guide only: Saksham never clicks or types for you, and never touches passwords or OTPs. Sensitive steps are marked 🔒.
- The DOM snapshot has no input values. The optional page screenshot (popup → "Send page screenshot") goes only to *your* backend, and from there to Claude if a key is set.
- API keys live in `backend/.env` (git-ignored) and are never hard-coded.
- The demo portal is fictional and labelled as such on every page.
