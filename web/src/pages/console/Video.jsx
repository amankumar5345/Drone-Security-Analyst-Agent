import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, cacheRun, isUploadRun, mediaUrl, useData, useRun } from "../../lib/data";
import { grabFrame, loadDetector, markMotion, openVideo, planTimes, vehicleColour, VEHICLES } from "../../lib/videoAnalyze";
import { detectYolo, loadYolo, yoloModes } from "../../lib/yoloDetector";
import { estimateMotion } from "../../lib/motion";
import { saveVideo } from "../../lib/videoStore";
import AreaEditor from "../../components/AreaEditor";
import { sevColor } from "../../lib/format";
import { DetChips, Empty, FrameImage, Sev } from "../../components/ui";

const nowHHMM = () => { const d = new Date(); return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };
const STAGES = [
  ["read", "Read the video and take a frame every few seconds"],
  ["detect", "Find people, vehicles and animals in your browser"],
  ["server", "Send the frames to the agent"],
  ["captioning", "Describe key frames with the vision model"],
  ["analysing", "Track visitors, apply the rules and index every frame"],
];

function Stage({ label, state, detail }) {
  const done = state === "done", active = state === "active";
  return (
    <li style={{ display: "grid", gridTemplateColumns: "22px minmax(0,1fr)", gap: 12, padding: "8px 0", opacity: state === "todo" ? 0.45 : 1 }}>
      <span style={{ width: 14, height: 14, marginTop: 4, borderRadius: "50%", border: "2px solid var(--ink)",
        background: done ? "var(--ink)" : "transparent", animation: active ? "blink 1s infinite" : undefined }} aria-hidden="true" />
      <span><span style={{ fontWeight: active ? 600 : 500 }}>{label}</span>{detail && <span className="small muted" style={{ display: "block" }}>{detail}</span>}</span>
    </li>
  );
}

async function toDataUrl(url) {
  const blob = await (await fetch(mediaUrl(url))).blob();
  return new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(blob); });
}

function SaveRun({ run }) {
  const [state, setState] = useState(null);
  const save = async () => {
    setState("Packing frames");
    try {
      const frames = [];
      for (const f of run.frames) frames.push({ ...f, image_data: f.image_url ? await toDataUrl(f.image_url) : null });
      const blob = new Blob([JSON.stringify({ ...run, frames })], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `vigil-run-${(run.scenario?.title || "footage").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
      setState("Saved. Add it to the project with: python scripts/import_upload.py <file> then python scripts/build.py");
    } catch (e) { setState(`Could not save: ${e.message}`); }
  };
  return (
    <div>
      <button className="btn small ghost" onClick={save}>Save as a demo run</button>
      {state && <p className="small muted" style={{ margin: "6px 0 0", maxWidth: "60ch" }}>{state}</p>}
    </div>
  );
}

function SavedFootage() {
  const { index } = useData();
  const saved = (index?.scenarios || []).filter((s) => s.split === "video");
  if (!saved.length) return null;
  return (
    <section className="sheet" style={{ marginBottom: 28 }}>
      <h2 className="d-4" style={{ margin: "0 0 10px" }}>Saved footage</h2>
      <div style={{ display: "grid", gap: 8 }}>
        {saved.map((s) => (
          <div key={s.id} className="alert-row" style={{ "--c": "var(--clear)", cursor: "default" }}>
            <span className="bar" />
            <span style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
              {s.thumb && <img src={mediaUrl(s.thumb)} alt="" loading="lazy" style={{ width: 112, aspectRatio: "16 / 9", objectFit: "cover", borderRadius: 4, border: "1px solid var(--rule)" }} />}
              <span style={{ flex: "1 1 240px" }}><span className="t">{s.title}</span><span className="small muted" style={{ display: "block" }}>{s.one_sentence}</span></span>
              <span style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
                <Link className="btn small" to={`/console/replay?run=${s.id}`}>Replay</Link>
                <Link className="btn small ghost" to={`/console/ask?run=${s.id}`}>Ask</Link>
              </span>
            </span>
          </div>
        ))}
      </div>
    </section>
  );
}

function Results({ runId }) {
  const { run, error } = useRun(runId);
  if (error) return <Empty title="This upload has expired">Uploaded videos are kept for two hours on the free server. Upload the clip again to analyse it.</Empty>;
  if (!run) return <div className="skel" style={{ height: 300 }} />;
  const q = `?run=${runId}`;
  return (
    <section style={{ display: "grid", gap: 26 }}>
      <div className="split" style={{ alignItems: "start" }}>
        <div>
          <p className="label" style={{ margin: "0 0 6px" }}>In one sentence</p>
          <p className="summary-line">{run.one_sentence}</p>
          <p className="small muted">{run.frames.length} frames analysed with {run.stats.detector === "yolo-visdrone" ? "the drone-trained YOLOv8n" : "COCO-SSD"}. {run.stats.captions ? `${run.stats.captions} key frames described by the vision model.` : "Descriptions come from the detector; add a free Gemini key on the server for richer captions."}</p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 12 }}>
            <Link className="btn" to={`/console/replay${q}`}>Replay on the plan</Link>
            <Link className="btn ghost" to={`/console/ask${q}`}>Ask about this video</Link>
            <Link className="btn ghost" to={`/console/index${q}`}>Search its frames</Link>
            <Link className="btn ghost" to={`/console/report${q}`}>Incident report</Link>
          </div>
          <div style={{ marginTop: 14 }}><SaveRun run={run} /></div>
        </div>
        <div>
          <p className="label" style={{ margin: "0 0 6px" }}>Alerts</p>
          {run.alerts.length === 0 ? <p className="muted" style={{ marginTop: 0 }}>No rule fired for this clip at the time and zone you chose.</p> : run.alerts.map((a) => (
            <Link key={a.alert_id} to={`/console/alerts${q}&id=${encodeURIComponent(a.alert_id)}`} className="alert-row" style={{ "--c": sevColor(a.severity) }}>
              <span className="bar" /><span><span className="t">{a.text}</span><span className="small muted" style={{ display: "block", marginTop: 2 }}><Sev s={a.severity} /></span></span>
            </Link>
          ))}
          <p className="label" style={{ margin: "16px 0 6px" }}>Tracked</p>
          <p style={{ margin: 0 }}>{run.entities.length ? run.entities.map((e) => `${e.label}${e.visit_count > 1 ? ` (${e.visit_count} visits)` : ""}`).join(", ") : "Nothing the detector recognises."}</p>
        </div>
      </div>
      <div className="contact">
        {run.frames.map((f) => (
          <figure key={f.frame_id}>
            <FrameImage src={f.image_url} dets={f.detections} alt={f.description} />
            <figcaption>
              <span className="num" style={{ fontSize: 16 }}>{f.ts.slice(11, 19)}</span>
              <span>{f.description}</span>
              <DetChips dets={f.detections} />
            </figcaption>
          </figure>
        ))}
      </div>
    </section>
  );
}

export default function Video() {
  const { index, health } = useData();
  const [params, setParams] = useSearchParams();
  const resultRun = isUploadRun(params.get("run")) ? params.get("run") : null;
  const [file, setFile] = useState(null);
  const [opts, setOpts] = useState({ start: nowHHMM(), interval: 1, max: 180, name: "", detector: "yolo-visdrone", detail: "fast" });
  const [areas, setAreas] = useState([]);
  useEffect(() => { setAreas([]); }, [file]);
  const [modes, setModes] = useState(null);
  useEffect(() => { yoloModes().then(setModes); }, []);
  const [yoloReady, setYoloReady] = useState(null);
  useEffect(() => { fetch("/models/yolo-visdrone/meta.json").then((r) => setYoloReady(r.ok)).catch(() => setYoloReady(false)); }, []);
  useEffect(() => { if (yoloReady === false) setOpts((o) => ({ ...o, detector: "coco-ssd" })); }, [yoloReady]);
  const [stage, setStage] = useState(null);
  const [detail, setDetail] = useState({});
  const [thumbs, setThumbs] = useState([]);
  const [err, setErr] = useState(null);
  const [drag, setDrag] = useState(false);
  const cancel = useRef(false);
  const online = health.state === "online";
  const busy = stage && stage !== "done";

  useEffect(() => () => { cancel.current = true; }, []);

  const order = STAGES.map(([id]) => id);
  const stateOf = (id) => (!stage ? "todo" : stage === "done" ? "done" : order.indexOf(id) < order.indexOf(stage) ? "done" : id === stage ? "active" : "todo");

  async function run() {
    if (!file) return;
    if (!online) { setErr("The agent server is waking up. Wait for “Agent online” at the top, then try again."); return; }
    setErr(null); setThumbs([]); setDetail({}); cancel.current = false;
    let opened;
    try {
      setStage("read");
      opened = await openVideo(file);
      const times = planTimes(opened.duration, opts.interval, opts.max);
      setDetail({ read: `${Math.round(opened.duration)} s of video, ${times.length} frames at one every ${opts.interval} s` });
      const useYolo = opts.detector === "yolo-visdrone";
      const status = (m) => setDetail((d) => ({ ...d, detect: m }));
      const detectorP = useYolo ? loadYolo(status) : loadDetector(status);
      const frames = [];
      let prev = null, prevFull = null;
      for (let k = 0; k < times.length; k++) {
        if (cancel.current) return;
        const { full, thumb, scale } = await grabFrame(opened.video, times[k]);
        if (k === 0) setStage("detect");
        const loaded = await detectorP;
        const backend = loaded.backend;
        const raw = useYolo ? await detectYolo(loaded, full, { mode: opts.detail }) : await loaded.model.detect(full, 20, 0.45);
        // colour is read on the full frame; boxes are sent in the small copy's pixels
        let dets = raw.map((d) => ({ class: d.class, score: Math.round(d.score * 100) / 100, bbox: d.bbox.map((v) => Math.round(v * scale)),
          color: VEHICLES.has(d.class) ? vehicleColour(full, d.bbox) : undefined }));
        // how the drone's own view moved since the last frame (pan, zoom, or a cut to a new view)
        const camera = prevFull ? estimateMotion(prevFull, full, thumb.width) : null;
        prevFull = full;
        dets = markMotion(camera?.m ? null : prev, dets, thumb.width);
        prev = dets;
        const image = thumb.toDataURL("image/jpeg", 0.72);
        frames.push({ t_s: times[k], image, detections: dets, camera });
        setThumbs((t) => [...t, { image, dets }]);
        setDetail((d) => ({ ...d, detect: `Frame ${k + 1} of ${times.length}: ${dets.length} objects, ${useYolo ? "drone-trained YOLOv8n" : "COCO-SSD"} on ${backend === "webgl" ? "your graphics card" : "your processor"}` }));
      }
      setStage("server");
      const job = await api("/api/video/jobs", { method: "POST", timeout: 90000,
        body: { name: opts.name || file.name.replace(/\.[^.]+$/, "") || "Uploaded video", start: opts.start, frames,
          detector: opts.detector, interval_s: opts.interval, areas } });
      saveVideo(job.run_id, file);     // kept in this browser so Replay can play the real clip
      setDetail((d) => ({ ...d, server: `${job.frames} frames received`, captioning: job.captions ? undefined : "Skipped: no vision model key on the server" }));
      for (;;) {
        if (cancel.current) return;
        await new Promise((r) => setTimeout(r, 1500));
        const s = await api(`/api/video/jobs/${job.job_id}`);
        if (s.status === "error") throw new Error(`The agent could not analyse the video: ${s.error}`);
        if (s.stage === "captioning") { setStage("captioning"); setDetail((d) => ({ ...d, captioning: `Key frame ${s.done + 1} of ${s.total}, paced for the free rate limit` })); }
        if (s.stage === "analysing") { setStage("analysing"); setDetail((d) => ({ ...d, analysing: `${s.done} of ${s.total} frames` })); }
        if (s.status === "done") {
          const bundle = await api(`/api/runs/${job.run_id}/bundle`);
          cacheRun(bundle);
          setStage("done");
          const p = new URLSearchParams(params); p.set("run", job.run_id); setParams(p, { replace: true });
          break;
        }
      }
    } catch (e) {
      setErr(e.message || String(e)); setStage(null);
    } finally {
      if (opened) URL.revokeObjectURL(opened.url);
    }
  }

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Real video</h1>
          <p className="lede">Upload any drone, CCTV or phone clip. Your browser finds the people and vehicles and measures how the drone moved;
            the agent then builds a map of the scene from the footage itself, follows every object, and writes logs and alerts about what happens in this video.</p>
        </div>
      </div>

      {!busy && !resultRun && <SavedFootage />}
      {!busy && (
        <form data-tour="video" className="panel panel-pad" onSubmit={(e) => { e.preventDefault(); run(); }} style={{ display: "grid", gap: 18, marginBottom: 28 }}>
          <label
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer.files?.[0]; if (f) setFile(f); }}
            style={{ position: "relative", display: "grid", placeItems: "center", textAlign: "center", gap: 6, padding: "34px 18px", cursor: "pointer",
              border: `1.5px dashed ${drag ? "var(--ink)" : "var(--line-strong)"}`, borderRadius: 6, background: drag ? "var(--paper-3)" : "transparent" }}>
            <input type="file" accept="video/*" style={{ position: "absolute", opacity: 0, width: 1, height: 1 }}
              onChange={(e) => setFile(e.target.files?.[0] || null)} />
            <span className="d-4">{file ? file.name : "Drop a video here, or choose one"}</span>
            <span className="small muted">{file ? `${(file.size / 1e6).toFixed(1)} MB. The video stays on your device; only small frames are sent.` : "MP4 or WebM, best under three minutes. Aerial, CCTV or phone footage all work."}</span>
          </label>
          {file && <AreaEditor file={file} areas={areas} setAreas={setAreas} />}
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 12 }}>
            <label className="field"><span>Clip starts at</span>
              <input className="input" type="time" value={opts.start} onChange={(e) => setOpts({ ...opts, start: e.target.value })} />
            </label>
            <label className="field"><span>Take a frame every</span>
              <select className="select" value={opts.interval} onChange={(e) => setOpts({ ...opts, interval: Number(e.target.value) })}>
                {[1, 2, 3, 5, 10].map((v) => <option key={v} value={v}>{v} second{v > 1 ? "s" : ""}</option>)}
              </select>
            </label>
            <label className="field"><span>Detector</span>
              <select className="select" value={opts.detector} onChange={(e) => setOpts({ ...opts, detector: e.target.value })}>
                <option value="yolo-visdrone" disabled={!yoloReady}>Drone-trained YOLOv8n (VisDrone){yoloReady === false ? ", not available" : ""}</option>
                <option value="coco-ssd">COCO-SSD (general purpose)</option>
              </select>
            </label>
            {opts.detector === "yolo-visdrone" && modes?.thorough && (
              <label className="field"><span>Detail</span>
                <select className="select" value={opts.detail} onChange={(e) => setOpts({ ...opts, detail: e.target.value })}>
                  <option value="fast">Fast: finds {Math.round(modes.fast.recall * 100)}% of objects</option>
                  <option value="thorough">Thorough: finds {Math.round(modes.thorough.recall * 100)}%, about 5x slower</option>
                </select>
              </label>
            )}
            <label className="field"><span>Name (optional)</span>
              <input className="input" value={opts.name} maxLength={80} placeholder="Driveway, Tuesday night" onChange={(e) => setOpts({ ...opts, name: e.target.value })} />
            </label>
          </div>
          <p className="small muted" style={{ margin: 0 }}>One frame a second gives smooth replay and reliable tracking; at most {opts.max} frames (three minutes) are analysed.
            The start time matters only for after-hours alerts (22:00 to 05:00).</p>
          <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
            <button className="btn" disabled={!file}>Analyse video</button>
            {!online && <span className="small muted">{health.state === "waking" ? "The agent server is waking up; this takes about a minute." : "The agent server is not reachable right now."}</span>}
          </div>
          {err && <p role="alert" style={{ color: "var(--heat-high)", margin: 0 }}>{err}</p>}
        </form>
      )}

      <AnimatePresence>
        {busy && (
          <motion.section initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} className="split" style={{ alignItems: "start", marginBottom: 28 }}>
            <div>
              <h2 className="d-3" style={{ marginTop: 0 }}>Analysing {file?.name}</h2>
              <ol style={{ listStyle: "none", padding: 0, margin: 0 }}>
                {STAGES.map(([id, label]) => <Stage key={id} label={label} state={stateOf(id)} detail={detail[id]} />)}
              </ol>
              <button className="btn small ghost" style={{ marginTop: 14 }} onClick={() => { cancel.current = true; setStage(null); }}>Stop</button>
            </div>
            <div className="contact" style={{ gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 10 }}>
              {thumbs.slice(-12).map((t, i) => (
                <motion.div key={Math.max(0, thumbs.length - 12) + i} initial={{ opacity: 0, scale: 0.96 }} animate={{ opacity: 1, scale: 1 }}>
                  <FrameImage src={t.image} dets={t.dets} />
                </motion.div>
              ))}
            </div>
          </motion.section>
        )}
      </AnimatePresence>

      {resultRun && !busy && <Results runId={resultRun} />}

      {!resultRun && !busy && (
        <section className="sheet" style={{ marginTop: 8 }}>
          <h2 className="d-4" style={{ margin: "0 0 6px" }}>Higher quality, offline</h2>
          <p className="muted" style={{ marginTop: 0, maxWidth: "70ch" }}>The same pipeline can also run on a laptop with YOLOv8 and a local vision-language model; the results become a saved run.</p>
          <pre className="code" style={{ maxWidth: 760 }}>{`pip install -r requirements-offline.txt
python scripts/video_ingest.py --video data/video/clip.mp4 --zone driveway --vlm ollama --clip
python scripts/build.py`}</pre>
        </section>
      )}
    </div>
  );
}
