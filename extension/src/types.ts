// Shapes shared with the backend (see backend/app/models.py).

export type Action = "click" | "type" | "select" | "check" | "navigate" | "scroll" | "wait" | "verify" | "other";
export type GroundStatus = "match" | "moved" | "removed" | "unsure";

export interface Step {
  index: number;
  action: Action;
  target_text: string;
  target_description: string;
  input_value: string | null;
  page_hint: string;
  timestamp: number | null;
  screenshot: string | null;
  sensitive: boolean;
  notes: string;
}

export interface Plan {
  id: string;
  title: string;
  video_date: string | null;
  target_site: string;
  status: string;
  steps: Step[];
}

export interface PlanSummary {
  id: string;
  title: string;
  video_date: string | null;
  target_site: string;
  status: string;
  step_count: number;
}

export interface DomElement {
  id: string;
  tag: string;
  role: string;
  text: string;
  label: string;
  placeholder: string;
  name: string;
  type: string;
  href: string;
  section: string;
  nearby: string;
  visible: boolean;
  disabled: boolean;
  rect: { x: number; y: number; w: number; h: number } | null;
}

export interface PageSnapshot {
  url: string;
  title: string;
  headings: string[];
  elements: DomElement[];
  screenshot?: string | null;
}

export interface GroundResult {
  step_index: number;
  status: GroundStatus;
  element_id: string | null;
  confidence: number;
  message: string;
  instruction: string;
  alternative: { element_id: string | null; message: string; skip_to: number | null } | null;
  candidates: { element_id: string; score: number; text: string }[];
  method: string;
}

export interface Session {
  active: boolean;
  planId: string;
  stepIndex: number;
  tabId: number;
}

// messages from content/popup to the background service worker
export type Msg =
  | { type: "getState" }
  | { type: "ground"; snapshot: PageSnapshot; withScreenshot: boolean }
  | { type: "setStep"; index: number }
  | { type: "stop" }
  | { type: "launch"; planId: string; url: string; backendUrl?: string }
  | { type: "startOnTab"; planId: string; tabId: number }
  | { type: "listPlans" }
  | { type: "health" }
  | { type: "fetchImage"; path: string }
  | { type: "getSettings" }
  | { type: "transcript"; videoId: string }
  | { type: "amTranscriptTab" }
  | { type: "closeMe" }
  | { type: "setSettings"; backendUrl: string; sendScreenshot: boolean };

export interface Settings {
  backendUrl: string;
  sendScreenshot: boolean;
}

// Saksham web apps the extension talks to (besides localhost and the backend URL in Settings)
export const KNOWN_WEB_APPS = ["https://saksham-dfvx.onrender.com"];

export const DEFAULT_SETTINGS: Settings = { backendUrl: "http://localhost:8000", sendScreenshot: true };
