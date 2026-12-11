/* The "Video file" option: the whole clip is analysed, not played.

   1. In the browser: sample the clip at about one frame a second (up to 180 frames), and on each frame run
      the drone-trained detector in its accurate mode (960 px with 2x2 tiles) plus the watch list, read
      vehicle colours, estimate how the drone moved and how bright the picture is.
   2. Upload: small frames (640 px JPEGs), boxes and motion go to POST /api/video/jobs.
   3. On the server (agent/video.py): the footage engine tracks every object and applies the footage rules
      frame by frame; the vision model is asked only when something changes (a new object, an object
      changing area, or every 10 s), at most a set number of times per video, with answers cached.
   4. The report: what was processed, what was found, what the vision model was asked, and the run, which
      opens in Replay, Alerts and Ask; the clip is kept in this browser for replay. */
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, useData } from "../../lib/data";
import { sevColor } from "../../lib/format";
import { detectYolo, loadYolo, vehicleFloor, watchList } from "../../lib/yoloDetector";
import { mergeBoth } from "../../lib/liveEngine";
import { estimateMotion } from "../../lib/motion";
import { openVideo, vehicleColour } from "../../lib/videoAnalyze";
import { saveVideo } from "../../lib/videoStore";
import AreaEditor from "../../components/AreaEditor";
import { Sev } from "../../components/ui";

const MAX_FRAMES = 180, SEND_W = 640, DETECT_MAX = 1920;
const VEHICLES = new Set(["car", "truck", "bus", "motorcycle", "bicycle", "van", "tricycle"]);
const recordedAt = (f) => (f?.lastModified && Date.now() - f.lastModified > 6 * 3600 * 1000
  ? new Date(f.lastModified).toTimeString().slice(0, 5) : "");
const mmss = (s) => `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}`;

function seek(video, t) {
  return new Promise((resolve, reject) => {
    const done = () => { video.removeEventListener("seeked", done); resolve(); };
    video.addEventListener("seeked", done);
    video.addEventListener("error", () => reject(new Error("The video stopped decoding.")), { once: true });
    video.currentTime = Math.min(t, Math.max(0, video.duration - 0.05));
  });
}

function canvasOf(src, w, h) {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  c.getContext("2d", { willReadFrequently: true }).drawImage(src, 0, 0, w, h);
  return c;
}

function quality(canvas) {
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  let s = 0, s2 = 0, n = 0;
  for (let i = 0; i < data.length; i += 16) {
    const y = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    s += y; s2 += y * y; n++;
  }
  const mean = s / n;
  return { brightness: Math.round(mean), contrast: Math.round(Math.sqrt(Math.max(0, s2 / n - mean * mean))) };
}

const STAGE = { queued: "Waiting for the server", analysing: "Tracking objects and applying the rules", vision: "Asking the vision model", done: "Done" };

export default function UploadAnalyze() {
  const { health } = useData();
  const online = health.state === "online";
  const visionOn = !!health.data?.vision;
  const [file, setFile] = useState(null);
  const [areas, setAreas] = useState([]);
  const [opts, setOpts] = useState({ detector: "both", fps: 1, start: "", vision: true, visionMax: 40 });
  const [watch, setWatch] = useState(0);
  const [phase, setPhase] = useState("setup");          // setup | reading | uploading | server | done
  const [prog, setProg] = useState({ k: 0, n: 0, eta: null, note: null });
  const [job, setJob] = useState(null);
  const [err, setErr] = useState(null);
  const cancel = useRef(false);

  useEffect(() => { watchList().then((m) => setWatch(m ? m.names.length - (m.ignore?.length || 0) : 0)); }, []);
  useEffect(() => { setAreas([]); if (file) setOpts((o) => ({ ...o, start: recordedAt(file) })); }, [file]);

  const run = async () => {
    setErr(null); cancel.current = false;
    let clip;
    try { clip = await openVideo(file); } catch (e) { return setErr(e.message); }
    const fps = Math.min(opts.fps, MAX_FRAMES / clip.duration);
    const n = Math.max(1, Math.floor(clip.duration * fps));
    const note = fps < opts.fps ? `The clip is long, so it is sampled every ${(1 / fps).toFixed(1)} s to stay within ${MAX_FRAMES} frames.` : null;
    setPhase("reading"); setProg({ k: 0, n, eta: null, note, status: "Loading the detectors" });
    let det, extra = null;
    try {
      const status = (m) => setProg((p) => ({ ...p, status: m }));
      det = await loadYolo(status, "yolo-visdrone");
      if (opts.detector === "both") extra = await loadYolo(status, (await watchList()) ? "yolo-world" : "yolo-coco");
    } catch { setPhase("setup"); return setErr("The detectors could not load. Check your connection and try again."); }

    const frames = [];
    let prevThumb = null;
    const t0 = performance.now();
    for (let k = 0; k < n; k++) {
      if (cancel.current) { setPhase("setup"); URL.revokeObjectURL(clip.url); return; }
      const t = Math.min(clip.duration - 0.05, k / fps);
      await seek(clip.video, t);
      const fsc = Math.min(1, DETECT_MAX / clip.width);
      const full = canvasOf(clip.video, Math.round(clip.width * fsc), Math.round(clip.height * fsc));
      // the drone-trained model in its accurate mode (960 px, 2x2 tiles), then the watch list
      let raw = await detectYolo(det, full, { mode: "thorough", size: det.meta.imgsz || 960 });
      if (extra) raw = mergeBoth(raw, await detectYolo(extra, full, { size: extra.meta.live_imgsz || 640, mode: "fast" }), extra.meta.class_of);
      raw = vehicleFloor(raw, extra?.meta.class_of);      // vehicles only at 50% or more
      const thumb = canvasOf(full, SEND_W, Math.round(full.height * (SEND_W / full.width)));
      const s = SEND_W / full.width;
      const camera = prevThumb ? estimateMotion(prevThumb, thumb, SEND_W) : null;
      prevThumb = thumb;
      frames.push({
        t_s: +t.toFixed(2), camera, quality: quality(thumb), image: thumb.toDataURL("image/jpeg", 0.72),
        detections: raw.map((d) => ({ class: d.class, score: d.score, bbox: d.bbox.map((v) => Math.round(v * s)),
          ...(VEHICLES.has(d.class) ? { color: vehicleColour(full, d.bbox) } : {}) })),
      });
      const per = (performance.now() - t0) / (k + 1);
      setProg((p) => ({ ...p, k: k + 1, eta: Math.round((per * (n - k - 1)) / 1000), status: null,
        found: (p.found || 0) + raw.length }));
    }
    URL.revokeObjectURL(clip.url);

    setPhase("uploading");
    let j;
    try {
      j = await api("/api/video/jobs", { method: "POST", timeout: 240000, body: {
        name: file.name.replace(/\.[^.]+$/, ""), detector: "yolo-visdrone", start: opts.start || null,
        interval_s: +(1 / fps).toFixed(2), areas, frames, vision: opts.vision && visionOn, vision_max: opts.visionMax } });
    } catch (e) { setPhase("setup"); return setErr(e.status === 413 ? "The upload is too large. Try a shorter clip or a lower frame rate." : e.message); }
    setPhase("server"); setJob({ ...j, status: "queued", stage: "queued" });
    // follow the server's progress
    for (;;) {
      await new Promise((r) => setTimeout(r, 1500));
      let st;
      try { st = await api(`/api/video/jobs/${j.job_id}`); } catch (e) { if (e.status === 404) { setPhase("setup"); return setErr("The server restarted and lost this job. Please run it again."); } continue; }
      setJob({ ...j, ...st });
      if (st.status === "done") {
        await saveVideo(j.run_id, file);
        window.dispatchEvent(new Event("vigil:runs"));
        setPhase("done");
        return;
      }
      if (st.status === "error") { setPhase("setup"); return setErr(`The analysis failed: ${st.error}`); }
    }
  };

  const r = job?.report;
  return (
    <div>
      {phase === "setup" && (
        <section className="panel panel-pad" data-tour="video" style={{ display: "grid", gap: 18, marginBottom: 28 }}>
          <p style={{ margin: 0 }}>The whole clip is analysed, about one frame a second: every frame goes through the accurate detectors, the agent
            tracks each object and applies the footage rules, and the vision model looks only when something changes. Then the run opens in Replay, Alerts and Ask.</p>
          <label className="drop" onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}>
            <input type="file" accept="video/*" onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <span className="d-4">{file ? file.name : "Drop a video here, or choose one"}</span>
            <span className="small muted">{file ? `${(file.size / 1e6).toFixed(1)} MB. It stays in your browser; only small frames go to the agent.` : "MP4, MOV or WebM. 20 to 60 seconds works best; up to 180 frames are analysed."}</span>
          </label>
          {file && <AreaEditor file={file} areas={areas} setAreas={setAreas} />}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 12 }}>
            <label className="field"><span>Detector</span>
              <select className="select" value={opts.detector} onChange={(e) => setOpts({ ...opts, detector: e.target.value })}>
                <option value="both">{watch ? `People and vehicles, plus the watch list (${watch} things)` : "People and vehicles, plus 80 everyday object types"}</option>
                <option value="drone">People and vehicles only (faster)</option>
              </select>
            </label>
            <label className="field"><span>Frames per second analysed</span>
              <select className="select" value={opts.fps} onChange={(e) => setOpts({ ...opts, fps: +e.target.value })}>
                <option value={0.5}>0.5 (one every 2 s, faster)</option>
                <option value={1}>1 (recommended)</option>
                <option value={2}>2 (more detail, slower)</option>
              </select>
            </label>
            <label className="field"><span>Vision model</span>
              <select className="select" value={opts.vision && visionOn ? String(opts.visionMax) : "off"} disabled={!visionOn}
                onChange={(e) => setOpts({ ...opts, vision: e.target.value !== "off", visionMax: e.target.value === "off" ? opts.visionMax : +e.target.value })}>
                {visionOn ? <>
                  <option value="40">On, on events, up to 40 looks</option>
                  <option value="15">On, on events, up to 15 looks</option>
                  <option value="off">Off</option>
                </> : <option value="off">Not configured on this server</option>}
              </select>
            </label>
            <div className="field"><span>When it was recorded (for after-hours alerts)</span>
              <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                <input className="input" type="time" value={opts.start} aria-label="Recording start time"
                  onChange={(e) => setOpts({ ...opts, start: e.target.value })} style={{ flex: 1 }} />
                <label className="small" style={{ display: "inline-flex", gap: 6, alignItems: "center", whiteSpace: "nowrap" }}>
                  <input type="checkbox" checked={!opts.start} onChange={(e) => setOpts({ ...opts, start: e.target.checked ? "" : "12:00" })} /> Not known
                </label>
              </div>
            </div>
          </div>
          {err && <p style={{ color: "var(--heat-high)", margin: 0 }}>{err}</p>}
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <button className="btn" onClick={run} disabled={!online || !file}>Analyse the video</button>
            {!online && <span className="small muted">Waiting for the agent server to wake up.</span>}
          </div>
        </section>
      )}

      {(phase === "reading" || phase === "uploading" || phase === "server") && (
        <section className="panel panel-pad" style={{ display: "grid", gap: 12, marginBottom: 28 }} aria-live="polite">
          <h2 className="d-4" style={{ margin: 0 }}>Analysing {file?.name}</h2>
          <ol className="steps-list">
            <li className={phase === "reading" ? "on" : "done"}>
              <b>Detect objects in each frame</b>
              <span className="small muted">{phase === "reading"
                ? (prog.status || `Frame ${prog.k} of ${prog.n}${prog.eta != null ? `, about ${mmss(prog.eta)} left` : ""}. ${prog.found || 0} objects so far.`)
                : `${prog.n} frames, ${prog.found || 0} objects.`}</span>
            </li>
            <li className={phase === "uploading" ? "on" : phase === "server" ? "done" : ""}><b>Upload frames and boxes</b>
              <span className="small muted">Small 640 px frames only; the clip stays here.</span></li>
            <li className={phase === "server" ? "on" : ""}><b>Track, apply the rules, ask the vision model on events</b>
              {phase === "server" && job && <span className="small muted">{STAGE[job.stage] || job.stage}{job.stage === "analysing" ? `: frame ${job.done} of ${job.total}` : ""}.
                {" "}Vision model: {job.looks || 0} look{job.looks === 1 ? "" : "s"} so far{opts.vision && visionOn ? `, at most ${opts.visionMax}` : " (off)"}.</span>}
            </li>
          </ol>
          {prog.note && <p className="small muted" style={{ margin: 0 }}>{prog.note}</p>}
          <div className="bar-track"><span style={{ width: `${phase === "reading" ? (prog.k / Math.max(1, prog.n)) * 70 : phase === "uploading" ? 72 : 72 + (job?.total ? (job.done / job.total) * 28 : 0)}%` }} /></div>
          {phase === "reading" && <button className="btn small ghost" style={{ justifySelf: "start" }} onClick={() => { cancel.current = true; }}>Cancel</button>}
        </section>
      )}

      {phase === "done" && job && (
        <section className="panel panel-pad" style={{ display: "grid", gap: 16, marginBottom: 28 }}>
          <div>
            <p className="label" style={{ margin: "0 0 4px" }}>In one sentence</p>
            <p className="summary-line" style={{ margin: 0 }}>{job.summary}</p>
          </div>
          {r && (
            <div className="tele">
              <div><span className="num">{r.frames}</span><span className="small muted">Frames analysed{r.sample_fps ? `, ${r.sample_fps} a second` : ""}</span></div>
              <div><span className="num">{r.detections}</span><span className="small muted">Detections</span></div>
              <div><span className="num">{r.objects}</span><span className="small muted">Objects tracked</span></div>
              <div><span className="num">{r.alerts}</span><span className="small muted">Alerts</span></div>
              <div><span className="num">{r.vision_calls + r.vision_cached}</span><span className="small muted">Vision looks ({r.vision_cached} from cache{r.vision_failed ? `, ${r.vision_failed} failed` : ""})</span></div>
              {r.vehicles_held > 0 && <div><span className="num">{r.vehicles_held}</span><span className="small muted">Detector vehicles left out: the vision model saw none</span></div>}
              <div><span className="num">{Math.round(r.seconds)} s</span><span className="small muted">On the server</span></div>
            </div>
          )}
          {r?.vision_resting && <p className="small muted" style={{ margin: 0 }}>Vision model: {r.vision_resting}.</p>}
          {r && Object.keys(r.vision_reasons || {}).length > 0 && (
            <p className="small muted" style={{ margin: 0 }}>Why it looked: {Object.entries(r.vision_reasons).map(([k, v]) => `${k} (${v})`).join(", ")}.</p>
          )}
          <div>
            <p className="label" style={{ margin: "0 0 6px" }}>Alerts</p>
            {(job.alert_list || []).length === 0 ? <p className="muted" style={{ margin: 0 }}>No rule fired for this clip.</p> : job.alert_list.map((a, i) => (
              <Link key={i} to={`/console/alerts?run=${job.run_id}`} className="alert-row" style={{ "--c": sevColor(a.severity) }}>
                <span className="bar" /><span><span className="t">{a.text}</span><span className="small muted" style={{ display: "block", marginTop: 2 }}><Sev s={a.severity} /></span></span>
              </Link>
            ))}
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <Link className="btn" to={`/console/replay?run=${job.run_id}`}>Replay with the map</Link>
            <Link className="btn ghost" to={`/console/alerts?run=${job.run_id}`}>Alerts</Link>
            <Link className="btn ghost" to={`/console/index?run=${job.run_id}`}>Search its frames</Link>
            <Link className="btn ghost" to={`/console/ask?run=${job.run_id}`}>Ask about it</Link>
            <button className="btn ghost" onClick={() => { setPhase("setup"); setJob(null); setFile(null); }}>Analyse another</button>
          </div>
        </section>
      )}
    </div>
  );
}
