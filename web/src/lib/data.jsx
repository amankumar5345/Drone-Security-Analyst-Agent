import { registerSceneZones } from "./format";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";

/* Static-first: the dashboard reads pre-built JSON (always available), and talks to
   the API only for live work (sandbox, Q&A, SQLite index queries). Free hosting sleeps,
   so the API status is tracked as online / waking / offline. */

export const API = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "");
export const mediaUrl = (u) => (u && u.startsWith("/media/") ? `${API}${u}` : u);
// runs that live only on the server: uploaded videos and finished live streams
export const isUploadRun = (id) => typeof id === "string" && (id.startsWith("vid-") || id.startsWith("live-"));
const DataCtx = createContext(null);
const runCache = new Map();

async function getJSON(url, opts = {}) {
  const res = await fetch(url, opts);
  if (!res.ok) {
    let msg = `${res.status}`;
    let retry;
    try { const j = await res.json(); msg = j.error?.message || msg; retry = j.error?.retry_in; } catch { /* not json */ }
    const e = new Error(msg); e.status = res.status; e.retry_in = retry; throw e;
  }
  return res.json();
}

export function api(path, { method = "GET", body, timeout = 25000 } = {}) {
  const ctl = new AbortController();
  const t = setTimeout(() => ctl.abort(), timeout);
  return getJSON(`${API}${path}`, {
    method, signal: ctl.signal,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  }).finally(() => clearTimeout(t));
}

function readPref(key, fallback) {
  try { const v = localStorage.getItem(`vigil.${key}`); return v == null ? fallback : JSON.parse(v); } catch { return fallback; }
}
function writePref(key, v) { try { localStorage.setItem(`vigil.${key}`, JSON.stringify(v)); } catch { /* storage unavailable */ } }

export function DataProvider({ children }) {
  const [index, setIndex] = useState(null);
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState(null);
  const [health, setHealth] = useState({ state: "checking", data: null });
  const [prefs, setPrefs] = useState(() => ({
    theme: readPref("theme", "auto"), motion: readPref("motion", "full"), speed: readPref("speed", 4),
  }));
  const setPref = useCallback((k, v) => { writePref(k, v); setPrefs((p) => ({ ...p, [k]: v })); }, []);

  useEffect(() => {
    Promise.all([getJSON("/data/index.json"), getJSON("/data/metrics.json")])
      .then(([i, m]) => { setIndex(i); setMetrics(m); })
      .catch((e) => setError(e));
  }, []);

  // Health: a slow first answer means the free instance is waking up (~1 min).
  const tries = useRef(0);
  const check = useCallback(async () => {
    const slow = setTimeout(() => setHealth((h) => (h.state === "online" ? h : { ...h, state: "waking" })), 2500);
    try {
      const d = await api("/health", { timeout: 70000 });
      setHealth({ state: "online", data: d });
    } catch {
      tries.current += 1;
      setHealth({ state: tries.current < 4 ? "waking" : "offline", data: null });
      if (tries.current < 4) setTimeout(check, 8000);
    } finally { clearTimeout(slow); }
  }, []);
  useEffect(() => { check(); }, [check]);

  const value = useMemo(() => ({ index, metrics, error, health, recheck: () => { tries.current = 0; check(); }, prefs, setPref }),
    [index, metrics, error, health, check, prefs, setPref]);
  return <DataCtx.Provider value={value}>{children}</DataCtx.Provider>;
}

export const useData = () => useContext(DataCtx);

/* Footage analysed on this server (live sessions, uploads), for the run picker and the Live video page.
   Refreshed when a session is saved (event "vigil:runs") and when the tab comes back into view. */
export function useRecentRuns() {
  const { health } = useData();
  const [state, setState] = useState({ runs: [], keep: 24 });
  const online = health.state === "online";
  useEffect(() => {
    if (!online) return undefined;
    let alive = true;
    const load = () => api("/api/runs/recent").then((r) => alive && setState({ runs: r.runs, keep: r.keep_hours })).catch(() => {});
    load();
    window.addEventListener("vigil:runs", load);
    window.addEventListener("focus", load);
    return () => { alive = false; window.removeEventListener("vigil:runs", load); window.removeEventListener("focus", load); };
  }, [online]);
  return state;
}

export function cacheRun(run) { runCache.set(run.run_id, run); }

export function useRun(runId) {
  const [state, setState] = useState(() => ({ run: runCache.get(runId) || null, error: null }));
  registerSceneZones(state.run?.scene?.zones);
  useEffect(() => {
    if (!runId) return;
    if (runCache.has(runId)) { setState({ run: runCache.get(runId), error: null }); return; }
    setState({ run: null, error: null });
    let live = true;
    (isUploadRun(runId) ? getJSON(`${API}/api/runs/${runId}/bundle`) : getJSON(`/data/runs/${runId}.json`))
      .then((r) => { runCache.set(runId, r); if (live) setState({ run: r, error: null }); })
      .catch((e) => live && setState({ run: null, error: e }));
    return () => { live = false; };
  }, [runId]);
  return state;
}

export const DEFAULT_RUN = "03_night_loiter";
export function useSelectedRun() {
  const [params, setParams] = useSearchParams();
  const { index } = useData();
  const ids = index?.scenarios.map((s) => s.id) || [];
  let runId = params.get("run") || DEFAULT_RUN;
  if (ids.length && !ids.includes(runId) && !isUploadRun(runId)) runId = ids[0];
  const setRun = (id) => { const p = new URLSearchParams(params); p.set("run", id); setParams(p, { replace: true }); };
  return [runId, setRun];
}
