// Service worker: talks to the Saksham backend, keeps the guide session, captures screenshots.
import { DEFAULT_SETTINGS, Msg, Plan, Session, Settings } from "./types";

const planCache = new Map<string, Plan>();

async function settings(): Promise<Settings> {
  const { settings } = await chrome.storage.local.get("settings");
  return { ...DEFAULT_SETTINGS, ...(settings || {}) };
}

async function session(): Promise<Session | null> {
  const { session } = await chrome.storage.local.get("session");
  return session || null;
}

async function saveSession(s: Session | null) {
  if (s) await chrome.storage.local.set({ session: s });
  else await chrome.storage.local.remove("session");
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const { backendUrl } = await settings();
  const res = await fetch(backendUrl + path, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (!res.ok) {
    let detail = `${res.status}`;
    try {
      detail = (await res.json()).detail || detail;
    } catch {}
    throw new Error(`Backend error: ${detail}`);
  }
  return res.json();
}

async function getPlan(id: string, fresh = false): Promise<Plan> {
  if (!fresh && planCache.has(id)) return planCache.get(id)!;
  const p = await api<Plan>(`/api/plans/${encodeURIComponent(id)}`);
  planCache.set(id, p);
  return p;
}

function isWebUrl(u: string) {
  try {
    const p = new URL(u).protocol;
    return p === "http:" || p === "https:";
  } catch {
    return false;
  }
}

async function startGuide(planId: string, tabId: number) {
  const plan = await getPlan(planId, true);
  await saveSession({ active: true, planId: plan.id, stepIndex: 0, tabId });
  return plan;
}

async function handle(msg: Msg, sender: chrome.runtime.MessageSender): Promise<unknown> {
  switch (msg.type) {
    case "getState": {
      const s = await session();
      const tabId = sender.tab?.id;
      if (!s || !s.active || tabId !== s.tabId) return { active: false, settings: await settings() };
      const plan = await getPlan(s.planId);
      return { active: true, plan, stepIndex: s.stepIndex, settings: await settings() };
    }
    case "setStep": {
      const s = await session();
      if (s) await saveSession({ ...s, stepIndex: msg.index });
      return { ok: true };
    }
    case "stop":
      await saveSession(null);
      return { ok: true };
    case "ground": {
      const s = await session();
      if (!s) throw new Error("No active guide");
      const snap = { ...msg.snapshot };
      const cfg = await settings();
      if (msg.withScreenshot && cfg.sendScreenshot && sender.tab?.windowId !== undefined) {
        try {
          snap.screenshot = await chrome.tabs.captureVisibleTab(sender.tab.windowId, { format: "jpeg", quality: 60 });
        } catch {
          snap.screenshot = null; // e.g. chrome:// pages or permission issues: grounding still works without it
        }
      }
      return api("/api/ground", {
        method: "POST",
        body: JSON.stringify({ plan_id: s.planId, step_index: s.stepIndex, page: snap, use_llm: true }),
      });
    }
    case "launch": {
      // from the Saksham web app: open the target site in a new tab and guide it
      if (!isWebUrl(msg.url)) throw new Error("Target site must be an http(s) URL");
      if (msg.backendUrl && isWebUrl(msg.backendUrl)) {
        // follow the web app the user launched from (local or deployed), so its tutorials load
        const cur = await settings();
        const backendUrl = msg.backendUrl.replace(/\/+$/, "");
        if (cur.backendUrl !== backendUrl) {
          await chrome.storage.local.set({ settings: { ...cur, backendUrl } });
          planCache.clear();
        }
      }
      // open blank first and save the session, THEN load the site: otherwise a fast page can ask
      // "am I being guided?" before the session exists
      const tab = await chrome.tabs.create({ url: "about:blank", active: true });
      await startGuide(msg.planId, tab.id!);
      await chrome.tabs.update(tab.id!, { url: msg.url });
      return { ok: true, tabId: tab.id };
    }
    case "startOnTab": {
      await startGuide(msg.planId, msg.tabId);
      await chrome.tabs.reload(msg.tabId);
      return { ok: true };
    }
    case "listPlans":
      return api("/api/plans");
    case "health":
      return api("/api/health");
    case "fetchImage": {
      // pages on https can't load http://localhost images, so we hand the content script a data URL
      const { backendUrl } = await settings();
      const res = await fetch(backendUrl + msg.path);
      if (!res.ok) return null;
      const blob = await res.blob();
      const buf = new Uint8Array(await blob.arrayBuffer());
      let bin = "";
      for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      return `data:${blob.type || "image/jpeg"};base64,${btoa(bin)}`;
    }
    case "transcript": {
      // YouTube blocks cloud servers, but not the user's own browser: open the video in a background
      // tab, let the content script there open "Show transcript" and read it, then close the tab
      if (!/^[\w-]{11}$/.test(msg.videoId)) throw new Error("Bad YouTube video id");
      return grabTranscript(msg.videoId, sender.tab?.id);
    }
    case "amTranscriptTab":
      return sender.tab?.id != null && (await transcriptTabs()).includes(sender.tab.id);
    case "closeMe":
      // safety net from a transcript tab (e.g. the worker was asleep and missed the cleanup)
      if (sender.tab?.id != null && (await transcriptTabs()).includes(sender.tab.id)) await closeTranscriptTab(sender.tab.id);
      return { ok: true };
    case "getSettings":
      return settings();
    case "setSettings":
      await chrome.storage.local.set({
        settings: { backendUrl: msg.backendUrl.replace(/\/+$/, ""), sendScreenshot: msg.sendScreenshot },
      });
      planCache.clear();
      return { ok: true };
  }
}

chrome.runtime.onMessage.addListener((msg: Msg, sender, sendResponse) => {
  handle(msg, sender)
    .then((data) => sendResponse({ ok: true, data }))
    .catch((e) => sendResponse({ ok: false, error: String(e?.message || e) }));
  return true; // async response
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  const s = await session();
  if (s && s.tabId === tabId) await saveSession(null);
});

// YouTube tabs we opened only to read a transcript (kept in session storage so a restarted worker can close them)
async function transcriptTabs(): Promise<number[]> {
  const { trTabs } = await chrome.storage.session.get("trTabs");
  return trTabs || [];
}
async function closeTranscriptTab(tabId: number) {
  await chrome.storage.session.set({ trTabs: (await transcriptTabs()).filter((t) => t !== tabId) });
  await chrome.tabs.remove(tabId).catch(() => {});
}
// worker (re)started: close any transcript tab left behind
transcriptTabs().then((tabs) => tabs.forEach((t) => closeTranscriptTab(t)));

async function grabTranscript(videoId: string, returnTabId?: number): Promise<{ text: string; title: string }> {
  // the tab must be in front: Chrome throttles hidden tabs and YouTube doesn't render the transcript there.
  // It's muted, its video is kept paused, and it closes as soon as the text is read.
  const tab = await chrome.tabs.create({ url: `https://www.youtube.com/watch?v=${videoId}`, active: true });
  const tabId = tab.id!;
  await chrome.storage.session.set({ trTabs: [...(await transcriptTabs()), tabId] });
  chrome.tabs.update(tabId, { muted: true }).catch(() => {});
  const deadline = Date.now() + 50_000;
  try {
    // poll once a second: the content script answers at once ("still working" or the result),
    // and the steady API calls keep this worker awake
    while (Date.now() < deadline) {
      await new Promise((r) => setTimeout(r, 1000));
      try {
        const res = await chrome.tabs.sendMessage(tabId, { type: "grabTranscript" });
        if (res?.ok) return { text: res.text, title: res.title || "" };
        if (res?.final) throw new Error(res.error || "This video has no transcript");
      } catch (e: any) {
        if (!/Receiving end does not exist|Could not establish connection|message port closed/i.test(String(e?.message))) throw e;
        // content script not loaded yet: keep waiting
      }
    }
    throw new Error("YouTube didn't show the transcript in time");
  } finally {
    await closeTranscriptTab(tabId);
    if (returnTabId != null) chrome.tabs.update(returnTabId, { active: true }).catch(() => {});
  }
}
