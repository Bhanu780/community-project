import { useCallback, useEffect, useRef, useState } from "react";
import { api, Health, Plan, PlanSummary, Step } from "./api";
import { launchGuide, requestTranscript, useExtension } from "./useExtension";

// in dev the web app runs on Vite (:5173) and the demo portal on the backend (:8000); deployed, they share one origin
const DEMO_SITE = location.port === "5173" ? `${location.protocol}//${location.hostname}:8000/demo/` : `${location.origin}/demo/`;

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [plans, setPlans] = useState<PlanSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const extension = useExtension();

  const loadPlans = useCallback(async () => {
    try {
      const ps = await api.plans();
      setPlans(ps);
      setSelected((cur) => (cur && ps.some((p) => p.id === cur) ? cur : ps.find((p) => p.id === "demo-itr-2022")?.id ?? ps[0]?.id ?? null));
    } catch {}
  }, []);

  useEffect(() => {
    api.health().then(setHealth).catch(() => setOffline(true));
    loadPlans();
  }, [loadPlans]);

  const status = offline
    ? { cls: "bad", text: "Backend offline", tip: "Start the backend on port 8000" }
    : !extension
      ? { cls: "warn", text: "Extension off", tip: "Load the Saksham extension in Chrome, then reload this page" }
      : { cls: "good", text: "Ready", tip: health?.llm ? `AI: ${health.model}` : "Offline mode" };

  return (
    <div className="app">
      <div className="glow" aria-hidden />
      <header className="nav">
        <div className="wordmark">
          <span className="mark" aria-hidden>
            <svg viewBox="0 0 24 24"><path d="M5 3 L5 19 L9.5 14.6 L12.6 21 L15.6 19.6 L12.6 13.4 L19 13.4 Z" /></svg>
          </span>
          saksham
        </div>
        <span className={`status ${status.cls}`} title={status.tip}><i />{status.text}</span>
      </header>

      <Hero onCreated={(p) => { setSelected(p.id); loadPlans(); }} />

      <div className="workspace">
        <aside className="library">
          <div className="eyebrow">Your tutorials</div>
          {plans.length === 0 && <p className="faint">Nothing here yet.</p>}
          {plans.map((p) => (
            <button key={p.id} className={`lib-item ${p.id === selected ? "on" : ""}`} onClick={() => setSelected(p.id)}>
              <span className={`lib-dot ${p.status}`} />
              <span className="lib-text">
                <span className="lib-title">{cleanTitle(p.title)}</span>
                <span className="lib-meta">
                  {p.status === "ready" ? `${p.step_count} steps` : p.status === "processing" ? "Processing…" : "Failed"}
                  {p.video_date && ` · ${p.video_date.slice(0, 4)}`}
                </span>
              </span>
            </button>
          ))}
        </aside>
        <main>
          {selected ? (
            <PlanView key={selected} id={selected} extension={extension} onChanged={loadPlans}
              onDeleted={() => { setSelected(null); loadPlans(); }} />
          ) : (
            <div className="empty">Paste a tutorial link above to get started.</div>
          )}
        </main>
      </div>
    </div>
  );
}

function Hero({ onCreated }: { onCreated: (p: Plan) => void }) {
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const run = async (fn: () => Promise<Plan>) => {
    setErr("");
    setBusy(true);
    try {
      onCreated(await fn());
      setUrl("");
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const fromLink = (e: React.FormEvent) => {
    e.preventDefault();
    if (url.trim()) run(() => api.fromYoutube(url.trim(), ""));
  };

  // upload: pick the video, plus optional .srt/.vtt captions, in one go
  const fromFiles = (files: FileList | null) => {
    if (!files?.length) return;
    const list = [...files];
    const video = list.find((f) => f.type.startsWith("video/") || /\.(mp4|webm|mov|mkv)$/i.test(f.name));
    const caps = list.find((f) => /\.(srt|vtt|txt)$/i.test(f.name));
    if (!video) return setErr("Choose a video file (you can select its .srt captions together with it).");
    const form = new FormData();
    form.append("video", video);
    if (caps) form.append("captions", caps);
    form.append("title", video.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " "));
    form.append("target_site", "");
    form.append("video_date", "");
    run(() => api.upload(form));
  };

  return (
    <section className="hero">
      <h1>Turn any tutorial into a <span className="grad">live guide</span>.</h1>
      <p className="sub">Paste a how-to video. Saksham pulls out the steps and walks you through them on the real website.</p>
      <form className="omnibox" onSubmit={fromLink}>
        <svg className="yt" viewBox="0 0 24 24" aria-hidden><path d="M10 15.5v-7l6 3.5-6 3.5Z" /><rect x="2.5" y="5" width="19" height="14" rx="4" /></svg>
        <input value={url} onChange={(e) => setUrl(e.target.value)} placeholder="Paste a YouTube link" aria-label="YouTube link" />
        <button className="cta" disabled={busy || !url.trim()}>{busy ? <span className="spin" /> : "Extract steps"}</button>
      </form>
      <div className="hero-foot">
        <button type="button" className="link" onClick={() => fileRef.current?.click()}>or upload a video file</button>
        <input ref={fileRef} type="file" hidden multiple accept="video/*,.srt,.vtt" onChange={(e) => fromFiles(e.target.files)} />
      </div>
      {err && <div className="toast bad">{err}</div>}
    </section>
  );
}

const VERB: Record<string, string> = {
  click: "Click", type: "Type", select: "Select", check: "Tick", navigate: "Open", scroll: "Scroll", wait: "Wait", verify: "Check", other: "Do",
};

function PlanView({ id, extension, onChanged, onDeleted }: { id: string; extension: boolean; onChanged: () => void; onDeleted: () => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [err, setErr] = useState("");
  const [site, setSite] = useState("");
  const [msg, setMsg] = useState("");
  const [zoom, setZoom] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    let timer: number | undefined;
    const load = async () => {
      try {
        const p = await api.plan(id);
        if (stop) return;
        setPlan(p);
        setSite((s) => s || p.target_site || (p.source_type === "demo" ? DEMO_SITE : ""));
        if (p.status === "processing") timer = window.setTimeout(load, 1500);
        else onChanged();
      } catch (e: any) {
        if (!stop) setErr(e.message);
      }
    };
    load();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (err) return <div className="panel"><div className="toast bad">{err}</div></div>;
  if (!plan) return <div className="panel skeleton" />;

  const launch = async () => {
    setMsg("");
    const target = site.trim();
    if (!target) return setMsg("Add the website you want to be guided on.");
    if (!extension) return setMsg("NO_EXTENSION");
    if (target !== plan.target_site) setPlan(await api.update(plan.id, { target_site: target }));
    try {
      await launchGuide(plan.id, target);
      setMsg("Guide started in a new tab.");
    } catch (e: any) {
      setMsg(e.message);
    }
  };

  const remove = async () => {
    if (confirm("Delete this tutorial?")) {
      await api.remove(plan.id);
      onDeleted();
    }
  };

  const year = plan.video_date?.slice(0, 4);

  return (
    <div className="panel">
      <div className="plan-top">
        <div>
          <h2>{cleanTitle(plan.title)}</h2>
          <div className="meta">
            {year && <span className="pill">{year} video</span>}
            {plan.status === "ready" && <span>{plan.steps.length} steps</span>}
            {plan.source_url && plan.source_type === "youtube" && (
              <a href={plan.source_url} target="_blank" rel="noreferrer">Watch ↗</a>
            )}
          </div>
        </div>
        <button className="icon-btn" onClick={remove} title="Delete tutorial" aria-label="Delete tutorial">
          <svg viewBox="0 0 24 24"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2l1-12M9 7V4h6v3" /></svg>
        </button>
      </div>

      {plan.status === "processing" && (
        <div className="working">
          <div className="bar"><i /></div>
          <span>{plan.progress || "Working…"}</span>
        </div>
      )}
      {plan.status === "error" && (
        <>
          {!(extension && isBlocked(plan)) && <div className="toast bad">{plan.error}</div>}
          {plan.source_type === "youtube" && plan.source_url && !/unavailable/i.test(plan.error || "") && (
            <RetryBox plan={plan} auto={extension && isBlocked(plan)} onPlan={(p) => { setPlan(p); onChanged(); }} />
          )}
        </>
      )}

      {plan.status === "ready" && (
        <>
          <div className="launch">
            <div className="site-field">
              <svg viewBox="0 0 24 24" aria-hidden><circle cx="12" cy="12" r="9" /><path d="M3 12h18M12 3c2.5 3 2.5 15 0 18M12 3c-2.5 3-2.5 15 0 18" /></svg>
              <input value={site} onChange={(e) => setSite(e.target.value)} placeholder="Website to guide on, e.g. https://github.com/new" aria-label="Website to guide on" />
            </div>
            <button className="cta big" onClick={launch}>
              Start guide
              <svg viewBox="0 0 24 24" aria-hidden><path d="M5 12h14M13 6l6 6-6 6" /></svg>
            </button>
          </div>
          {msg === "NO_EXTENSION" ? (
            <div className="toast warn">
              <b>Connect the Saksham extension first.</b> In Chrome open <code>chrome://extensions</code> → Developer mode →
              Load unpacked → <code>extension\dist</code>, then reload this page.
            </div>
          ) : msg ? (
            <div className="toast">{msg}</div>
          ) : null}

          <ol className="timeline">
            {plan.steps.map((s, i) => (
              <StepRow key={i} s={s} i={i} onZoom={setZoom} />
            ))}
          </ol>
        </>
      )}
      {zoom && <div className="lightbox" onClick={() => setZoom(null)}><img src={zoom} alt="Video frame" /></div>}
    </div>
  );
}

// When YouTube blocks the server, the user pastes the transcript from YouTube's "Show transcript" panel
const isBlocked = (p: Plan) => /blocked|sign-in|bot check/i.test(p.error || "");
const autoTried = new Set<string>(); // one automatic attempt per tutorial per page load

function RetryBox({ plan, auto, onPlan }: { plan: Plan; auto: boolean; onPlan: (p: Plan) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [reading, setReading] = useState(false);

  // with the extension: read the transcript in the user's own browser (YouTube doesn't block that)
  useEffect(() => {
    const vid = new URL(plan.source_url).searchParams.get("v");
    if (!auto || !vid || autoTried.has(plan.id)) return;
    autoTried.add(plan.id);
    setReading(true);
    requestTranscript(vid)
      .then((r) => go(r.text))
      .catch((e) => setErr(`Couldn't read the transcript automatically (${e.message}). Paste it below instead.`))
      .finally(() => setReading(false));
  }, [auto, plan.id]); // eslint-disable-line react-hooks/exhaustive-deps

  if (reading)
    return (
      <div className="working">
        <div className="bar"><i /></div>
        <span>YouTube blocks our server, so Saksham is reading the transcript through your browser. A muted YouTube tab opens for a few seconds and closes by itself…</span>
      </div>
    );

  const go = async (transcript: string) => {
    setErr("");
    setBusy(true);
    try {
      onPlan(await api.fromYoutube(plan.source_url, plan.target_site, true, transcript));
      const poll = async () => {
        const p = await api.plan(plan.id);
        onPlan(p);
        if (p.status === "processing") setTimeout(poll, 1500);
      };
      setTimeout(poll, 1500);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="retry-box">
      <div className="retry-head">
        <b>Paste the transcript instead</b>
        <span className="faint">
          On YouTube open the video → <i>...more</i> → <i>Show transcript</i>, select all of it and copy.
        </span>
      </div>
      <textarea value={text} onChange={(e) => setText(e.target.value)} rows={5}
        placeholder={"0:00\nIn this video I'll show you how to...\n0:05\nClick on New repository..."} aria-label="Video transcript" />
      {err && <div className="toast bad">{err}</div>}
      <div className="retry-actions">
        <button className="cta" disabled={busy || !text.trim()} onClick={() => go(text)}>
          {busy ? <span className="spin" /> : "Extract from transcript"}
        </button>
        <button className="link" disabled={busy} onClick={() => go("")}>or try the link again</button>
      </div>
    </div>
  );
}

function StepRow({ s, i, onZoom }: { s: Step; i: number; onZoom: (src: string) => void }) {
  const what = s.target_text || s.target_description;
  return (
    <li className="step">
      <span className="n">{String(i + 1).padStart(2, "0")}</span>
      {s.screenshot ? (
        <button className="thumb" onClick={() => onZoom(s.screenshot!)} aria-label={`Show video frame for step ${i + 1}`}>
          <img src={s.screenshot} alt="" loading="lazy" />
        </button>
      ) : (
        <span className="thumb none" />
      )}
      <div className="what">
        <div className="line">
          <span className={`verb v-${s.action}`}>{VERB[s.action] || s.action}</span>
          <span className="target">{what}</span>
          {s.input_value && s.input_value !== s.target_text && <span className="value">{s.input_value}</span>}
          {s.sensitive && <span className="lock" title="You type this yourself. Saksham never reads it.">🔒</span>}
        </div>
        {s.notes && <div className="note">{s.notes}</div>}
      </div>
      {s.timestamp != null && <span className="time">{formatTime(s.timestamp)}</span>}
    </li>
  );
}

function cleanTitle(t: string) {
  return t.replace(/\s*\([^)]*\bdemo\)\s*$/i, "").replace(/\s*\|.*$/, "").trim() || t;
}

function formatTime(t: number) {
  const m = Math.floor(t / 60);
  const s = Math.floor(t % 60);
  return `${m}:${String(s).padStart(2, "0")}`;
}
