import { Msg, PlanSummary, Settings } from "./types";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;

function send<T = any>(msg: Msg): Promise<T> {
  return new Promise((resolve, reject) =>
    chrome.runtime.sendMessage(msg, (r) => (r?.ok ? resolve(r.data) : reject(new Error(r?.error || "error")))),
  );
}

function shortTitle(t: string) {
  const s = t.replace(/\s*\([^)]*\bdemo\)\s*$/i, "").replace(/\s*\|.*$/, "").trim() || t;
  return s.replace(/</g, "&lt;");
}

async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function refresh() {
  const health = $("health");
  const sel = $<HTMLSelectElement>("plan");
  try {
    const h = await send<{ mode: string }>({ type: "health" });
    health.textContent = h.mode === "claude" ? "AI on" : "Offline";
    health.className = "ok";
    const plans = await send<PlanSummary[]>({ type: "listPlans" });
    const ready = plans.filter((p) => p.status === "ready");
    sel.innerHTML = ready
      .map((p) => `<option value="${p.id}">${shortTitle(p.title)} · ${p.step_count} steps</option>`)
      .join("") || "<option value=''>No plans yet: add a video in the web app</option>";
    const { lastPlan } = await chrome.storage.local.get("lastPlan");
    if (lastPlan && ready.some((p) => p.id === lastPlan)) sel.value = lastPlan;
  } catch (e: any) {
    health.textContent = "Backend off";
    health.className = "bad";
    sel.innerHTML = "<option value=''>Start the backend first</option>";
  }
}

async function main() {
  const s = await send<Settings>({ type: "getSettings" });
  $<HTMLInputElement>("backend").value = s.backendUrl;
  $<HTMLInputElement>("shot").checked = s.sendScreenshot;
  await refresh();

  $("save").onclick = async () => {
    await send({ type: "setSettings", backendUrl: $<HTMLInputElement>("backend").value.trim(), sendScreenshot: $<HTMLInputElement>("shot").checked });
    await refresh();
  };
  $("start").onclick = async () => {
    const planId = $<HTMLSelectElement>("plan").value;
    const tab = await activeTab();
    if (!planId || !tab?.id) return;
    await chrome.storage.local.set({ lastPlan: planId });
    await send({ type: "startOnTab", planId, tabId: tab.id });
    window.close();
  };
  $("stop").onclick = async () => {
    await send({ type: "stop" });
    const tab = await activeTab();
    if (tab?.id) chrome.tabs.reload(tab.id);
    window.close();
  };
  $("export").onclick = async () => {
    const tab = await activeTab();
    if (tab?.id) chrome.tabs.sendMessage(tab.id, { type: "exportSnapshot" });
  };
}

main();
