import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, cacheRun, isUploadRun, useData, useRun, useSelectedRun } from "../../lib/data";
import { buildReplayIndex, stateAt } from "../../lib/replay";
import { useLiveStream } from "../../lib/stream";
import SceneReplay from "./SceneReplay";
import { KIND_TEXT, SEV, hhmm, sevColor } from "../../lib/format";
import PropertyPlan from "../../components/PropertyPlan";
import { Timeline } from "./Overview";
import { DetChips, ErrorNote, FrameImage, Sev, Skeleton, useToasts } from "../../components/ui";
import { IconBack, IconPause, IconPlay } from "../../components/Icons";

const PRESETS = [
  { label: "Someone climbs the fence", description: "Person climbing over the perimeter fence", zone: "perimeter_fence" },
  { label: "Smoke at the garage", description: "Smoke rising near the garage", zone: "garage" },
  { label: "A red car arrives", description: "Red Maruti Swift entering through the main gate", zone: "main_gate" },
  { label: "Battery drops", description: "Drone holding position over the driveway", zone: "driveway", battery_pct: 12 },
];

function LivePanel({ runId, onResult }) {
  const { health, index } = useData();
  const [session, setSession] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const [form, setForm] = useState({ description: "", time: "", zone: "", battery_pct: "" });
  const [log, setLog] = useState([]);
  const online = health.state === "online";
  useEffect(() => { setSession(null); setLog([]); }, [runId]);

  const start = async () => {
    setBusy(true); setErr(null);
    try { setSession(await api("/api/sandbox", { method: "POST", body: { scenario_id: runId } })); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  const send = async (preset) => {
    const body = preset ? { description: preset.description, zone: preset.zone, battery_pct: preset.battery_pct } : {
      description: form.description.trim(), time: form.time || undefined, zone: form.zone || undefined,
      battery_pct: form.battery_pct === "" ? undefined : Number(form.battery_pct),
    };
    if (!body.description) { setErr("Describe what the drone sees, for example “person at the shed”."); return; }
    setBusy(true); setErr(null);
    try {
      let s = session;
      if (!s) { s = await api("/api/sandbox", { method: "POST", body: { scenario_id: runId } }); setSession(s); }
      const r = await api(`/api/sandbox/${s.session_id}/frames`, { method: "POST", body });
      setLog((l) => [{ frame: r.frame, events: r.events, alerts: r.alerts }, ...l]);
      onResult(r);
      setForm((f) => ({ ...f, description: "" }));
    } catch (e) {
      setErr(e.status === 404 ? "The live session expired. Send again to start a new one." : e.message);
      if (e.status === 404) setSession(null);
    } finally { setBusy(false); }
  };

  return (
    <section className="panel panel-pad" aria-labelledby="live-h">
      <h2 id="live-h" className="d-4" style={{ margin: 0 }}>Test the agent live</h2>
      <p className="small muted" style={{ margin: "6px 0 14px" }}>
        Describe a new frame. The server replays this run so the agent has its memory, then processes your frame with the real pipeline.
      </p>
      {!online ? (
        <p className="small" style={{ margin: 0 }}>
          {health.state === "waking" ? "The agent is waking up. Free hosting sleeps when idle, so this takes about a minute."
            : "The agent server is not reachable. Saved runs still work; live testing needs the server."}
        </p>
      ) : (
        <>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
            {PRESETS.map((p) => <button key={p.label} className="chip" disabled={busy} onClick={() => send(p)}>{p.label}</button>)}
          </div>
          <form onSubmit={(e) => { e.preventDefault(); send(); }} style={{ display: "grid", gap: 10 }}>
            <label className="field"><span>What the drone sees</span>
              <input className="input" value={form.description} maxLength={240} placeholder="Person in a mask standing at the front door"
                onChange={(e) => setForm({ ...form, description: e.target.value })} />
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(110px, 1fr))", gap: 8 }}>
              <label className="field"><span>Time</span><input className="input" type="time" value={form.time} onChange={(e) => setForm({ ...form, time: e.target.value })} /></label>
              <label className="field"><span>Zone</span>
                <select className="select" value={form.zone} onChange={(e) => setForm({ ...form, zone: e.target.value })}>
                  <option value="">From text</option>
                  {Object.entries(index?.property?.zones || {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
                </select>
              </label>
              <label className="field"><span>Battery %</span><input className="input" type="number" min="0" max="100" value={form.battery_pct} onChange={(e) => setForm({ ...form, battery_pct: e.target.value })} /></label>
            </div>
            <button className="btn" disabled={busy}>{busy ? "Processing frame" : "Send frame"}</button>
          </form>
          {session && <p className="small muted" style={{ margin: "10px 0 0" }}>Live session ready. The agent replayed {session.frames} frames first.</p>}
          {!session && !busy && <button className="btn small ghost" style={{ marginTop: 10 }} onClick={start}>Prepare a live session</button>}
        </>
      )}
      {err && <p role="alert" className="small" style={{ color: "var(--heat-high)", margin: "10px 0 0" }}>{err}</p>}
      <AnimatePresence initial={false}>
        {log.map((r) => (
          <motion.div key={r.frame.frame_id} initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} style={{ overflow: "hidden" }}>
            <div className="sheet" style={{ marginTop: 14 }}>
              <p className="small muted" style={{ margin: 0 }}>Frame {r.frame.seq} at {hhmm(r.frame.ts)}</p>
              <p style={{ margin: "2px 0 6px", fontWeight: 600 }}>{r.frame.description}</p>
              <DetChips dets={r.frame.detections} />
              {r.events.map((e) => <p key={e.event_id} className="small" style={{ margin: "6px 0 0" }}>{e.log_text}</p>)}
              {r.alerts.map((a) => (
                <div key={a.alert_id} style={{ marginTop: 8, paddingLeft: 10, borderLeft: `3px solid ${sevColor(a.severity)}` }}>
                  <Sev s={a.severity} /> <span className="small">{a.change === "new" ? "New alert" : a.change === "escalated" ? "Escalated" : "Updated"}</span>
                  <p style={{ margin: "2px 0", fontWeight: 600 }}>{a.text}</p>
                  {a.change !== "updated" && <p className="small muted" style={{ margin: 0 }}>{a.recommendation}</p>}
                </div>
              ))}
              {!r.events.length && !r.alerts.length && <p className="small muted" style={{ margin: "6px 0 0" }}>No change: nothing here needs attention.</p>}
            </div>
          </motion.div>
        ))}
      </AnimatePresence>
    </section>
  );
}

// real footage gets its own replay (agent/scene.py); scenarios keep the house plan
export default function Replay() {
  const [runId] = useSelectedRun();
  const { run } = useRun(runId);
  if (run?.scene) return <SceneReplay run={run} />;
  return <PlanReplay />;
}

function PlanReplay() {
  const { index, prefs, setPref, health } = useData();
  const [runId] = useSelectedRun();
  const { run: saved, error } = useRun(runId);
  const [params] = useSearchParams();
  const [i, setI] = useState(() => Number(params.get("at") ?? 0));
  const [playing, setPlaying] = useState(() => params.get("at") == null);
  const [live, setLive] = useState(null);
  const [push, toasts] = useToasts();
  // "saved": scrub the pre-built results. "stream": the server processes each frame as it arrives.
  const [source, setSource] = useState("saved");
  const [streamKey, setStreamKey] = useState(0);
  const stream = useLiveStream(runId, source === "stream" ? streamKey : 0, 1.7 / prefs.speed,
    (a, change) => push({ severity: a.severity, title: (change === "escalated" ? "Escalated: " : "") + a.text.replace(/ — .*/, ""), body: a.response ? `Drone: ${a.response.text}` : a.recommendation }));
  const streaming = source === "stream";
  const run = streaming ? stream.run : saved;
  const rx = useMemo(() => (run ? buildReplayIndex(run) : null), [run]);
  const prevI = useRef(-1);
  const startStream = () => { setSource("stream"); setStreamKey((k) => k + 1); setPlaying(false); setLive(null); };

  useEffect(() => { setI(Number(params.get("at") ?? 0)); setLive(null); setSource("saved"); prevI.current = -1; }, [runId]); // eslint-disable-line
  useEffect(() => { if (streaming && run?.frames.length) setI(run.frames.length - 1); }, [streaming, run?.frames.length]);
  // ?live=1 (from the feedback note) starts a live stream as soon as the server is reachable
  const autoLive = useRef(params.get("live") === "1");
  useEffect(() => {
    if (autoLive.current && health.state === "online" && !isUploadRun(runId)) { autoLive.current = false; startStream(); }
  }, [health.state, runId]); // eslint-disable-line
  useEffect(() => {
    if (streaming || !playing || !run) return;
    if (i >= run.frames.length - 1) { setPlaying(false); return; }
    const t = setTimeout(() => setI((x) => x + 1), 1700 / prefs.speed);
    return () => clearTimeout(t);
  }, [playing, i, run, prefs.speed]);
  useEffect(() => {
    if (!rx || streaming) return;
    if (i > prevI.current) for (const a of rx.alerts) if (a.i > prevI.current && a.i <= i && playing) {
      push({ severity: a.severity, title: a.text.replace(/ — .*/, ""), body: a.response ? `Drone: ${a.response.text}` : a.recommendation });
    }
    prevI.current = i;
  }, [i, rx]); // eslint-disable-line

  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  const canStream = !isUploadRun(runId) && health.state === "online";
  const head = (
    <div className="page-head">
      <div>
        <h1 className="d-2">Replay</h1>
        <p className="lede">{streaming
          ? "The agent server is processing this run live: each frame is sent to it as it arrives and the result comes straight back."
          : "Watch the agent process the run frame by frame: what it saw, what it remembered and when it decided to alert."}</p>
      </div>
      {!isUploadRun(runId) && (
        <div className="speed source-toggle" role="group" aria-label="Where the results come from">
          <button className={!streaming ? "on" : ""} onClick={() => setSource("saved")}>Saved results</button>
          <button className={streaming ? "on" : ""} onClick={startStream} disabled={!canStream}
            title={canStream ? "Process every frame on the server, live" : "The agent server is not reachable right now"}>
            <span className={`live-dot ${streaming && stream.status === "streaming" ? "on" : ""}`} />Live on the server
          </button>
        </div>
      )}
    </div>
  );
  if (streaming && (stream.status === "error" || !run || !run.frames.length)) {
    return (
      <div className="page">
        {head}
        <div className="panel panel-pad stream-wait">
          {stream.status === "error" ? (
            <><p className="d-4" style={{ margin: 0 }}>{stream.error}</p>
              <p className="muted">The free server sleeps when idle and can take up to a minute to wake. Saved results still work.</p>
              <p style={{ display: "flex", gap: 10 }}><button className="btn small" onClick={startStream}>Try again</button><button className="btn small ghost" onClick={() => setSource("saved")}>Back to saved results</button></p></>
          ) : (
            <><span className="live-dot on" /><span>{stream.status === "connecting" ? "Connecting to the agent server" : "Waiting for the first frame"}</span></>
          )}
        </div>
      </div>
    );
  }
  if (!run || !index) return <div className="page"><div className="replay"><Skeleton h={520} /><Skeleton h={400} /></div></div>;

  const st = stateAt(run, rx, Math.min(i, run.frames.length - 1));
  const f = st.frame;
  const t = f.telemetry;
  const heat = { ...st.heatByZone };
  if (live) for (const a of live.all_alerts || []) if (a.zone && a.status !== "RESOLVED" && (!heat[a.zone] || SEV.indexOf(a.severity) > SEV.indexOf(heat[a.zone]))) heat[a.zone] = a.severity;
  const droneZone = live?.frame?.telemetry?.zone || st.droneZone;
  const responses = [...st.alerts].filter((a) => a.response && (Math.min(i, run.frames.length - 1) - a.i < 6))
    .sort((a, b) => b.i - a.i).slice(0, 3);
  const liveResponses = (live?.alerts || []).filter((a) => a.response && a.change !== "updated");
  const commands = [...liveResponses, ...responses].map((a) => ({ ...a.response, severity: a.severity }));
  const recent = [...st.events].sort((a, b) => b.i - a.i || b.event_id.localeCompare(a.event_id)).slice(0, 40);

  return (
    <div className="page">
      {head}
      <div className="replay">
        <div>
          <div className="plan-wrap">
            <PropertyPlan zones={index.property.zones} dock={index.property.dock} droneZone={droneZone} trail={st.trail}
              present={st.present} heatByZone={heat} commands={commands} />
          </div>
          {streaming ? (
            <div className="controls stream-bar" aria-live="polite">
              <span className={`live-dot ${stream.status === "streaming" ? "on" : ""}`} />
              <span>{stream.status === "done" ? "Stream finished" : "Live"}: frame {run.frames.length} of {run.expected}</span>
              <span className="small muted">processed on the server in {stream.ms.length ? stream.ms[stream.ms.length - 1].toFixed(1) : "–"} ms</span>
              <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
                {stream.status === "done" && <Link className="btn small" to={`/console/alerts?run=${run.run_id}`} onClick={() => cacheRun(run)}>Open this live run</Link>}
                <button className="btn small ghost" onClick={startStream}>Restart</button>
                <button className="btn small ghost" onClick={() => setSource("saved")}>Saved results</button>
              </span>
            </div>
          ) : (
          <div className="controls">
            <button className="icon-btn" onClick={() => { setI(0); setPlaying(false); }} aria-label="Back to start"><IconBack /></button>
            <button className="btn" onClick={() => { if (i >= run.frames.length - 1) setI(0); setPlaying((p) => !p); }}>
              {playing ? <><IconPause size={16} /> Pause</> : <><IconPlay size={16} /> {i >= run.frames.length - 1 ? "Play again" : "Play"}</>}
            </button>
            <div className="speed" role="group" aria-label="Speed">
              {[1, 2, 4, 8].map((s) => <button key={s} className={prefs.speed === s ? "on" : ""} onClick={() => setPref("speed", s)}>{s}x</button>)}
            </div>
            <span className="small muted" style={{ marginLeft: "auto" }}>Frame {i + 1} of {run.frames.length}</span>
          </div>
          )}
          <Timeline run={run} at={Math.min(i, run.frames.length - 1)} onSeek={streaming && stream.status !== "done" ? undefined : (x) => { setI(x); setPlaying(false); }} />
          {streaming && stream.status === "done" && run.one_sentence && (
            <motion.p initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="summary-line" style={{ marginTop: 18 }}>{run.one_sentence}</motion.p>
          )}
        </div>

        <div style={{ display: "grid", gap: 18 }}>
          <AnimatePresence mode="wait">
            <motion.div key={f.frame_id} data-tour="frame" className="frame-card" initial={{ opacity: 0.4 }} animate={{ opacity: 1 }} transition={{ duration: 0.25 }}>
              {f.image_url && <FrameImage src={f.image_url} dets={f.detections} alt={f.description} style={{ marginBottom: 12 }} />}
              <div className="clock">{hhmm(f.ts)}</div>
              <p className="desc">{f.description}</p>
              <DetChips dets={f.detections} />
              <div className="tele">
                <div><span className="num word">{t ? index.property.zones[t.zone]?.label : "–"}</span><span className="small muted">Looking at</span></div>
                <div><span className="num">{t?.alt_m ?? "–"} m</span><span className="small muted">Altitude</span></div>
                <div><span className="num" style={{ color: t?.battery_pct < 25 ? "var(--heat-high)" : undefined }}>{t?.battery_pct != null ? Math.round(t.battery_pct) + "%" : "–"}</span><span className="small muted">Battery</span></div>
                <div><span className="num word">{t ? t.drone_state.charAt(0) + t.drone_state.slice(1).toLowerCase() : "No signal"}</span><span className="small muted">State</span></div>
              </div>
            </motion.div>
          </AnimatePresence>
          <AnimatePresence>
            {commands.length > 0 && (
              <motion.section initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="panel panel-pad"
                style={{ borderColor: `var(--heat-${commands[0].severity.toLowerCase()})` }}>
                <h2 className="d-4" style={{ margin: "0 0 8px" }}>Drone response</h2>
                {commands.map((c, k) => (
                  <div key={k} style={{ display: "grid", gridTemplateColumns: "auto minmax(0,1fr)", gap: 12, alignItems: "baseline", padding: "6px 0", borderTop: k ? "1px solid var(--line)" : 0 }}>
                    <span className="chip" style={{ background: `var(--heat-${c.severity.toLowerCase()})`, borderColor: "transparent", color: "#18252a", fontWeight: 600 }}>{c.action.replace(/_/g, " ").toLowerCase()}</span>
                    <span>{c.text}<span className="small muted" style={{ display: "block" }}>{[c.spotlight && "Spotlight", c.siren && "Siren", c.record && "Recording", c.alt_m && `${c.alt_m} m`].filter(Boolean).join(", ")}</span></span>
                  </div>
                ))}
                <p className="small muted" style={{ margin: "8px 0 0" }}>Simulated command. A real dock would receive it through its mission API.</p>
              </motion.section>
            )}
          </AnimatePresence>
          <section>
            <h2 className="d-4" style={{ margin: "0 0 8px" }}>Agent log</h2>
            {recent.length === 0 ? <p className="muted small">Nothing logged yet. The log fills as objects arrive.</p> : (
              <ul className="log">
                {recent.map((e) => (
                  <li key={e.event_id} className={e.kind === "UNUSUAL" ? "unusual" : e.kind === "HELD_BACK" ? "held" : undefined}><span className="t">{hhmm(e.ts)}</span><span><span className="small muted">{KIND_TEXT[e.kind] || e.kind}. </span>{e.log_text.replace(/, \d\d:\d\d\.(?=$| —)/, ".")}</span></li>
                ))}
              </ul>
            )}
          </section>
          {!isUploadRun(runId) && !streaming && <LivePanel runId={runId} onResult={(r) => {
            setLive(r);
            for (const a of r.alerts) if (a.change !== "updated") push({ severity: a.severity, title: a.text, body: a.recommendation });
          }} />}
        </div>
      </div>
      {toasts}
    </div>
  );
}
