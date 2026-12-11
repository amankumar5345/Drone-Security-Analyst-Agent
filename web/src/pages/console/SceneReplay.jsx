/* Replay for real footage.

   Main panel: your original clip (kept in this browser) playing in real time, with every person and
   vehicle traced live by the detector running in your browser. Boxes stay on their objects because
   detection runs on a copy of the clip that plays slightly ahead, and each box is drawn on the
   frame it was found in (lib/liveTrace.js). Without the clip on this device, the main panel shows
   the analysed frames themselves, one per second, with the agent's boxes exactly in place.
   Side panel: the analysed frames as photos, with the agent's boxes.
   Below: the map built from the video, the agent's log and its alerts, all following the playhead.
   Live: the same clip analysed again as it plays (LiveAnalyze), with the vision model and the
   agent answering in real time. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { useData } from "../../lib/data";
import { sevColor } from "../../lib/format";
import { loadVideo } from "../../lib/videoStore";
import { boxesAt, detectFrame, makeTracker, trailsAt } from "../../lib/liveTrace";
import { detectYolo, loadYolo } from "../../lib/yoloDetector";
import SceneMap, { eventTime, frameTimes } from "../../components/SceneMap";
import { DetChips, FrameImage, Sev, useToasts } from "../../components/ui";
import LiveAnalyze from "./LiveAnalyze";
import { IconBack, IconPause, IconPlay } from "../../components/Icons";

const KIND = { DRONE: "Drone", ARRIVALS: "Arrived", FIRST_SEEN: "Arrived", EXITED: "Left", DWELL: "Stayed", MOVED: "Moving",
  UNUSUAL: "Unusual", HELD_BACK: "Held back", SUMMARY: "Scene", SCENE: "Vision", SEEN: "Vision", VISION: "Vision" };
const COLOR = { person: "#ec5528", vehicle: "#e2b93b" };
export const mmss = (s) => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, "0")}`;

/* The live-traced video. Reports its time through onTime; seeks arrive through seekTo. */
// the analysed frame at video time m says the vision model counted no vehicles there
function noVehicleAt(frames, m) {
  let f = null;
  for (const x of frames || []) { if (x.t_s <= m + 0.5) f = x; else break; }
  return !!f?.no_vehicles;
}

function TracedVideo({ src, playing, speed, seekTo, onTime, onEnded, trace, frames }) {
  const show = useRef(null), lead = useRef(null), canvas = useRef(null);
  const passes = useRef([]);
  const tracker = useRef(makeTracker());
  const lag = useRef(1.2);
  const [status, setStatus] = useState("Loading the detector");
  const [rate, setRate] = useState(null);

  // keep the hidden copy `lag` seconds ahead of the visible one
  const syncLead = (force) => {
    const s = show.current, l = lead.current;
    if (!s || !l || !isFinite(s.duration)) return;
    const want = Math.min(s.duration, s.currentTime + lag.current);
    if (force || Math.abs(l.currentTime - want) > 0.35) l.currentTime = want;
  };

  useEffect(() => {
    const s = show.current, l = lead.current;
    if (!s || !l) return;
    s.playbackRate = l.playbackRate = speed;
    if (playing) { syncLead(true); s.play().catch(() => {}); l.play().catch(() => {}); }
    else { s.pause(); l.pause(); }
  }, [playing, speed]); // eslint-disable-line

  useEffect(() => {
    if (seekTo == null || !show.current) return;
    show.current.currentTime = seekTo.t;
    passes.current = [];
    tracker.current = makeTracker();
    syncLead(true);
  }, [seekTo]); // eslint-disable-line

  // detection loop: on the leading copy while playing, on the visible frame when paused
  useEffect(() => {
    if (!trace) return;
    let alive = true;
    (async () => {
      let det;
      try { det = await loadYolo((m) => setStatus(m)); } catch { setStatus("The detector could not load, so the video plays without tracing"); return; }
      const size = det.meta.live_imgsz || 640;
      setStatus(null);
      const times = [];
      while (alive) {
        const l = lead.current, s = show.current;
        if (!l || !s || l.readyState < 2 || s.readyState < 2) { await new Promise((r) => setTimeout(r, 100)); continue; }
        const near = passes.current.some((p) => Math.abs(p.t - s.currentTime) < 0.2);
        if (s.paused && near) { await new Promise((r) => setTimeout(r, 150)); continue; }
        const src = s.paused ? s : l;
        const t = src.currentTime;
        const t0 = performance.now();
        const boxes = tracker.current(await detectFrame(det, detectYolo, src, size));
        if (!alive) break;
        const ms = performance.now() - t0;
        if (src === l && Math.abs(l.currentTime - t) > 0.6) continue;     // the copy jumped during detection
        passes.current = [...passes.current.filter((p) => p.t > s.currentTime - 3 && Math.abs(p.t - t) > 0.05), { t, boxes }]
          .sort((a, b) => a.t - b.t);
        times.push(ms); if (times.length > 8) times.shift();
        const avg = times.reduce((a, b) => a + b, 0) / times.length;
        setRate(1000 / avg);
        // stay ahead by more than one detection, so every frame on screen has a pass after it too
        lag.current = Math.min(6, Math.max(1.0, (avg / 1000) * speed * 2.2));
        await new Promise((r) => setTimeout(r, 0));
      }
    })();
    return () => { alive = false; };
  }, [trace, speed]);

  // draw loop on the visible video
  useEffect(() => {
    let raf;
    const draw = () => {
      const s = show.current, c = canvas.current;
      if (s && c) {
        onTime(s.currentTime);
        if (!s.paused) syncLead(false);
        const W = c.clientWidth, H = c.clientHeight, dpr = window.devicePixelRatio || 1;
        if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
        const g = c.getContext("2d");
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        g.clearRect(0, 0, W, H);
        if (trace) {
          const m = s.currentTime;
          g.lineWidth = 2;
          for (const tr of trailsAt(passes.current, m, 2 * Math.max(1, s.playbackRate)).filter((x) => !(noVehicleAt(frames, m) && x.cls === "vehicle"))) {
            g.strokeStyle = COLOR[tr.cls]; g.globalAlpha = 0.7;
            g.beginPath();
            tr.pts.forEach(([, x, y, sz], i) => {
              const p = tr.pts[i - 1];
              // never draw a jump longer than the object could move between passes
              if (i && Math.hypot((x - p[1]) * W, (y - p[2]) * H) <= Math.max(sz * W, sz * H) * 1.5) g.lineTo(x * W, y * H);
              else g.moveTo(x * W, y * H);
            });
            g.stroke();
          }
          g.globalAlpha = 1;
          // where the vision model counted no vehicles, the agent left the detector's cars out: so does the drawing
          const fr = noVehicleAt(frames, m);
          const boxes = boxesAt(passes.current, m, 0.45 + 0.45 * s.playbackRate).filter((b) => !(fr && b.cls === "vehicle"));
          g.lineWidth = boxes.length > 20 ? 1.3 : 2;
          for (const b of boxes) {
            g.strokeStyle = COLOR[b.cls];
            g.strokeRect(b.x * W, b.y * H, b.w * W, b.h * H);
          }
        }
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [trace]); // eslint-disable-line

  return (
    <>
      <video ref={show} src={src} muted playsInline onEnded={onEnded}
        onLoadedMetadata={(e) => { if (seekTo) e.currentTarget.currentTime = seekTo.t; }} />
      <video ref={lead} src={src} muted playsInline aria-hidden="true" style={{ display: "none" }} />
      <canvas ref={canvas} className="scene-boxes" aria-hidden="true" />
      {trace && (status || rate) && (
        <span className="trace-status">{status || `Tracing live in your browser, ${rate >= 1 ? rate.toFixed(1) : rate.toFixed(2)} passes a second`}</span>
      )}
    </>
  );
}

function FrameStrip({ run, k, onPick }) {
  const box = useRef(null);
  useEffect(() => {                       // keep the current frame in view, scrolling the strip only
    const b = box.current, el = b?.querySelector(`[data-k="${k}"]`);
    if (!b || !el) return;
    const top = el.offsetTop - b.offsetTop;
    if (top < b.scrollTop || top + el.offsetHeight > b.scrollTop + b.clientHeight) b.scrollTo({ top: Math.max(0, top - 8), behavior: "smooth" });
  }, [k]);
  return (
    <div className="frame-strip" ref={box} aria-label="Analysed frames">
      {run.frames.map((f, i) => (
        <button key={f.frame_id} data-k={i} className={`strip-item${i === k ? " on" : ""}`} onClick={() => onPick(i)}>
          {f.image_url && <FrameImage src={f.image_url} dets={f.detections} alt={f.description} />}
          <span className="small"><b>{mmss(f.t_s ?? i)}</b> {f.detections.length} objects</span>
        </button>
      ))}
    </div>
  );
}

export default function SceneReplay({ run }) {
  const { prefs, setPref } = useData();
  const sc = run.scene;
  const times = useMemo(() => frameTimes(run), [run]);
  const duration = (times[times.length - 1] || 0) + (sc.interval_s || 1);
  const atParam = Number(new URLSearchParams(window.location.search).get("at"));
  const start = atParam > 0 && atParam < times.length ? times[atParam] : 0;
  const [t, setT] = useState(start);
  const [playing, setPlaying] = useState(() => !(atParam > 0));
  const [clip, setClip] = useState(undefined);         // undefined: checking, null: not on this device
  const [blob, setBlob] = useState(null);
  const [mode, setMode] = useState(() => (new URLSearchParams(window.location.search).get("mode") === "live" ? "live" : "recorded"));
  const pickMode = (m) => {
    setMode(m); setPlaying(false);
    const q = new URLSearchParams(window.location.search);
    if (m === "live") q.set("mode", "live"); else q.delete("mode");
    window.history.replaceState(null, "", `${window.location.pathname}?${q}`);
  };
  const defaults = useMemo(() => ({
    areas: (sc.areas || []).map(({ name, kind, rect }) => ({ name, kind, rect })),
    start: run.stats?.clock_known === false ? "" : run.frames[0]?.ts?.slice(11, 16) || "",
    name: run.scenario?.title || run.title || "Video",
  }), [run, sc]);
  const [trace, setTrace] = useState(true);
  const [seekTo, setSeekTo] = useState(() => (start ? { t: start } : null));
  const [push, toasts] = useToasts();
  const prevT = useRef(0);
  const speed = [0.5, 1, 2, 4].includes(prefs.speed) ? prefs.speed : 1;

  useEffect(() => {
    let url = null, alive = true;
    loadVideo(run.run_id).then((blob) => {
      if (!alive) return;
      if (blob) { url = URL.createObjectURL(blob); setClip(url); setBlob(blob); } else setClip(null);
    });
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [run.run_id]);

  // without the clip: a steady real-time clock steps through the analysed frames
  useEffect(() => {
    if (clip !== null || !playing) return;
    let raf, last = performance.now();
    const tick = (now) => {
      setT((x) => {
        const n = x + ((now - last) / 1000) * speed;
        if (n >= duration) { setPlaying(false); return duration; }
        return n;
      });
      last = now;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, clip, speed, duration]);

  const seek = (x) => {
    const v = Math.max(0, Math.min(duration, x));
    setT(v); prevT.current = v; setSeekTo({ t: v });
  };

  let k = 0;
  for (let i = 0; i < times.length; i++) if (times[i] <= t + 1e-6) k = i;
  const frame = run.frames[k];
  const events = useMemo(() => run.events.map((e) => ({ ...e, at: eventTime(run, e.ts) })), [run]);
  const alerts = useMemo(() => run.alerts.map((a) => ({ ...a, at: eventTime(run, a.first_ts) })), [run]);
  const past = events.filter((e) => e.at <= t + 0.01).reverse().slice(0, 60);
  const shownAlerts = alerts.filter((a) => a.at <= t + 0.01);
  const droneNow = [...events].reverse().find((e) => e.kind === "DRONE" && e.at <= t + 0.01);
  const commands = shownAlerts.filter((a) => a.response && t - a.at < 8).slice(-2);

  useEffect(() => {                                    // toasts as the playhead passes an alert
    if (playing) for (const a of alerts) if (a.at > prevT.current && a.at <= t) {
      push({ severity: a.severity, title: a.text.replace(/ — .*/, ""), body: a.response ? `Drone: ${a.response.text}` : a.recommendation });
    }
    prevT.current = t;
  }, [t]); // eslint-disable-line

  const W = sc.width, H = sc.height;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Replay</h1>
          <p className="lede">{mode === "live"
            ? "Your footage analysed again as it plays: boxes on every object, the vision model looking every few seconds, and the agent’s log and alerts appearing the moment they happen."
            : "Your footage as the agent saw it: the video with every object traced, the frames it analysed, the map it built, and what it logged and flagged."}</p>
        </div>
        <div className="speed mode-pick" role="group" aria-label="How to watch">
          <button className={mode === "recorded" ? "on" : ""} onClick={() => pickMode("recorded")}>Recorded analysis</button>
          <button className={mode === "live" ? "on" : ""} onClick={() => pickMode("live")}><span className={`live-dot${mode === "live" ? " on" : ""}`} /> Live</button>
        </div>
      </div>

      {mode === "live" ? (
        clip === undefined ? <div className="skel" style={{ height: 320 }} /> :
          <LiveAnalyze key={run.run_id} clip={blob} defaults={defaults} embedded />
      ) : (<>

      <div className="scene-top">
        <div>
          <div className="scene-media" style={{ aspectRatio: `${W} / ${H}` }}>
            {clip ? (
              <TracedVideo src={clip} playing={playing} speed={speed} seekTo={seekTo} trace={trace} frames={run.frames}
                onTime={setT} onEnded={() => setPlaying(false)} />
            ) : clip === null && frame?.image_url ? (
              <AnimatePresence initial={false}>
                <motion.div key={frame.frame_id} initial={{ opacity: 0.4 }} animate={{ opacity: 1 }} transition={{ duration: 0.25 }}
                  className="scene-still">
                  <FrameImage src={frame.image_url} dets={frame.detections} alt={frame.description} style={{ borderRadius: 0 }} />
                </motion.div>
              </AnimatePresence>
            ) : <div className="skel" style={{ position: "absolute", inset: 0 }} />}
            <span className="scene-clock">{mmss(t)} / {mmss(duration)}</span>
          </div>
          <div className="controls">
            <button className="icon-btn" onClick={() => { seek(0); setPlaying(false); }} aria-label="Back to start"><IconBack /></button>
            <button className="btn" onClick={() => { if (t >= duration - 0.05) seek(0); setPlaying((p) => !p); }}>
              {playing ? <><IconPause size={16} /> Pause</> : <><IconPlay size={16} /> {t >= duration - 0.05 ? "Play again" : "Play"}</>}
            </button>
            <div className="speed" role="group" aria-label="Speed">
              {[0.5, 1, 2, 4].map((s) => <button key={s} className={speed === s ? "on" : ""} onClick={() => setPref("speed", s)}>{s}x</button>)}
            </div>
            {clip && (
              <label className="small" style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
                <input type="checkbox" checked={trace} onChange={(e) => setTrace(e.target.checked)} /> Trace objects
              </label>
            )}
            <span className="small muted" style={{ marginLeft: "auto" }}>
              {clip ? "Your original clip, from this browser" : clip === null ? `The ${run.frames.length} analysed frames, one every ${sc.interval_s || 1} s` : ""}
            </span>
          </div>
          <div className="scene-timeline" onPointerDown={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            const go = (ev) => seek(((ev.clientX - r.left) / r.width) * duration);
            go(e); e.currentTarget.setPointerCapture(e.pointerId);
            e.currentTarget.onpointermove = (ev) => ev.buttons && go(ev);
          }} role="slider" aria-label="Position in the video" aria-valuemin={0} aria-valuemax={Math.round(duration)} aria-valuenow={Math.round(t)} tabIndex={0}
            onKeyDown={(e) => { if (e.key === "ArrowRight") seek(t + 5); if (e.key === "ArrowLeft") seek(t - 5); }}>
            {times.map((x, i) => <span key={i} className="tick" style={{ left: `${(x / duration) * 100}%` }} />)}
            {alerts.map((a) => <span key={a.alert_id} className="atick" title={a.text} style={{ left: `${(a.at / duration) * 100}%`, background: sevColor(a.severity) }} />)}
            <span className="head" style={{ left: `${(t / duration) * 100}%` }} />
          </div>
          <p className="small muted" style={{ marginTop: 10 }}>
            {clip === null
              ? "The original clip is not stored on this device, so the main view shows the analysed frames. Upload the clip again from this browser to replay the full video with live tracing."
              : "Boxes on the video are traced live by the detector in your browser and stay on their objects. The numbered objects, logs and alerts come from the agent’s analysis of the frames on the right."}
          </p>
        </div>
        <aside>
          <p className="label" style={{ margin: "0 0 8px" }}>Frames the agent analysed</p>
          <FrameStrip run={run} k={k} onPick={(i) => { seek(times[i]); setPlaying(false); }} />
        </aside>
      </div>

      <div className="scene-replay" style={{ marginTop: 28 }}>
        <SceneMap run={run} t={t} onSeek={seek} />
        <div className="frame-card">
          <div className="clock">{mmss(t)} <span className="small muted" style={{ fontFamily: "var(--text)" }}>into the clip{run.stats?.clock_known === false ? "" : `, ${frame?.ts?.slice(11, 19)} on the clock`}</span></div>
          <p className="desc" style={{ fontSize: 18 }}>{frame?.description}</p>
          <DetChips dets={frame?.detections || []} />
          <div className="tele">
            <div><span className="num word" style={{ fontSize: 16 }}>{droneNow ? droneNow.log_text.replace(/^The drone /, "").replace(/\.$/, "") : "held its view"}</span><span className="small muted">Drone</span></div>
            <div><span className="num word" style={{ fontSize: 16 }}>{sc.view.tilt.split(":")[0]}</span><span className="small muted">Camera</span></div>
            <div><span className="num">{(sc.frames[k]?.scale || 1).toFixed(2)}×</span><span className="small muted">Ground per pixel vs start</span></div>
            <div><span className="num">{(sc.frames[k]?.segment ?? 0) + 1} / {sc.view.views}</span><span className="small muted">View</span></div>
          </div>
        </div>
      </div>

      <div className="scene-below">
        <section>
          <h2 className="d-4" style={{ margin: "0 0 8px" }}>Agent log</h2>
          {past.length === 0 ? <p className="muted small">Nothing yet. The log fills as the video plays.</p> : (
            <ul className="log">
              {past.map((e) => (
                <li key={e.event_id} className={e.kind === "DRONE" ? "held" : e.kind === "SUMMARY" ? "summary" : undefined}>
                  <span className="t">{mmss(e.at)}</span>
                  <span><span className="small muted">{KIND[e.kind] || e.kind}. </span>{e.log_text}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section>
          <AnimatePresence>
            {commands.length > 0 && (
              <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="panel panel-pad"
                style={{ borderColor: sevColor(commands[commands.length - 1].severity), marginBottom: 14 }}>
                <h2 className="d-4" style={{ margin: "0 0 6px" }}>Drone response</h2>
                {commands.map((a) => <p key={a.alert_id} style={{ margin: "4px 0" }}><span className="chip" style={{ marginRight: 8 }}>{a.response.action.replace(/_/g, " ").toLowerCase()}</span>{a.response.text}</p>)}
                <p className="small muted" style={{ margin: "6px 0 0" }}>Simulated command, as a dock would receive it.</p>
              </motion.div>
            )}
          </AnimatePresence>
          <h2 className="d-4" style={{ margin: "0 0 8px" }}>Alerts so far</h2>
          {shownAlerts.length === 0 ? (
            <p className="muted small">{alerts.length ? `${alerts.length} alert${alerts.length > 1 ? "s" : ""} later in the clip.` : "Nothing in this clip needed an alert."}</p>
          ) : shownAlerts.slice().reverse().map((a) => (
            <Link key={a.alert_id} to={`/console/alerts?run=${run.run_id}&id=${encodeURIComponent(a.alert_id)}`} className="alert-row" style={{ "--c": sevColor(a.severity) }}>
              <span className="bar" /><span><span className="t">{a.text}</span><span className="small muted" style={{ display: "block", marginTop: 2 }}><Sev s={a.severity} /> at {mmss(a.at)}</span></span>
            </Link>
          ))}
        </section>
      </div>
      </>)}
      {toasts}
    </div>
  );
}
