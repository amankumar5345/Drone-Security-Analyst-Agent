/* Live analysis: a video file, a camera or a shared screen, analysed while it plays.
   Boxes are drawn on every object the detector finds; the agent's log and alerts appear at the
   moment they happen; every few seconds the vision model says what it sees. Stopping saves the
   session as a run, so Replay, Overview, Alerts and Ask all work on it.

   Replay embeds it too (props clip, defaults, embedded): the stored clip is analysed again live,
   with the areas and start time of the saved run, and kept as a new run only if asked. */
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { API, api, useData } from "../../lib/data";
import { sevColor } from "../../lib/format";
import { loadYolo, watchList } from "../../lib/yoloDetector";
import { runEngine } from "../../lib/liveEngine";
import { boxesAt } from "../../lib/liveTrace";
import { saveVideo } from "../../lib/videoStore";
import AreaEditor from "../../components/AreaEditor";
import UploadAnalyze from "./UploadAnalyze";
import { Sev } from "../../components/ui";

const COLOR = { person: "#ec5528", vehicle: "#e2b93b", animal: "#4fb286", object: "#6aa7e8" };
const mmss = (s) => `${Math.floor(Math.max(0, s) / 60)}:${String(Math.floor(Math.max(0, s) % 60)).padStart(2, "0")}`;
const nowHHMM = () => new Date().toTimeString().slice(0, 5);
const SOURCES = [
  ["file", "Video file", "The whole clip analysed, about a frame a second, with the vision model on events"],
  ["camera", "Camera", "A webcam, phone camera or capture card"],
  ["screen", "Screen or window", "Share the drone app’s live view or a stream playing in a tab"],
];
const KIND = { DRONE: "Drone", ARRIVALS: "Arrived", FIRST_SEEN: "Arrived", EXITED: "Left", DWELL: "Stayed", MOVED: "Moving",
  SCENE: "Vision", SEEN: "Vision", VISION: "Vision", SUMMARY: "Scene", HELD_BACK: "Held back" };
// a file's date is when it was saved on this computer: for a clip downloaded or copied just now that
// says nothing about when it was filmed, so the recording time is left unknown (no after-hours alerts)
const recordedAt = (f) => (f?.lastModified && Date.now() - f.lastModified > 6 * 3600 * 1000
  ? new Date(f.lastModified).toTimeString().slice(0, 5) : "");

function still(video) {
  const c = document.createElement("canvas");
  c.width = 640; c.height = Math.round(640 * (video.videoHeight / video.videoWidth));
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.8);
}

export default function LiveAnalyze({ clip = null, defaults = null, embedded = false }) {
  const { health } = useData();
  const online = health.state === "online";
  const vision = !!health.data?.vision;
  const [source, setSource] = useState("file");
  const [watch, setWatch] = useState(0);                // how many names the watch-list detector knows
  useEffect(() => { watchList().then((m) => setWatch(m ? m.names.length - (m.ignore?.length || 0) : 0)); }, []);
  const [file, setFile] = useState(clip);
  const [stream, setStream] = useState(null);
  const [preview, setPreview] = useState(null);         // still image for drawing areas on a live source
  const [areas, setAreas] = useState(defaults?.areas || []);
  const [opts, setOpts] = useState({ detector: "both", start: defaults?.start || "", vision: true });
  const [phase, setPhase] = useState("setup");          // setup | running | stopped (embedded) | saving | done
  const [err, setErr] = useState(null);
  const [result, setResult] = useState(null);

  const show = useRef(null), lead = useRef(null), canvas = useRef(null);
  const session = useRef(null);
  const passes = useRef([]);
  const vis = useRef(null);                             // latest vision result {t, seen}
  const [feed, setFeed] = useState({ events: [], alerts: {} });
  const pending = useRef([]);                           // agent results waiting for the visible video
  const [now, setNow] = useState({ t: 0, rate: null, counts: {}, sent: 0, status: null });
  const [visionView, setVisionView] = useState(null);
  const [aspect, setAspect] = useState(16 / 9);          // the overlay must have the video's exact shape
  const fit = (e) => { const v = e.currentTarget; if (v.videoWidth) setAspect(v.videoWidth / v.videoHeight); };
  const stopEngine = useRef(null);
  // seconds per detector pass, measured: the hidden copy must stay further ahead than one pass, and a
  // box may be drawn from a pass up to about one pass away (slow computers get a longer lead)
  const perPass = useRef(1);
  const lead_s = () => Math.min(6, Math.max(0.8, perPass.current * 2.2));
  const settle = useRef(null);
  const starting = useRef(false);
  const t0 = useRef(0);

  useEffect(() => () => {
    stopEngine.current?.(); stream?.getTracks().forEach((t) => t.stop());
    // leaving mid-session (e.g. switching Replay back): close it so it doesn't hold a server slot
    if (session.current && !session.current.closed) {
      fetch(`${API}/api/live/${session.current.session_id}/finish?save=false`, { method: "POST", keepalive: true }).catch(() => {});
    }
  }, []); // eslint-disable-line
  const fromRun = file && file === clip;               // the saved run's own clip: keep its areas and start time
  useEffect(() => { setAreas(fromRun ? defaults?.areas || [] : []); setPreview(null); }, [file, source]); // eslint-disable-line
  // a camera file's timestamp is usually close to when it was recorded: use it as the clip's clock time
  useEffect(() => {
    if (fromRun) setOpts((o) => ({ ...o, start: defaults?.start || "" }));
    else if (file) setOpts((o) => ({ ...o, start: recordedAt(file) }));
  }, [file]); // eslint-disable-line
  const fileUrl = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => { if (fileUrl) URL.revokeObjectURL(fileUrl); }, [fileUrl]);
  const fileName = (file?.name || defaults?.name || "Video").replace(/\.[^.]+$/, "");

  const openStream = async (kind) => {
    setErr(null);
    try {
      const s = kind === "camera"
        ? await navigator.mediaDevices.getUserMedia({ video: { width: { ideal: 1280 } }, audio: false })
        : await navigator.mediaDevices.getDisplayMedia({ video: { frameRate: 15 }, audio: false });
      stream?.getTracks().forEach((t) => t.stop());
      setStream(s);
      const v = document.createElement("video");
      v.srcObject = s; v.muted = true; await v.play();
      await new Promise((r) => setTimeout(r, 400));
      setPreview(still(v));
      v.pause();
    } catch {
      setErr(kind === "camera" ? "The camera could not be opened. Allow camera access in your browser and try again." :
        "Screen sharing was cancelled or is not available in this browser.");
    }
  };

  const reveal = (t) => {                               // show agent results once the video reaches their moment
    const ready = pending.current.filter((p) => p.t <= t + 0.05);
    if (!ready.length) return;
    pending.current = pending.current.filter((p) => p.t > t + 0.05);
    setFeed((f) => {
      const alerts = { ...f.alerts };
      for (const r of ready) for (const a of r.alerts || []) alerts[a.alert_id] = { ...a, at: r.t };
      const events = [...ready.flatMap((r) => (r.events || []).map((e) => ({ ...e, at: r.t }))).reverse(), ...f.events].slice(0, 200);
      return { events, alerts };
    });
    for (const r of ready) if (r.seen) { vis.current = { t: r.t, seen: r.seen }; setVisionView({ t: r.t, ...r.seen }); }
  };

  const start = async () => {
    if (starting.current) return;                    // one session per press, even on a double click
    starting.current = true;
    try { await begin(); } finally { starting.current = false; }
  };

  const begin = async () => {
    setErr(null);
    const v = show.current;
    if (source === "file" && !file) return setErr("Choose a video file first.");
    if (source !== "file" && !stream) return setErr("Open the camera or share a screen first.");
    let det, extra = null;
    try {
      const status = (m) => setNow((n) => ({ ...n, status: m }));
      det = await loadYolo(status, opts.detector === "both" ? "yolo-visdrone" : opts.detector);
      if (opts.detector === "both") extra = await loadYolo(status, (await watchList()) ? "yolo-world" : "yolo-coco");
    } catch { return setErr("The detector could not load. Check your connection and try again."); }
    const w = v.videoWidth || 1280, h = v.videoHeight || 720;
    let s;
    try {
      s = await api("/api/live/sessions", { method: "POST", body: {
        name: source === "file" ? fileName : source === "camera" ? "Live camera" : "Shared screen",
        source, detector: opts.detector === "yolo-coco" ? "yolo-coco" : "yolo-visdrone", start: source === "file" ? opts.start || null : nowHHMM(),
        width: 512, height: Math.round(512 * (h / w)), areas } });
    } catch (e) { return setErr(e.message); }
    session.current = s;
    passes.current = []; pending.current = []; vis.current = null;
    setFeed({ events: [], alerts: {} }); setVisionView(null);
    setPhase("running");
    t0.current = performance.now();
    if (source === "file") {
      v.currentTime = 0; lead.current.currentTime = lead_s();
      await Promise.all([v.play(), lead.current.play()]).catch(() => {});
    }
    const isFile = source === "file";
    let sent = 0;
    const eng = runEngine({
      session: s.session_id, det, extra, source,
      read: () => (isFile ? lead.current : show.current),
      clock: () => (isFile ? lead.current.currentTime : (performance.now() - t0.current) / 1000),
      paused: () => isFile && lead.current.paused && !lead.current.ended && show.current.paused,
      visionOn: () => s.vision && opts.vision,
      visionEvery: Math.max(6, Math.ceil(60 / Math.max(1, s.vision_per_minute)) + 1),
      onPass: (p) => {
        passes.current = [...passes.current.filter((x) => x.t > p.t - 4 - 2 * perPass.current), { t: p.t, boxes: p.boxes }];
        if (p.rate) perPass.current = 1 / p.rate;
        const counts = {};
        for (const b of p.boxes) counts[b.label] = (counts[b.label] || 0) + 1;
        setNow((n) => ({ ...n, rate: p.rate, counts, status: null }));
      },
      onAgent: (r) => { sent += 1; setNow((n) => ({ ...n, sent })); pending.current.push(r); if (!isFile) reveal(Infinity); },
      onVision: (r) => {
        if (r.error) { setNow((n) => ({ ...n, visionNote: `Vision model: ${r.error}` })); return; }
        pending.current.push({ t: r.t, events: r.events, alerts: r.alerts, seen: r.seen });
        setNow((n) => ({ ...n, visionNote: null }));
        if (!isFile) reveal(Infinity);
      },
      onStatus: (m) => setNow((n) => ({ ...n, status: m })),
    });
    stopEngine.current = eng;
    settle.current = eng.settle;
  };

  const stop = async () => {
    stopEngine.current?.(); stopEngine.current = null;
    show.current?.pause(); lead.current?.pause();
    if (!session.current) return;
    if (embedded) { setPhase("stopped"); return; }      // Replay: ask whether to keep it
    await finish(true);
  };

  const finish = async (save) => {
    setPhase("saving");
    await new Promise((r) => setTimeout(r, 600));       // let the last frames reach the agent
    if (save && settle.current) {                      // and the vision model's last answer
      setNow((n) => ({ ...n, status: "Waiting for the vision model’s last answer" }));
      await settle.current();
      setNow((n) => ({ ...n, status: null }));
    }
    try {
      const r = await api(`/api/live/${session.current.session_id}/finish${save ? "" : "?save=false"}`, { method: "POST" });
      session.current.closed = true;
      if (r.run_id && source === "file") await saveVideo(r.run_id, file);
      if (r.run_id) window.dispatchEvent(new Event("vigil:runs"));
      if (!save) { setPhase("setup"); return; }
      setResult(r);
      setPhase("done");
    } catch (e) {
      session.current.closed = true;                   // expired on the server: nothing left to close
      setErr(e.message); setPhase(save ? "done" : "setup");
    }
    stream?.getTracks().forEach((t) => t.stop());
  };

  // draw loop: boxes, trails and the vision model's boxes on the visible video
  useEffect(() => {
    if (phase !== "running") return undefined;
    let raf;
    const isFile = source === "file";
    const draw = () => {
      const v = show.current, c = canvas.current;
      if (v && c) {
        const t = isFile ? v.currentTime : (performance.now() - t0.current) / 1000;
        if (isFile && !v.paused && Math.abs(lead.current.currentTime - (v.currentTime + lead_s())) > 0.4 + perPass.current) lead.current.currentTime = v.currentTime + lead_s();
        reveal(isFile ? t : Infinity);
        setNow((n) => (Math.abs(n.t - t) > 0.2 ? { ...n, t } : n));
        const W = c.clientWidth, H = c.clientHeight, dpr = window.devicePixelRatio || 1;
        if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
        const g = c.getContext("2d");
        g.setTransform(dpr, 0, 0, dpr, 0, 0);
        g.clearRect(0, 0, W, H);
        const boxes = isFile ? boxesAt(passes.current, t, Math.max(0.9, perPass.current * 1.3)) : (passes.current[passes.current.length - 1]?.boxes || []);
        const many = boxes.length > 18;
        g.font = "600 11px Schibsted Grotesk, system-ui, sans-serif";
        for (const b of boxes) {
          g.strokeStyle = COLOR[b.group]; g.lineWidth = many ? 1.3 : 2;
          g.strokeRect(b.x * W, b.y * H, b.w * W, b.h * H);
          if (!many) {
            const txt = `${b.label} ${Math.round(b.score * 100)}%`;
            const tw = g.measureText(txt).width + 8;
            g.fillStyle = COLOR[b.group]; g.fillRect(b.x * W, b.y * H - 15, tw, 15);
            g.fillStyle = "#14202a"; g.fillText(txt, b.x * W + 4, b.y * H - 4);
          }
        }
        const vv = vis.current;
        if (vv && t - vv.t < 3.5 && t >= vv.t - 0.1) {
          g.setLineDash([6, 4]); g.lineWidth = 2; g.strokeStyle = "#ffffff";
          for (const o of [...(vv.seen.events || []), ...(vv.seen.objects || [])]) {
            if (!o.box) continue;
            const [x, y, w, h] = o.box;
            g.strokeRect(x * W, y * H, w * W, h * H);
            const txt = o.type ? o.type.replace("_", " ") : o.label;
            g.fillStyle = "rgba(0,0,0,.65)"; g.fillRect(x * W, (y + h) * H, g.measureText(txt).width + 8, 15);
            g.fillStyle = "#fff"; g.fillText(txt, x * W + 4, (y + h) * H + 11);
          }
          g.setLineDash([]);
        }
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [phase, source]); // eslint-disable-line

  const alerts = Object.values(feed.alerts).sort((a, b) => b.at - a.at);
  const counts = Object.entries(now.counts).sort((a, b) => b[1] - a[1]);

  const picker = (
    <div className="source-pick" role="radiogroup" aria-label="What to analyse">
      {SOURCES.map(([k, t, d]) => (
        <button key={k} role="radio" aria-checked={source === k} className={source === k ? "on" : ""} onClick={() => setSource(k)}>
          <b>{t}</b><span className="small muted">{d}</span>
        </button>
      ))}
    </div>
  );
  // a video file is analysed as a whole (UploadAnalyze); camera and screen are analysed as they play
  if (!embedded && source === "file") {
    return <div><div style={{ marginBottom: 14 }}>{picker}</div><UploadAnalyze /></div>;
  }

  return (
    <div>
      {phase === "setup" && (
        <section className="panel panel-pad" data-tour={embedded ? undefined : "video"} style={{ display: "grid", gap: 18, marginBottom: 28 }}>
          {embedded && (
            <p style={{ margin: 0 }}>{clip
              ? "Play this clip again with the agent analysing it live: boxes on every object, the vision model looking every few seconds, and the log and alerts appearing as they happen. The areas and start time from the saved run are filled in; change them if you like."
              : "The original clip isn’t stored in this browser. Choose the same file to watch it analysed live."}</p>
          )}
          {!embedded && picker}
          {source === "file" && embedded && clip ? null : source === "file" ? (
            <label className="drop" onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}>
              <input type="file" accept="video/*" onChange={(e) => setFile(e.target.files?.[0] || null)} />
              <span className="d-4">{file ? file.name : "Drop a video here, or choose one"}</span>
              <span className="small muted">{file ? `${(file.size / 1e6).toFixed(1)} MB. It stays in your browser; only small frames go to the agent.` : "MP4, MOV or WebM. Any length: it is analysed as it plays."}</span>
            </label>
          ) : (
            <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
              <button className="btn" onClick={() => openStream(source)}>{stream ? "Choose again" : source === "camera" ? "Open the camera" : "Choose a screen or window"}</button>
              <span className="small muted">{stream ? "Connected. Draw areas on the still below if you like, then start." :
                source === "screen" ? "Tip: mirror the drone controller to this computer (or open its live stream in another tab) and share that window." :
                  "Your browser will ask for permission."}</span>
            </div>
          )}
          {(file || preview) && <AreaEditor file={source === "file" ? file : null} image={source === "file" ? null : preview} areas={areas} setAreas={setAreas} />}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 12 }}>
            <label className="field"><span>Detector</span>
              <select className="select" value={opts.detector} onChange={(e) => setOpts({ ...opts, detector: e.target.value })}>
                <option value="both">{watch ? `Both: drone-trained for people and vehicles, plus the watch list (${watch} things by name; slower)` : "Both: drone-trained for people and vehicles, plus 80 everyday object types (slower)"}</option>
                <option value="yolo-visdrone">Drone view only: small people and vehicles from above (fastest)</option>
                <option value="yolo-coco">Everyday objects only: 80 types, for ground-level footage</option>
              </select>
            </label>
            <label className="field"><span>Vision model</span>
              <select className="select" value={opts.vision ? "on" : "off"} onChange={(e) => setOpts({ ...opts, vision: e.target.value === "on" })} disabled={!vision}>
                <option value="on">{vision ? "On: describe the scene and spot anything" : "Not configured on this server"}</option>
                <option value="off">Off</option>
              </select>
            </label>
            {source === "file" && (
              <div className="field"><span>When it was recorded (for after-hours alerts)</span>
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <input className="input" type="time" value={opts.start} aria-label="Recording start time"
                    onChange={(e) => setOpts({ ...opts, start: e.target.value })} style={{ flex: 1 }} />
                  <label className="small" style={{ display: "inline-flex", gap: 6, alignItems: "center", whiteSpace: "nowrap" }}>
                    <input type="checkbox" checked={!opts.start} onChange={(e) => setOpts({ ...opts, start: e.target.checked ? "" : "12:00" })} /> Not known
                  </label>
                </div>
              </div>
            )}
          </div>
          {!vision && online && (
            <p className="small muted" style={{ margin: 0 }}>The detector, tracking and every rule below work without it. To let the agent also recognise anything else it sees (fire, smoke, a fall, a fight, tools, debris),
              add a free Gemini key on the server: <code>GEMINI_API_KEY</code> and <code>GEMINI_MODEL</code> (a Flash model id from AI Studio).</p>
          )}
          {err && <p style={{ color: "var(--heat-high)", margin: 0 }}>{err}</p>}
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <button className="btn" onClick={start} disabled={!online || (source === "file" ? !file : !stream)}>{embedded ? "Play live" : "Start live analysis"}</button>
            {!online && <span className="small muted">Waiting for the agent server to wake up.</span>}
            {now.status && <span className="small muted">{now.status}</span>}
          </div>
        </section>
      )}

      <div className="live-grid" style={{ display: phase === "setup" ? "none" : undefined }}>
        <div>
          <div className="scene-media live-media" style={{ aspectRatio: aspect }}>
            {source === "file" ? (
              <>
                <video ref={show} src={fileUrl || undefined} muted playsInline onLoadedMetadata={fit} onEnded={() => phase === "running" && stop()} />
                <video ref={lead} src={fileUrl || undefined} muted playsInline style={{ display: "none" }} aria-hidden="true" />
              </>
            ) : (
              <video ref={(el) => { show.current = el; if (el && stream && el.srcObject !== stream) { el.srcObject = stream; el.play().catch(() => {}); } }}
                muted playsInline onLoadedMetadata={fit} />
            )}
            <canvas ref={canvas} className="scene-boxes" aria-hidden="true" />
            {phase === "running" && <span className="trace-status"><span className="live-dot on" /> Live {mmss(now.t)}{now.rate ? `, ${now.rate.toFixed(1)} detector passes a second` : ""}</span>}
          </div>
          <div className="controls">
            {phase === "running" && <button className="btn" onClick={stop}>{embedded ? "Stop" : "Stop and save"}</button>}
            {phase === "saving" && <span className="muted">{now.status || "Closing the session"}</span>}
            {phase === "running" && <span className="small muted">{now.sent} frames sent to the agent{now.status ? `. ${now.status}` : ""}</span>}
          </div>
          {phase === "running" && (
            <p className="small muted" style={{ margin: "6px 0 0" }}>
              {source === "file" ? "Boxes are traced on a copy of the video playing just ahead, so they stay on their objects." :
                "Live sources can’t be read ahead, so boxes trail the picture by one detector pass."}
              {" "}Coloured boxes come from the detector; white dashed boxes are what the vision model pointed out.</p>
          )}
          {visionView && (
            <motion.div key={visionView.t} initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="vision-card">
              <p className="label" style={{ margin: "0 0 4px" }}>The vision model sees, at {mmss(visionView.t)}</p>
              <p style={{ margin: "0 0 6px", fontSize: 16 }}>{visionView.scene}</p>
              {visionView.objects?.length > 0 && <p className="small muted" style={{ margin: 0 }}>{visionView.objects.map((o) => o.label).join(", ")}</p>}
            </motion.div>
          )}
          {now.visionNote && <p className="small muted">{now.visionNote}</p>}
        </div>
        <aside className="live-side">
          {phase === "stopped" && (
            <div className="panel panel-pad" style={{ marginBottom: 14 }}>
              <h2 className="d-4" style={{ margin: "0 0 6px" }}>Live analysis stopped</h2>
              <p style={{ margin: "0 0 10px" }}>Keep this pass as a new run, with its own log, alerts and what the vision model saw, or let it go. The saved run you came from stays as it is.</p>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button className="btn small" onClick={() => finish(true)}>Save as a new run</button>
                <button className="btn small ghost" onClick={() => finish(false)}>Discard</button>
              </div>
            </div>
          )}
          {phase === "done" && result && (
            <div className="panel panel-pad" style={{ marginBottom: 14 }}>
              <h2 className="d-4" style={{ margin: "0 0 6px" }}>Saved</h2>
              {result.run_id ? (<>
                <p style={{ margin: "0 0 10px" }}>{result.one_sentence}</p>
                <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                  <Link className="btn small" to={`/console/replay?run=${result.run_id}`}>Replay with the map</Link>
                  <Link className="btn small ghost" to={`/console/alerts?run=${result.run_id}`}>Alerts</Link>
                  <Link className="btn small ghost" to={`/console/ask?run=${result.run_id}`}>Ask about it</Link>
                  <button className="btn small ghost" onClick={() => { setPhase("setup"); setResult(null); }}>Analyse another</button>
                </div>
              </>) : <p className="muted">Nothing was analysed. <button className="link-btn" onClick={() => setPhase("setup")}>Try again</button></p>}
            </div>
          )}
          <p className="label" style={{ margin: "0 0 6px" }}>In view now</p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 16, minHeight: 28 }}>
            {counts.length ? counts.map(([k, n]) => <span key={k} className="chip"><b>{n}</b>&nbsp;{k}</span>) : <span className="small muted">Nothing detected yet</span>}
          </div>
          <p className="label" style={{ margin: "0 0 6px" }}>Alerts</p>
          <div style={{ marginBottom: 16 }}>
            <AnimatePresence initial={false}>
              {alerts.length === 0 ? <p className="small muted" style={{ margin: 0 }}>None so far.</p> : alerts.map((a) => (
                <motion.div key={a.alert_id} layout initial={{ opacity: 0, x: 8 }} animate={{ opacity: 1, x: 0 }} className="alert-row" style={{ "--c": sevColor(a.severity) }}>
                  <span className="bar" /><span><span className="t">{a.text}</span>
                    <span className="small muted" style={{ display: "block", marginTop: 2 }}><Sev s={a.severity} /> {a.rationale}</span></span>
                </motion.div>
              ))}
            </AnimatePresence>
          </div>
          <p className="label" style={{ margin: "0 0 6px" }}>Agent log</p>
          <ul className="log live-log">
            {feed.events.length === 0 ? <li className="small muted" style={{ display: "block" }}>The log fills in as things happen.</li> : feed.events.map((e) => (
              <li key={e.event_id} className={["SCENE", "SEEN", "VISION"].includes(e.kind) ? "unusual" : e.kind === "SUMMARY" ? "summary" : e.kind === "DRONE" ? "held" : undefined}>
                <span className="t">{mmss(e.at)}</span><span><span className="small muted">{KIND[e.kind] || e.kind}. </span>{e.log_text}</span>
              </li>
            ))}
          </ul>
        </aside>
      </div>
    </div>
  );
}
