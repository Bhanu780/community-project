// Dev harness: runs the BUILT extension (extension/dist/background.js + content.js) inside a normal page,
// with a tiny fake `chrome.*` API, so the overlay can be tested in any browser without installing it.
//
// 1) serve the repo:   python -m http.server 8765        (from the repo root)
// 2) open a page, e.g. http://localhost:8000/demo/ , and run in the console:
//      sakshamHarness = {plan: "demo-itr-2022"}; document.head.append(Object.assign(document.createElement("script"), {src: "http://localhost:8765/tools/ext-harness.js"}))
// Session state lives in localStorage, so the guide continues across page loads (re-run the line on each page).
(function () {
  const base = (document.currentScript && new URL(document.currentScript.src).origin) || "http://localhost:8765";
  const opts = window.sakshamHarness || {};
  const listeners = [];
  const key = (k) => "saksham_harness_" + k;
  window.chrome = {
    runtime: {
      lastError: null,
      onMessage: { addListener: (f) => listeners.push(f) },
      sendMessage(msg, cb) {
        let done = false;
        const respond = (r) => { if (!done) { done = true; cb && cb(r); } };
        for (const f of listeners) f(msg, { tab: { id: 1, windowId: 1 } }, respond);
      },
    },
    storage: {
      local: {
        async get(k) { const v = localStorage.getItem(key(k)); return v ? { [k]: JSON.parse(v) } : {}; },
        async set(o) { for (const k in o) localStorage.setItem(key(k), JSON.stringify(o[k])); },
        async remove(k) { localStorage.removeItem(key(k)); },
      },
    },
    tabs: {
      async captureVisibleTab() { throw new Error("no screenshots in harness"); },
      onRemoved: { addListener() {} },
      async create() { return { id: 1 }; },
      async update(_id, { url }) { setTimeout(() => (location.href = url), 50); return { id: 1 }; },
      async reload() { location.reload(); },
      async query() { return [{ id: 1 }]; },
      sendMessage() {},
    },
  };
  if (opts.plan && !localStorage.getItem(key("session"))) {
    localStorage.setItem(key("session"), JSON.stringify({ active: true, planId: opts.plan, stepIndex: opts.step || 0, tabId: 1 }));
  }
  const load = (src) => new Promise((ok, bad) => document.head.append(Object.assign(document.createElement("script"), { src, onload: ok, onerror: bad })));
  const v = "?v=" + Date.now(); // never use a cached build
  load(base + "/extension/dist/background.js" + v).then(() => load(base + "/extension/dist/content.js" + v));
})();
