// Thin client for the Saksham backend. In dev, Vite proxies /api to http://localhost:8000.
export type Action = "click" | "type" | "select" | "check" | "navigate" | "scroll" | "wait" | "verify" | "other";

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
  source_url: string;
  source_type: "youtube" | "upload" | "demo";
  video_date: string | null;
  target_site: string;
  status: "processing" | "ready" | "error";
  progress: string;
  error: string | null;
  extractor: string;
  warnings: string[];
  steps: Step[];
}

export interface PlanSummary {
  id: string;
  title: string;
  source_type: string;
  video_date: string | null;
  target_site: string;
  status: string;
  step_count: number;
  extractor: string;
}

export interface Health {
  ok: boolean;
  llm: boolean;
  model: string | null;
  ffmpeg: boolean;
  whisper: boolean;
  mode: string;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}

const json = (body: unknown) => ({ headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  health: () => req<Health>("/api/health"),
  plans: () => req<PlanSummary[]>("/api/plans"),
  plan: (id: string) => req<Plan>(`/api/plans/${id}`),
  fromYoutube: (video_url: string, target_site: string, force = false, transcript = "") =>
    req<Plan>("/api/plans", { method: "POST", ...json({ video_url, target_site, force, transcript }) }),
  upload: (form: FormData) => req<Plan>("/api/plans/upload", { method: "POST", body: form }),
  update: (id: string, patch: Partial<Pick<Plan, "title" | "target_site" | "steps">>) =>
    req<Plan>(`/api/plans/${id}`, { method: "PUT", ...json(patch) }),
  remove: (id: string) => req<{ deleted: string }>(`/api/plans/${id}`, { method: "DELETE" }),
};

