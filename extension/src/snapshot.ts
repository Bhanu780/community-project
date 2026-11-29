// Compact DOM snapshot of the live page: interactive elements with text, labels, section and position.
// Never includes what the user typed (no input values), so passwords/OTPs never leave the page.
import { DomElement, PageSnapshot } from "./types";

export const ID_ATTR = "data-saksham-id";
const HOST_ID = "saksham-overlay-host";
const MAX_ELEMENTS = 700;

const INTERACTIVE =
  "a[href],button,input:not([type=hidden]),select,textarea,summary," +
  "[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],[role=option]," +
  "[role=combobox],[role=textbox],[role=switch],[role=searchbox],[onclick],[contenteditable=true]";
const HEADING = "h1,h2,h3,legend,[role=heading]";

let counter = 0;

function clean(s: string | null | undefined, max = 200): string {
  return (s || "").replace(/\s+/g, " ").trim().slice(0, max);
}

function isVisible(el: Element): boolean {
  const r = el.getBoundingClientRect();
  if (r.width < 2 || r.height < 2) {
    // radios/checkboxes are often visually hidden behind a styled label
    const lab = (el as HTMLInputElement).labels?.[0];
    if (lab) return isVisible(lab);
    return false;
  }
  const anyEl = el as any;
  if (typeof anyEl.checkVisibility === "function") {
    return anyEl.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
  }
  const cs = getComputedStyle(el);
  return cs.visibility !== "hidden" && cs.display !== "none" && cs.opacity !== "0";
}

function labelFor(el: Element): string {
  const aria = el.getAttribute("aria-label");
  if (aria) return aria;
  const by = el.getAttribute("aria-labelledby");
  if (by) {
    const t = by.split(/\s+/).map((id) => document.getElementById(id)?.textContent || "").join(" ");
    if (t.trim()) return t;
  }
  const labels = (el as HTMLInputElement).labels;
  if (labels && labels.length) return Array.from(labels).map((l) => l.textContent || "").join(" ");
  const wrap = el.closest("label");
  if (wrap) return wrap.textContent || "";
  return el.getAttribute("title") || "";
}

function ownText(el: Element): string {
  if (el instanceof HTMLInputElement && ["submit", "button", "reset"].includes(el.type)) return el.value;
  if (el instanceof HTMLSelectElement || el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) return "";
  return (el as HTMLElement).innerText || el.textContent || "";
}

export function snapshot(): PageSnapshot {
  const body = document.body;
  const elements: DomElement[] = [];
  const headings: string[] = [];
  let section = "";
  let lastText = "";
  const walker = document.createTreeWalker(body, NodeFilter.SHOW_ELEMENT, {
    acceptNode(n) {
      const e = n as Element;
      if (e.id === HOST_ID) return NodeFilter.FILTER_REJECT;
      if (["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "SVG"].includes(e.tagName)) return NodeFilter.FILTER_REJECT;
      return NodeFilter.FILTER_ACCEPT;
    },
  });
  const visibleFirst: DomElement[] = [];
  const hidden: DomElement[] = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n as Element;
    if (el.matches(HEADING)) {
      section = clean(el.textContent, 100);
      if (section) headings.push(section);
    } else if (!el.firstElementChild && /^(P|SPAN|DIV|STRONG|SMALL|H4|H5|LI|TD)$/.test(el.tagName)) {
      const t = clean(el.textContent, 120);
      if (t) lastText = t;
    }
    if (!el.matches(INTERACTIVE)) continue;
    // skip a link/button nested inside another interactive element we already took
    const parentInteractive = el.parentElement?.closest(INTERACTIVE);
    if (parentInteractive && parentInteractive !== el && !(el instanceof HTMLInputElement)) continue;

    let id = el.getAttribute(ID_ATTR);
    if (!id) {
      id = `s${++counter}`;
      el.setAttribute(ID_ATTR, id);
    }
    const r = el.getBoundingClientRect();
    const tag = el.tagName.toLowerCase();
    let nearby = lastText;
    if (el instanceof HTMLSelectElement) {
      nearby = "options: " + Array.from(el.options).map((o) => clean(o.text, 40)).filter(Boolean).join(", ").slice(0, 200);
    }
    const item: DomElement = {
      id,
      tag,
      role: (el.getAttribute("role") || "").toLowerCase(),
      text: clean(ownText(el)),
      label: clean(labelFor(el), 120),
      placeholder: clean(el.getAttribute("placeholder"), 80),
      name: clean(el.getAttribute("name") || el.id, 60),
      type: (el.getAttribute("type") || "").toLowerCase(),
      href: tag === "a" ? clean(el.getAttribute("href"), 200) : "",
      section,
      nearby,
      visible: isVisible(el),
      disabled: (el as HTMLButtonElement).disabled === true || el.getAttribute("aria-disabled") === "true",
      rect: { x: Math.round(r.x), y: Math.round(r.y + scrollY), w: Math.round(r.width), h: Math.round(r.height) },
    };
    (item.visible ? visibleFirst : hidden).push(item);
  }
  elements.push(...visibleFirst.slice(0, MAX_ELEMENTS), ...hidden.slice(0, Math.max(0, MAX_ELEMENTS - visibleFirst.length)));
  return { url: location.href, title: document.title, headings: headings.slice(0, 30), elements };
}

export function findById(id: string | null | undefined): HTMLElement | null {
  if (!id) return null;
  return document.querySelector(`[${ID_ATTR}="${CSS.escape(id)}"]`);
}
