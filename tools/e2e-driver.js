// Dev-only end-to-end driver for the demo portal: loads ext-harness.js, then on this page repeatedly reads the
// overlay, performs the highlighted action (or presses Skip on removed steps) and logs each step to
// localStorage "drvlog". Re-run it on every page the flow navigates to. Uses fake test values only.
(async function () {
  const base = new URL(document.currentScript.src).origin;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const push = (s) => localStorage.setItem("drvlog", (localStorage.getItem("drvlog") || "") + s + "\n");
  document.head.append(Object.assign(document.createElement("script"), { src: base + "/tools/ext-harness.js" }));
  const start = location.pathname;
  for (let k = 0; k < 8 && location.pathname === start; k++) {
    await sleep(1500);
    const root = document.getElementById("saksham-overlay-host")?.shadowRoot;
    if (!root) continue;
    const panel = root.querySelector(".panel");
    if (panel.querySelector(".spin")) continue; // still grounding
    const chip = panel.querySelector(".chip")?.innerText || "";
    const count = panel.querySelector(".count")?.innerText || "";
    const instr = panel.querySelector(".instr")?.innerText || "";
    const drift = (panel.querySelector(".drift")?.innerText || "").replace(/\s+/g, " ");
    const el = document.querySelector('[data-saksham-current="target"]');
    const alt = document.querySelector('[data-saksham-current="alternative"]');
    const name = (e) => (e ? (e.innerText || e.labels?.[0]?.innerText || e.getAttribute("name") || e.tagName).trim().slice(0, 40) : "none");
    push(`${start.split("/").pop()} | ${count} | ${chip} | ${instr} -> ${name(el)}${alt ? " | alt: " + name(alt) : ""}${drift ? " | " + drift.slice(0, 150) : ""}`);
    if (/All \d+ steps/.test(panel.innerText)) { push("FINISHED"); break; }
    const act = el || (chip.toLowerCase().includes("removed") ? alt : null);
    if (!act) {
      (panel.querySelector("[data-a=skip]") || panel.querySelector("[data-a=next]")).click();
      continue;
    }
    if (act.tagName === "SELECT") {
      act.selectedIndex = 1;
      act.dispatchEvent(new Event("change", { bubbles: true }));
    } else if (act.tagName === "INPUT" && ["text", "password"].includes(act.type)) {
      act.value = act.type === "password" ? "demo-pass" : "ABCDE1234F";
      act.dispatchEvent(new Event("change", { bubbles: true }));
    } else act.click();
  }
  window.__drvDone = true;
})();
