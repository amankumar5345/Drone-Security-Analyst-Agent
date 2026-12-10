/* Replay for real footage. Plays your original clip (kept in this browser) in real time, or the
   analysed frames one after another if the clip is not on this device, with the agent's boxes on
   top. Boxes glide between analysed frames when it is the same object. The map built from the
   video, the log and the alerts follow the playhead. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { mediaUrl, useData } from "../../lib/data";
import { sevColor } from "../../lib/format";
import { loadVideo } from "../../lib/videoStore";
import SceneMap, { eventTime, frameTimes } from "../../components/SceneMap";
import { DetChips, Sev, useToasts } from "../../components/ui";
import { IconBack, IconPause, IconPlay } from "../../components/Icons";

const KIND = { DRONE: "Drone", ARRIVALS: "Arrived", FIRST_SEEN: "Arrived", EXITED: "Left", DWELL: "Stayed", MOVED: "Moving",
  UNUSUAL: "Unusual", HELD_BACK: "Held back" };
export const mmss = (s) => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, "0")}`;

function boxesAt(run, times, k, t) {
  const f = run.frames[k];
  const next = run.frames[k + 1];
  const cut = run.scene.frames[k + 1]?.segment !== run.scene.frames[k]?.segment;
  const a = next && !cut ? Math.min(1, Math.max(0, (t - times[k]) / Math.max(0.01, times[k + 1] - times[k]))) : 0;
  const after = next ? Object.fromEntries(next.detections.filter((d) => d.entity_id).map((d) => [d.entity_id, d])) : {};
  return f.detections.filter((d) => d.bbox).map((d) => {
    const n = d.entity_id && after[d.entity_id];
    const b = n && n.bbox && a > 0 ? d.bbox.map((v, i) => v + (n.bbox[i] - v) * a) : d.bbox;
    return { ...d, bbox: b };
  });
}

export default function SceneReplay({ run }) {
  const { prefs, setPref } = useData();
  const sc = run.scene;
  const times = useMemo(() => frameTimes(run), [run]);
  const duration = (times[times.length - 1] || 0) + (sc.interval_s || 1);
  const [t, setT] = useState(() => {
    const at = Number(new URLSearchParams(window.location.search).get("at"));
    return at > 0 && at < times.length ? times[at] : 0;
  });
  const [playing, setPlaying] = useState(() => !new URLSearchParams(window.location.search).get("at"));
  const [clip, setClip] = useState(undefined);         // undefined: checking, null: not on this device
  const [push, toasts] = useToasts();
  const video = useRef(null);
  const prevT = useRef(0);

  useEffect(() => {
    let url = null, alive = true;
    loadVideo(run.run_id).then((blob) => {
      if (!alive) return;
      if (blob) { url = URL.createObjectURL(blob); setClip(url); } else setClip(null);
    });
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [run.run_id]);

  // clock: the real video drives time when we have it; otherwise a steady real-time clock
  useEffect(() => {
    if (!playing) { video.current?.pause(); return; }
    let raf, last = performance.now();
    if (clip && video.current) {
      video.current.playbackRate = prefs.speed;
      video.current.play().catch(() => setPlaying(false));
    }
    const tick = (now) => {
      if (clip && video.current) setT(video.current.currentTime);
      else setT((x) => {
        const n = x + ((now - last) / 1000) * prefs.speed;
        if (n >= duration) { setPlaying(false); return duration; }
        return n;
      });
      last = now;
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, clip, prefs.speed, duration]);

  const seek = (x) => {
    const v = Math.max(0, Math.min(duration, x));
    setT(v); prevT.current = v;
    if (video.current) video.current.currentTime = v;
  };

  let k = 0;
  for (let i = 0; i < times.length; i++) if (times[i] <= t + 1e-6) k = i;
  const frame = run.frames[k];
  const boxes = boxesAt(run, times, k, t);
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
  const busy = boxes.length > 14;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Replay</h1>
          <p className="lede">Your footage as the agent saw it: every object it followed, the map it built from the video, and what it logged and flagged, moment by moment.</p>
        </div>
      </div>

      <div className="scene-replay">
        <div>
          <div className="scene-media" style={{ aspectRatio: `${W} / ${H}` }}>
            {clip ? (
              <video ref={video} src={clip} muted playsInline onEnded={() => setPlaying(false)}
                onLoadedMetadata={(e) => { e.currentTarget.currentTime = t; }} />
            ) : frame?.image_url ? (
              <img src={mediaUrl(frame.image_url)} alt={frame.description} />
            ) : <div className="skel" style={{ position: "absolute", inset: 0 }} />}
            <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="scene-boxes" aria-hidden="true">
              {boxes.map((d, i) => (
                <g key={d.entity_id || i} className={d.obj_class}>
                  <rect x={d.bbox[0]} y={d.bbox[1]} width={d.bbox[2]} height={d.bbox[3]} strokeWidth={busy ? 1.2 : 1.8} />
                  {!busy && <text x={d.bbox[0]} y={d.bbox[1] - 3}>{(run.entities.find((e) => e.entity_id === d.entity_id)?.label || d.obj_class).replace(/^(\w+) /, "$1 ")}</text>}
                </g>
              ))}
            </svg>
            <span className="scene-clock">{mmss(t)} / {mmss(duration)}</span>
          </div>
          <div className="controls">
            <button className="icon-btn" onClick={() => { seek(0); setPlaying(false); }} aria-label="Back to start"><IconBack /></button>
            <button className="btn" onClick={() => { if (t >= duration - 0.05) seek(0); setPlaying((p) => !p); }}>
              {playing ? <><IconPause size={16} /> Pause</> : <><IconPlay size={16} /> {t >= duration - 0.05 ? "Play again" : "Play"}</>}
            </button>
            <div className="speed" role="group" aria-label="Speed">
              {[1, 2, 4].map((s) => <button key={s} className={prefs.speed === s ? "on" : ""} onClick={() => setPref("speed", s)}>{s}x</button>)}
            </div>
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
          {clip === null && (
            <p className="small muted" style={{ marginTop: 10 }}>The original clip is not stored on this device, so the replay steps through the analysed frames.
              Upload it again from this browser to replay the full video.</p>
          )}
        </div>

        <div style={{ display: "grid", gap: 16, alignContent: "start" }}>
          <SceneMap run={run} t={t} onSeek={seek} />
          <div className="frame-card">
            <div className="clock">{mmss(t)} <span className="small muted" style={{ fontFamily: "var(--text)" }}>into the clip, {frame?.ts?.slice(11, 19)} on the clock</span></div>
            <p className="desc" style={{ fontSize: 18 }}>{frame?.description}</p>
            <DetChips dets={frame?.detections || []} />
            <div className="tele">
              <div><span className="num word" style={{ fontSize: 16 }}>{droneNow ? droneNow.log_text.replace(/^The drone /, "").replace(/\.$/, "") : "held its view"}</span><span className="small muted">Drone</span></div>
              <div><span className="num word" style={{ fontSize: 16 }}>{sc.view.tilt.split(":")[0]}</span><span className="small muted">Camera</span></div>
              <div><span className="num">{(sc.frames[k]?.scale || 1).toFixed(2)}×</span><span className="small muted">Ground per pixel vs start</span></div>
              <div><span className="num">{sc.frames[k]?.segment + 1} / {sc.view.views}</span><span className="small muted">View</span></div>
            </div>
          </div>
        </div>
      </div>

      <div className="scene-below">
        <section>
          <h2 className="d-4" style={{ margin: "0 0 8px" }}>Agent log</h2>
          {past.length === 0 ? <p className="muted small">Nothing yet. The log fills as the video plays.</p> : (
            <ul className="log">
              {past.map((e) => (
                <li key={e.event_id} className={e.kind === "DRONE" ? "held" : undefined}>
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
      {toasts}
    </div>
  );
}
