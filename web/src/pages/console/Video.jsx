/* The Live video page: analyse a clip, a camera or a shared screen as it plays (LiveAnalyze), then
   find the footage again: runs analysed on this server (live sessions and uploads) and the saved
   footage that ships with the project. */
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, mediaUrl, useData, useRecentRuns } from "../../lib/data";
import LiveAnalyze from "./LiveAnalyze";

async function toDataUrl(url) {
  const blob = await (await fetch(mediaUrl(url))).blob();
  return new Promise((res) => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(blob); });
}

/* Download a run with its frames, to add it to the project as saved footage (scripts/import_upload.py). */
function SaveRun({ runId }) {
  const [state, setState] = useState(null);
  const save = async () => {
    setState("Packing frames");
    try {
      const run = await api(`/api/runs/${runId}/bundle`, { timeout: 60000 });
      const frames = [];
      for (const f of run.frames) frames.push({ ...f, image_data: f.image_url ? await toDataUrl(f.image_url) : null });
      const blob = new Blob([JSON.stringify({ ...run, frames })], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `vigil-run-${(run.scenario?.title || "footage").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json`;
      a.click();
      URL.revokeObjectURL(a.href);
      setState("Downloaded. To keep it in the project: python scripts/import_upload.py <file>, then python scripts/build.py");
    } catch (e) { setState(`Could not download: ${e.message}`); }
  };
  return (
    <>
      <button className="btn small ghost" onClick={save}>Download</button>
      {state && <span className="small muted" style={{ flexBasis: "100%", textAlign: "right" }}>{state}</span>}
    </>
  );
}

function RunRow({ id, title, sentence, thumb, extra }) {
  return (
    <div className="alert-row" style={{ "--c": "var(--clear)", cursor: "default" }}>
      <span className="bar" />
      <span style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
        {thumb ? <img src={mediaUrl(thumb)} alt="" loading="lazy" className="run-thumb" /> : <span className="run-thumb" />}
        <span style={{ flex: "1 1 240px" }}><span className="t">{title}</span><span className="small muted" style={{ display: "block" }}>{sentence}</span></span>
        <span style={{ marginLeft: "auto", display: "flex", gap: 8, flexWrap: "wrap", justifyContent: "flex-end" }}>
          <Link className="btn small" to={`/console/replay?run=${id}`}>Replay</Link>
          <Link className="btn small ghost" to={`/console/replay?run=${id}&mode=live`}>Watch live</Link>
          <Link className="btn small ghost" to={`/console/alerts?run=${id}`}>Alerts</Link>
          <Link className="btn small ghost" to={`/console/ask?run=${id}`}>Ask</Link>
          {extra}
        </span>
      </span>
    </div>
  );
}

function RecentRuns() {
  const { runs, keep } = useRecentRuns();
  if (!runs.length) return null;
  return (
    <section className="sheet" style={{ marginBottom: 28 }}>
      <h2 className="d-4" style={{ margin: "0 0 4px" }}>Analysed on this server</h2>
      <p className="small muted" style={{ margin: "0 0 10px" }}>Your live sessions, newest first. The free server keeps them for {keep} hours, or until it restarts.</p>
      <div style={{ display: "grid", gap: 8 }}>
        {runs.map((r) => (
          <RunRow key={r.id} id={r.id} title={r.title} thumb={r.thumb}
            sentence={`${r.one_sentence} ${new Date(r.saved_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" })}.`}
            extra={<SaveRun runId={r.id} />} />
        ))}
      </div>
    </section>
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
        {saved.map((s) => <RunRow key={s.id} id={s.id} title={s.title} sentence={s.one_sentence} thumb={s.thumb} />)}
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
      <RecentRuns />
      <SavedFootage />
    </div>
  );
}
