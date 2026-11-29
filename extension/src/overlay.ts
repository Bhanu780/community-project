// Shadow-DOM overlay, "ghost cursor" style: a hand-drawn cursor flies to the element and taps it (like the person
// in the video doing it for you), a small glass label says what to do, and a tiny dock at the bottom holds the
// controls. No backdrop, no boxes over the page. Never touches the page's CSS; never blocks clicks on the page.
import { GroundResult, Step } from "./types";

export interface OverlayHandlers {
  back(): void;
  next(): void;
  rescan(): void;
  stop(): void;
  skipTo(i: number): void;
  useAlternative(): void;
}

const CSS = `
:host { all: initial; }
* { box-sizing: border-box; font-family: ui-rounded, "SF Pro Rounded", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
.panel { display: contents; }

/* soft glow outline on the element: no backdrop, the page stays as it is */
.ring { position: fixed; pointer-events: none; z-index: 2147483645; border-radius: 10px;
  outline: 2px solid var(--c); outline-offset: 3px;
  box-shadow: 0 0 18px 2px color-mix(in srgb, var(--c) 55%, transparent);
  animation: breathe 1.8s ease-in-out infinite; }
.ring.alt { outline-style: dashed; animation: none; box-shadow: none; }
@keyframes breathe { 50% { box-shadow: 0 0 28px 6px color-mix(in srgb, var(--c) 35%, transparent); outline-offset: 5px; } }

/* the ghost cursor */
.ghost { position: fixed; left: 0; top: 0; z-index: 2147483646; pointer-events: none; will-change: transform; }
.ghost.fly { transition: transform .75s cubic-bezier(.2,.8,.2,1); }
.ghost .ptr { width: 30px; height: 30px; display: block; transform-origin: 4px 3px; animation: tap 1.8s ease-in-out infinite;
  filter: drop-shadow(0 4px 8px rgba(0,0,0,.35)); }
@keyframes tap { 0%, 55%, 100% { transform: scale(1) translate(0,0); } 65% { transform: scale(.82) translate(1px,1px); } 75% { transform: scale(1); } }
.ghost .ripple { position: absolute; left: -14px; top: -14px; width: 32px; height: 32px; border-radius: 50%;
  border: 2.5px solid var(--c); opacity: 0; animation: ripple 1.8s ease-out infinite; }
@keyframes ripple { 0%, 60% { transform: scale(.2); opacity: 0; } 66% { opacity: .9; } 100% { transform: scale(1.6); opacity: 0; } }

/* glass label next to the cursor */
.label { position: fixed; z-index: 2147483647; pointer-events: none; display: flex; align-items: flex-start; gap: 8px;
  max-width: 290px; padding: 10px 14px 10px 12px; border-radius: 16px; color: #fff;
  /* gradient hairline border (status colour -> white) around dark glass: readable on light AND dark sites */
  border: 1px solid transparent;
  background: linear-gradient(rgba(14, 16, 24, .9), rgba(14, 16, 24, .9)) padding-box,
              linear-gradient(130deg, var(--c), rgba(255,255,255,.35) 60%, rgba(255,255,255,.08)) border-box;
  backdrop-filter: blur(14px) saturate(1.4); -webkit-backdrop-filter: blur(14px) saturate(1.4);
  box-shadow: 0 14px 34px rgba(0,0,0,.4), 0 0 26px -6px var(--c);
  animation: pop .35s cubic-bezier(.2,1.4,.4,1); }
@keyframes pop { from { opacity: 0; transform: scale(.85) translateY(4px); } }
.label { transition: opacity .15s; }
.label.faded { opacity: .12; }
.label.docked { left: 50% !important; top: auto !important; bottom: 64px; transform: translateX(-50%); max-width: 360px; animation: none; }
.dot { width: 9px; height: 9px; border-radius: 50%; background: var(--c); margin-top: 6px; flex: none;
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--c) 35%, transparent); }
.instr { font-size: 14.5px; font-weight: 700; line-height: 1.3; letter-spacing: .1px; }
.drift { font-size: 12px; line-height: 1.35; color: rgba(255,255,255,.78); margin-top: 2px; }
.drift b { color: #fff; }
.chip { font-size: 9.5px; font-weight: 800; text-transform: uppercase; letter-spacing: .6px; color: var(--c);
  background: rgba(255,255,255,.95); border-radius: 99px; padding: 2px 7px; margin-top: 3px; flex: none; white-space: nowrap; }
.chip:empty { display: none; }
.spin { display: inline-block; width: 11px; height: 11px; border: 2px solid rgba(255,255,255,.35); border-top-color: #fff;
  border-radius: 50%; animation: r .8s linear infinite; vertical-align: -1px; margin-right: 6px; }
@keyframes r { to { transform: rotate(360deg); } }

/* tiny control dock */
.dock { position: fixed; left: 50%; bottom: 16px; transform: translateX(-50%); z-index: 2147483647; display: flex; align-items: center;
  gap: 2px; padding: 4px; border-radius: 99px; border: 1px solid transparent;
  background: linear-gradient(rgba(14, 16, 24, .88), rgba(14, 16, 24, .88)) padding-box,
              linear-gradient(100deg, rgba(139,123,255,.7), rgba(58,214,240,.5)) border-box;
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); box-shadow: 0 10px 28px rgba(0,0,0,.35);
  opacity: .7; transition: opacity .2s; }
.dock:hover { opacity: 1; }
.dock button { all: unset; cursor: pointer; color: #fff; font-size: 13px; font-weight: 600; height: 26px; min-width: 26px; padding: 0 8px;
  border-radius: 99px; display: inline-flex; align-items: center; justify-content: center; }
.dock button:hover { background: rgba(255,255,255,.15); }
.dock .primary { background: var(--c); }
.dock .primary:hover { background: var(--c); filter: brightness(1.1); }
.count { color: #fff; font-size: 12px; font-weight: 700; padding: 0 6px; min-width: 44px; text-align: center; font-variant-numeric: tabular-nums; }
.brand { font-size: 11px; font-weight: 800; padding: 0 4px 0 10px; letter-spacing: .8px;
  background: linear-gradient(100deg, #b7acff, #8be9f8); -webkit-background-clip: text; background-clip: text; color: transparent; }
.frame { position: fixed; left: 50%; bottom: 60px; transform: translateX(-50%); width: 320px; border-radius: 12px; z-index: 2147483647;
  border: 2px solid rgba(255,255,255,.8); box-shadow: 0 10px 30px rgba(0,0,0,.35); display: none; }
.frame.open { display: block; }
`;

// a hand-drawn arrow cursor, filled with the status colour
const CURSOR_SVG = `<svg class="ptr" viewBox="0 0 30 30"><path d="M4 3 L4 24 L9.5 18.6 L13.4 27 L17.4 25.2 L13.6 17 L21.5 17 Z"
  fill="var(--c)" stroke="#fff" stroke-width="2.2" stroke-linejoin="round"/></svg>`;

const COLORS: Record<string, string> = { match: "#18a058", moved: "#f0a020", removed: "#e5484d", unsure: "#8b93a7", loading: "#3b82f6" };
const LABEL: Record<string, string> = { match: "", moved: "Changed", removed: "Removed", unsure: "Not sure" };

function esc(s: string) {
  return s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]!));
}

const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

export class Overlay {
  private host: HTMLDivElement;
  private root: ShadowRoot;
  private panel: HTMLDivElement; // display:contents wrapper (keeps one root for tests)
  private ring: HTMLDivElement;
  private altRing: HTMLDivElement;
  private ghost: HTMLDivElement;
  private label: HTMLDivElement;
  private dock: HTMLDivElement;
  private frameImg: HTMLImageElement;
  private target: HTMLElement | null = null; // where the ghost cursor goes
  private altTarget: HTMLElement | null = null; // dashed ring: the "do this instead" element
  private lastTarget: HTMLElement | null = null;
  private raf = 0;

  constructor(private h: OverlayHandlers) {
    this.host = document.createElement("div");
    this.host.id = "saksham-overlay-host";
    this.root = this.host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CSS;
    this.panel = this.div("panel");
    this.ring = this.div("ring");
    this.altRing = this.div("ring alt");
    this.ghost = this.div("ghost");
    this.ghost.innerHTML = `<div class="ripple"></div>${CURSOR_SVG}`;
    this.label = this.div("label docked");
    this.dock = this.div("dock");
    this.frameImg = document.createElement("img");
    this.frameImg.className = "frame";
    this.frameImg.alt = "Frame from the video";
    this.panel.append(this.ring, this.altRing, this.ghost, this.label, this.frameImg, this.dock);
    this.root.append(style, this.panel);
    document.documentElement.appendChild(this.host);
    // start the cursor in the bottom middle, near the dock, so its first flight is visible
    this.ghost.style.transform = `translate(${innerWidth / 2}px, ${innerHeight - 80}px)`;
    this.setColor(COLORS.loading);
    // the label never blocks clicks (pointer-events: none), and it fades away when your mouse goes near it,
    // so you can always see what's underneath
    addEventListener("mousemove", this.onMouse, { passive: true });
    this.loop();
  }

  private onMouse = (e: MouseEvent) => {
    const r = this.label.getBoundingClientRect();
    const pad = 14;
    const near = e.clientX > r.left - pad && e.clientX < r.right + pad && e.clientY > r.top - pad && e.clientY < r.bottom + pad;
    this.label.classList.toggle("faded", near && !this.label.classList.contains("docked"));
  };

  private div(cls: string) {
    const d = document.createElement("div");
    d.className = cls;
    return d;
  }

  private setColor(c: string) {
    this.panel.style.setProperty("--c", c);
  }

  setVisible(v: boolean) {
    this.host.style.display = v ? "" : "none";
  }

  destroy() {
    cancelAnimationFrame(this.raf);
    removeEventListener("mousemove", this.onMouse);
    this.host.remove();
  }

  private setLabel(status: string, instr: string, drift = "", spin = false) {
    this.label.innerHTML = `<span class="dot"></span><div><div class="instr">${spin ? '<span class="spin"></span>' : ""}${esc(instr)}</div>
      ${drift ? `<div class="drift">${drift}</div>` : ""}</div><span class="chip">${esc(LABEL[status] || "")}</span>`;
    // restart the pop-in animation for each new step
    this.label.style.animation = "none";
    void this.label.offsetWidth;
    this.label.style.animation = "";
  }

  private setDock(step: Step | null, total: number, extra = "") {
    const n = step ? `${step.index + 1} / ${total}` : `${total} / ${total}`;
    this.dock.innerHTML = `<span class="brand">SAKSHAM</span>
      <button data-a="back" title="Previous step">‹</button><span class="count">${n}</span>
      <button data-a="next" class="primary" title="Next step">›</button>${extra}
      <button data-a="rescan" title="Look again">↻</button>
      <button data-a="stop" title="Stop the guide">✕</button>`;
    this.dock.querySelectorAll<HTMLButtonElement>("[data-a]").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        const a = b.dataset.a!;
        if (a === "skip") this.h.skipTo(Number(b.dataset.i));
        else if (a === "frame") this.frameImg.classList.toggle("open");
        else (this.h as any)[a]?.();
      };
    });
  }

  private reset() {
    this.target = this.altTarget = null;
    this.frameImg.classList.remove("open");
    this.frameImg.removeAttribute("src");
  }

  loading(step: Step, total: number) {
    this.reset();
    this.setColor(COLORS.loading);
    this.setLabel("loading", stepText(step), "Finding it on this page…", true);
    this.setDock(step, total);
  }

  error(step: Step | null, total: number, message: string) {
    this.reset();
    this.setColor(COLORS.removed);
    this.setLabel("unsure", "Saksham can't reach its backend", `${esc(message)}<br>Is the backend running? (extension popup → backend URL)`);
    this.setDock(step, total);
  }

  finished(total: number) {
    this.reset();
    this.setColor(COLORS.match);
    this.setLabel("match", `All ${total} steps done 🎉`, "You followed the whole tutorial on the live site.");
    this.setDock(null, total);
  }

  show(step: Step, total: number, res: GroundResult, videoDate: string | null, frame: string | null,
       target: HTMLElement | null, altTarget: HTMLElement | null) {
    const st = res.status;
    const year = videoDate ? videoDate.slice(0, 4) : "";
    const inVideo = year ? `in the ${year} video` : "in the video";
    const alt = res.alternative;
    // removed step: the cursor goes straight to the replacement
    this.target = target || (st === "removed" ? altTarget : null);
    this.altTarget = target && altTarget !== target ? altTarget : null;
    const pointingAtAlt = !target && !!altTarget && st === "removed";
    this.setColor(pointingAtAlt ? COLORS.match : COLORS[st]);

    // say what's on the page today ("Click 'Login'"), not the old label from the video
    const live = st === "moved" && target ? liveLabel(target) : "";
    let instr = stepText(live ? { ...step, target_text: live } : step);
    let drift = "";
    if (st === "moved") {
      drift = live && live.toLowerCase() !== step.target_text.toLowerCase()
        ? `was <b>"${esc(step.target_text)}"</b> ${inVideo}`
        : esc(res.message.replace(/^Changed since the \d{4} video\.\s*/i, ""));
    } else if (st === "removed") {
      const instead = alt?.message ? alt.message.replace(/^.*do this instead:\s*/i, "") : "";
      if (pointingAtAlt && instead) instr = instead;
      drift = pointingAtAlt
        ? `<b>"${esc(step.target_text)}"</b> isn't on the site any more. Do this instead`
        : `<b>"${esc(step.target_text)}"</b> isn't on the site any more. Skip it`;
    } else if (st === "unsure") {
      drift = "Not sure this is it: best guess";
    } else if (!this.target) {
      drift = esc(res.message);
    }
    if (step.sensitive) drift += `${drift ? "<br>" : ""}🔒 Saksham never reads what you type here`;
    if (step.notes) drift += `${drift ? "<br>" : ""}💡 ${esc(step.notes)}`;
    this.setLabel(st, instr, drift);

    const skip = st === "removed" && alt?.skip_to != null && alt.skip_to !== step.index + 1
      ? `<button data-a="skip" data-i="${alt.skip_to}" title="Skip the steps that no longer exist">Skip to ${alt.skip_to + 1}</button>` : "";
    const cam = frame ? `<button data-a="frame" title="What it looked like in the video">📷</button>` : "";
    this.setDock(step, total, skip + cam);
    if (frame) this.frameImg.src = frame;
    this.target?.scrollIntoView({ block: "center", behavior: "smooth" });
  }

  focusAlternative() {
    if (this.altTarget) {
      this.target = this.altTarget;
      this.altTarget = null;
      this.setColor(COLORS.match);
      this.target.scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  private placeRing(ring: HTMLDivElement, el: HTMLElement | null): DOMRect | null {
    const t = el && el.isConnected ? visibleBox(el) : null;
    if (!t) {
      ring.style.display = "none";
      return null;
    }
    const r = t.getBoundingClientRect();
    ring.style.display = "block";
    ring.style.left = `${r.left - 2}px`;
    ring.style.top = `${r.top - 2}px`;
    ring.style.width = `${r.width + 4}px`;
    ring.style.height = `${r.height + 4}px`;
    return r;
  }

  private loop = () => {
    const r = this.placeRing(this.ring, this.target);
    this.placeRing(this.altRing, this.altTarget);
    const onScreen = r && r.bottom > 0 && r.top < innerHeight && r.right > 0 && r.left < innerWidth;
    if (!r || !onScreen) {
      // nothing to point at (still looking, hidden in a closed menu, scrolled away): label sits above the dock
      this.ghost.style.display = "none";
      this.label.classList.add("docked");
      if (this.target && !r && !this.label.querySelector(".hidden-hint")) {
        this.label.querySelector(".instr")?.insertAdjacentHTML(
          "afterend",
          `<div class="drift hidden-hint">👀 It's tucked inside a menu or a closed section. Open it and the cursor will fly there.</div>`,
        );
      }
    } else {
      this.label.querySelector(".hidden-hint")?.remove();
      // cursor tip lands inside the element, a bit right of centre (like a real click)
      const x = clamp(r.left + Math.min(r.width * 0.6, r.width - 6), 4, innerWidth - 30);
      const y = clamp(r.top + r.height * 0.62, 4, innerHeight - 30);
      if (this.target !== this.lastTarget) {
        // new element: fly there smoothly, then track it exactly (scrolling, menus moving)
        this.ghost.style.display = "block";
        this.ghost.classList.add("fly");
        setTimeout(() => this.ghost.classList.remove("fly"), 800);
        this.lastTarget = this.target;
      }
      this.ghost.style.transform = `translate(${x - 4}px, ${y - 3}px)`;
      this.label.classList.remove("docked");
      const lw = this.label.offsetWidth, lh = this.label.offsetHeight;
      // label hangs just under the element, starting at the cursor; flip left near the edge; keep on screen
      let lx = x + 22;
      if (lx + lw > innerWidth - 8) lx = x - lw - 10;
      let ly = r.bottom + 10;
      if (ly + lh > innerHeight - 60) ly = r.top - lh - 10; // no room below: go above the element
      ly = clamp(ly, 8, innerHeight - lh - 60);
      this.label.style.left = `${clamp(lx, 8, innerWidth - lw - 8)}px`;
      this.label.style.top = `${ly}px`;
    }
    this.raf = requestAnimationFrame(this.loop);
  };
}

/** Radios/checkboxes are tiny dots: ring the whole option ("○ Individual") when it has a label. */
function visibleBox(el: HTMLElement): HTMLElement | null {
  const lab = ((el as HTMLInputElement).labels?.[0] || el.closest("label")) as HTMLElement | null;
  const tiny = el.matches("input[type=radio],input[type=checkbox]");
  if (tiny && lab && lab.getBoundingClientRect().width > 0) return lab;
  const r = el.getBoundingClientRect();
  if (r.width >= 4 && r.height >= 4) return el;
  return lab || null;
}

function liveLabel(el: HTMLElement): string {
  const inp = el as HTMLInputElement;
  const text =
    (el.matches("input,select,textarea") ? inp.labels?.[0]?.innerText : el.innerText) ||
    el.getAttribute("aria-label") || inp.placeholder || "";
  const t = text.replace(/\s+/g, " ").trim();
  return t.length > 0 && t.length <= 50 ? t : "";
}

export function stepText(step: Step): string {
  const t = step.target_text || step.target_description || "the highlighted element";
  switch (step.action) {
    case "type":
      if (step.sensitive) return `Type your ${t} here`;
      if (step.input_value && /^<.+>$/.test(step.input_value.trim())) return `Type ${step.input_value.trim().slice(1, -1)} here`;
      return step.input_value ? `Type "${step.input_value}" here` : `Fill in "${t}"`;
    case "select":
      return step.input_value && step.input_value !== t ? `Choose "${step.input_value}"` : `Select "${t}"`;
    case "check":
      return `Tick this box`;
    case "navigate":
      return `Go to ${t}`;
    case "verify":
      return `Check that you see "${t}"`;
    default:
      return `Click "${t}"`;
  }
}
