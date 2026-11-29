import { useEffect, useState } from "react";

// The Saksham extension's content script answers window.postMessage pings on this origin.
export function useExtension() {
  const [installed, setInstalled] = useState(false);
  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (e.source === window && e.data?.source === "saksham-ext" && ["READY", "PONG"].includes(e.data.type)) setInstalled(true);
    };
    window.addEventListener("message", onMsg);
    const ping = () => window.postMessage({ source: "saksham-web", type: "PING" }, location.origin);
    ping();
    const t = setInterval(ping, 2000);
    return () => {
      window.removeEventListener("message", onMsg);
      clearInterval(t);
    };
  }, []);
  return installed;
}

export function launchGuide(planId: string, url: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      window.removeEventListener("message", onMsg);
      reject(new Error("The Saksham extension didn't answer. Is it installed and enabled? (reload this page after installing)"));
    }, 4000);
    const onMsg = (e: MessageEvent) => {
      if (e.source !== window || e.data?.source !== "saksham-ext") return;
      if (e.data.type === "LAUNCHED") {
        clearTimeout(timer);
        window.removeEventListener("message", onMsg);
        resolve();
      } else if (e.data.type === "ERROR") {
        clearTimeout(timer);
        window.removeEventListener("message", onMsg);
        reject(new Error(e.data.error));
      }
    };
    window.addEventListener("message", onMsg);
    window.postMessage({ source: "saksham-web", type: "LAUNCH", planId, url }, location.origin);
  });
}

// YouTube blocks cloud servers, so the extension reads "Show transcript" in the user's own browser
export function requestTranscript(videoId: string): Promise<{ text: string; title: string }> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => done(new Error("The extension took too long to read the transcript")), 90_000);
    const onMsg = (e: MessageEvent) => {
      if (e.source !== window || e.data?.source !== "saksham-ext" || e.data.videoId !== videoId) return;
      if (e.data.type === "TRANSCRIPT_RESULT") done(null, { text: e.data.text, title: e.data.title });
      else if (e.data.type === "TRANSCRIPT_ERROR") done(new Error(e.data.error));
    };
    const done = (err: Error | null, data?: { text: string; title: string }) => {
      clearTimeout(timer);
      window.removeEventListener("message", onMsg);
      err ? reject(err) : resolve(data!);
    };
    window.addEventListener("message", onMsg);
    window.postMessage({ source: "saksham-web", type: "TRANSCRIPT", videoId }, location.origin);
  });
}
