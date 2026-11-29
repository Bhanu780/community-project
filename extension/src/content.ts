// Content script: runs the guide on the tab being guided, and bridges the Saksham web app to the extension.
import { Overlay } from "./overlay";
import { findById, snapshot } from "./snapshot";
import { GroundResult, KNOWN_WEB_APPS, Msg, Plan, Settings, Step } from "./types";

function send<T = any>(msg: Msg): Promise<T> {
  return new Promise((resolve, reject) => {
    chrome.runtime.sendMessage(msg, (r) => {
      if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
      if (!r?.ok) return reject(new Error(r?.error || "extension error"));
      resolve(r.data as T);
    });
  });
}

// wait for a repaint (so the hidden overlay is out of the screenshot); background tabs pause
// requestAnimationFrame, so fall back to a short timeout instead of hanging
const nextFrame = () =>
  new Promise<void>((r) => {
    requestAnimationFrame(() => requestAnimationFrame(() => r()));
    setTimeout(r, 150);
  });

class Guide {
  private overlay: Overlay;
  private run_id = 0;
  private result: GroundResult | null = null;
  private target: HTMLElement | null = null;
  private altTarget: HTMLElement | null = null;
  private observer: MutationObserver | null = null;
  private retries = 0;
  private frames = new Map<string, string | null>();
  private lastUrl = location.href;

  constructor(private plan: Plan, private idx: number) {
    this.overlay = new Overlay({
      back: () => this.go(Math.max(0, this.idx - 1)),
      next: () => this.go(this.idx + 1),
      rescan: () => this.run(),
      stop: () => this.stop(),
      skipTo: (i) => this.go(i),
      useAlternative: () => this.overlay.focusAlternative(),
    });
    document.addEventListener("click", this.onClick, true);
    document.addEventListener("change", this.onChange, true);
    setInterval(() => {
      if (location.href !== this.lastUrl) {
        this.lastUrl = location.href; // single-page app navigation
        this.run();
      }
    }, 1000);
    this.run();
  }

  private get step(): Step | undefined {
    return this.plan.steps[this.idx];
  }

  async run() {
    const id = ++this.run_id;
    this.observer?.disconnect();
    const step = this.step;
    const total = this.plan.steps.length;
    if (!step) {
      this.overlay.finished(total);
      return;
    }
    this.overlay.loading(step, total);
    try {
      const snap = snapshot();
      this.overlay.setVisible(false); // keep our overlay out of the screenshot
      await nextFrame();
      let res: GroundResult;
      try {
        res = await send<GroundResult>({ type: "ground", snapshot: snap, withScreenshot: true });
      } finally {
        this.overlay.setVisible(true);
      }
      if (id !== this.run_id) return; // a newer run started
      this.result = res;
      this.target = res.status !== "removed" ? findById(res.element_id) : null;
      this.altTarget = findById(res.alternative?.element_id);
      // marks for automated tests / debugging: which element the guide points at right now
      document.querySelectorAll("[data-saksham-current]").forEach((e) => e.removeAttribute("data-saksham-current"));
      this.target?.setAttribute("data-saksham-current", "target");
      this.altTarget?.setAttribute("data-saksham-current", "alternative");
      const frame = await this.frame(step);
      if (id !== this.run_id) return;
      this.overlay.show(step, total, res, this.plan.video_date, frame, this.target, this.altTarget);
      if (res.status === "unsure" || (!this.target && !this.altTarget)) this.watchForChanges();
      else this.retries = 0;
    } catch (e: any) {
      if (id === this.run_id) this.overlay.error(step, total, String(e?.message || e));
    }
  }

  /** The page may still be loading or a menu may open later: re-ground on DOM changes (a few times). */
  private watchForChanges() {
    if (this.retries >= 4) return;
    let t: number | undefined;
    this.observer = new MutationObserver(() => {
      clearTimeout(t);
      t = window.setTimeout(() => {
        this.retries++;
        this.run();
      }, 1200);
    });
    this.observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden"] });
  }

  private async frame(step: Step): Promise<string | null> {
    if (!step.screenshot) return null;
    if (!this.frames.has(step.screenshot)) {
      this.frames.set(step.screenshot, await send<string | null>({ type: "fetchImage", path: step.screenshot }).catch(() => null));
    }
    return this.frames.get(step.screenshot) || null;
  }

  async go(i: number) {
    this.idx = Math.max(0, Math.min(i, this.plan.steps.length));
    this.retries = 0;
    await send({ type: "setStep", index: this.idx });
    this.run();
  }

  private hits(el: HTMLElement | null, t: EventTarget | null): boolean {
    if (!el || !(t instanceof Node)) return false;
    if (el.contains(t)) return true;
    const lab = (el as HTMLInputElement).labels?.[0] || el.closest("label");
    return !!lab && lab.contains(t);
  }

  // auto-advance when the learner does the highlighted thing
  private onClick = (e: MouseEvent) => {
    const step = this.step;
    if (!step || (e.target as Element)?.closest?.("#saksham-overlay-host")) return;
    if (this.hits(this.altTarget, e.target)) {
      const skip = this.result?.alternative?.skip_to;
      this.advanceSoon(skip != null ? skip + 1 : this.idx + 1);
      return;
    }
    if (!this.hits(this.target, e.target)) return;
    const el = this.target!;
    const isField = el.matches("input[type=text],input[type=password],input[type=email],input[type=number],input:not([type]),textarea,select");
    if (step.action === "type" || (step.action === "select" && el.tagName === "SELECT") || isField) return; // wait for change
    this.advanceSoon(this.idx + 1);
  };

  private onChange = (e: Event) => {
    if (!this.hits(this.target, e.target)) return;
    const el = e.target as HTMLInputElement | HTMLSelectElement;
    // we only check that *something* was entered; the value itself is never read out or sent anywhere
    if ("value" in el && el.value === "" && el.type !== "checkbox" && el.type !== "radio") return;
    this.advanceSoon(this.idx + 1);
  };

  private advanceSoon(i: number) {
    // one user action can fire several events (a checkbox fires click AND change): advance once per step
    if (this.result === null || this.result.step_index !== this.idx) return;
    this.result = null;
    this.target = this.altTarget = null;
    this.idx = i;
    // persist first: the click may navigate to a new page, where a fresh content script resumes
    send({ type: "setStep", index: i }).catch(() => {});
    setTimeout(() => this.run(), 450);
  }

  async stop() {
    await send({ type: "stop" }).catch(() => {});
    document.removeEventListener("click", this.onClick, true);
    document.removeEventListener("change", this.onChange, true);
    this.observer?.disconnect();
    this.overlay.destroy();
    guide = null;
  }
}

let guide: Guide | null = null;

async function init() {
  if (window.top !== window) return; // only the top frame
  let state: { active: boolean; plan?: Plan; stepIndex?: number; settings: Settings };
  try {
    state = await send({ type: "getState" });
  } catch {
    return;
  }
  setupBridge(state.settings);
  if (state.active && state.plan) guide = new Guide(state.plan, state.stepIndex || 0);
}

// ---------------------------------------------------------------- web app bridge
// The Saksham web app posts {source:"saksham-web", type:"LAUNCH", planId, url}. We only listen on the
// web app's own origins (localhost dev server / backend), never on arbitrary sites.
function setupBridge(settings: Settings) {
  const allowed = new Set(["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000", ...KNOWN_WEB_APPS]);
  try {
    allowed.add(new URL(settings.backendUrl).origin);
  } catch {}
  if (!allowed.has(location.origin)) return;
  const reply = (data: object) => window.postMessage({ source: "saksham-ext", ...data }, location.origin);
  window.addEventListener("message", async (e) => {
    if (e.source !== window || e.origin !== location.origin || e.data?.source !== "saksham-web") return;
    if (e.data.type === "PING") reply({ type: "PONG" });
    if (e.data.type === "TRANSCRIPT") {
      try {
        const data = await send<{ text: string; title: string }>({ type: "transcript", videoId: String(e.data.videoId) });
        reply({ type: "TRANSCRIPT_RESULT", videoId: e.data.videoId, ...data });
      } catch (err: any) {
        reply({ type: "TRANSCRIPT_ERROR", videoId: e.data.videoId, error: String(err?.message || err) });
      }
    }
    if (e.data.type === "LAUNCH") {
      try {
        // the tutorial lives on the backend that serves this web app (the Vite dev server's backend is :8000)
        const backendUrl = location.port === "5173" ? `${location.protocol}//${location.hostname}:8000` : location.origin;
        await send({ type: "launch", planId: String(e.data.planId), url: String(e.data.url), backendUrl });
        reply({ type: "LAUNCHED" });
      } catch (err: any) {
        reply({ type: "ERROR", error: String(err?.message || err) });
      }
    }
  });
  reply({ type: "READY" });
}

// ---------------------------------------------------------------- popup: export snapshot for eval labelling
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg?.type === "exportSnapshot") {
    const snap = snapshot();
    const blob = new Blob([JSON.stringify(snap, null, 2)], { type: "application/json" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `snapshot-${location.hostname || "page"}-${Date.now()}.json`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    sendResponse({ ok: true, count: snap.elements.length });
  }
  if (msg?.type === "grabTranscript" && /(^|\.)youtube\.com$/.test(location.hostname)) {
    hushVideos();
    // answer at once: the result if ready, otherwise "still working" (the background asks again in a second)
    if (!transcriptResult) readYoutubeTranscript().then((r) => (transcriptResult = r));
    sendResponse(transcriptResult || { ok: false, pending: true });
  }
  if (msg?.type === "guideStatus") sendResponse({ ok: true, active: !!guide });
});

init();

// a YouTube tab Saksham opened to read a transcript: silence it right away, and make sure it closes
if (/(^|\.)youtube\.com$/.test(location.hostname)) {
  send<boolean>({ type: "amTranscriptTab" })
    .then((mine) => {
      if (!mine) return;
      hushVideos();
      setTimeout(() => send({ type: "closeMe" }).catch(() => {}), 70_000);
    })
    .catch(() => {});
}

// ---------------------------------------------------------------- YouTube: read "Show transcript"
// Runs only in the background tab the extension opened for this; does what a person would do by hand.
let transcriptBusy: Promise<any> | null = null;
let transcriptResult: { ok: boolean; text?: string; title?: string; error?: string; final?: boolean } | null = null;
function readYoutubeTranscript(): Promise<{ ok: boolean; text?: string; title?: string; error?: string; final?: boolean }> {
  transcriptBusy ||= (async () => {
    const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
    const TS_LINE = /^\s*\d{1,2}(?::\d{2}){1,2}\s*$/gm;
    const visible = (e: Element) => (e as HTMLElement).offsetParent !== null;

    // Works in any YouTube language: find things by structure, English text only as a fallback
    const panels = () =>
      [...document.querySelectorAll<HTMLElement>("ytd-engagement-panel-section-list-renderer")].filter((p) => {
        const id = p.getAttribute("target-id") || "";
        if (/comments|structured-description|ads|shopping|search_preview|youchat/i.test(id)) return false;
        return /transcript/i.test(id) || p.getAttribute("visibility") === "ENGAGEMENT_PANEL_VISIBILITY_EXPANDED" ||
          !!p.querySelector("ytd-transcript-renderer, ytd-transcript-segment-renderer, transcript-segment-view-model");
      });
    const panelText = () => {
      for (const panel of panels()) {
        // "In this video" panel has Chapters | Transcript tabs: transcript is the last tab
        const tabs = [...panel.querySelectorAll<HTMLElement>('[role="tab"]')];
        const tr = tabs.find((t) => /transcript/i.test(t.textContent || "")) || (tabs.length > 1 ? tabs[tabs.length - 1] : null);
        if (tr && tr.getAttribute("aria-selected") === "false") tr.click();
        const t = panel.innerText || "";
        if ((t.match(TS_LINE) || []).length < 2) continue; // needs real timestamped lines
        const first = t.search(/^\s*\d{1,2}(?::\d{2}){1,2}\s*$/m);
        return t.slice(first).replace(/^\s*Chapter \d+:.*$/gim, "");
      }
      return "";
    };
    const buttons = () => {
      const structural = [...document.querySelectorAll<HTMLElement>(
        "ytd-video-description-transcript-section-renderer button, ytd-video-description-transcript-section-renderer ytd-button-renderer")];
      const byLabel = [...document.querySelectorAll<HTMLElement>("button")].filter((b) =>
        /show transcript/i.test(b.getAttribute("aria-label") || b.textContent || ""));
      const all = [...new Set([...structural, ...byLabel])];
      return [...all.filter(visible), ...all.filter((b) => !visible(b))]; // visible ones first
    };

    let tries = 0;
    let lastClick = 0;
    let sawButton = false;
    for (let i = 0; i < 28; i++) { // about 21 s
      let text = panelText();
      if (text) {
        // long transcripts can still be rendering: wait until the text stops growing
        for (let k = 0; k < 6; k++) {
          await sleep(700);
          const more = panelText();
          if (more.length <= text.length) break;
          text = more;
        }
        const title = document.querySelector<HTMLElement>("h1.ytd-watch-metadata, #title h1")?.innerText?.trim() || "";
        return { ok: true, text, title };
      }
      if (Date.now() - lastClick > 5000) {
        // open the description first (the transcript button lives in it), then click the next candidate
        const expand = document.querySelector<HTMLElement>("#description-inline-expander #expand, ytd-text-inline-expander #expand");
        if (expand && visible(expand)) expand.click();
        const list = buttons();
        if (list.length) {
          sawButton = true;
          const btn = list[tries % list.length];
          btn.scrollIntoView({ block: "center" });
          btn.click();
          tries++;
          lastClick = Date.now();
        }
      }
      await sleep(750);
    }
    return {
      ok: false,
      final: true,
      error: sawButton ? "YouTube's transcript panel didn't open" : "No transcript button on this video (it may have no captions)",
    };
  })();
  const p = transcriptBusy;
  p.finally(() => { if (transcriptBusy === p) transcriptBusy = null; });
  return p;
}

// In the YouTube tab Saksham opened just to read the transcript: never let the video play
let hushed = false;
function hushVideos() {
  if (hushed) return;
  hushed = true;
  const hush = (v: HTMLMediaElement) => {
    v.muted = true;
    if (!v.paused) v.pause();
  };
  document.addEventListener("play", (e) => hush(e.target as HTMLMediaElement), true);
  document.addEventListener("playing", (e) => hush(e.target as HTMLMediaElement), true);
  document.querySelectorAll("video, audio").forEach((v) => hush(v as HTMLMediaElement));
  setInterval(() => document.querySelectorAll("video, audio").forEach((v) => hush(v as HTMLMediaElement)), 300);
}
