import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, cacheRun, isUploadRun, mediaUrl, useData, useRun } from "../../lib/data";
import { grabFrame, loadDetector, markMotion, openVideo, planTimes, vehicleColour, VEHICLES } from "../../lib/videoAnalyze";
import { detectYolo, loadYolo, yoloModes } from "../../lib/yoloDetector";
import { estimateMotion } from "../../lib/motion";
import { saveVideo } from "../../lib/videoStore";
import AreaEditor from "../../components/AreaEditor";
import LiveAnalyze from "./LiveAnalyze";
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
                <Link className="btn small ghost" to={`/console/replay?run=${s.id}&mode=live`}>Watch live</Link>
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
            <Link className="btn ghost" to={`/console/replay${q}&mode=live`}>Watch it live</Link>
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
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Live video</h1>
          <p className="lede">Analyse a drone clip, a camera or a shared screen as it plays. The detector draws a box on every object it knows,
            the vision model describes anything else it sees, and the agent writes the log and raises alerts the moment something happens.</p>
        </div>
      </div>
      <LiveAnalyze />
      <SavedFootage />
    </div>
  );
}
