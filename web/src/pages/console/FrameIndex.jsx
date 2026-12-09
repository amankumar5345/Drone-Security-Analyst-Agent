import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, useData, useRun, useSelectedRun } from "../../lib/data";
import { hhmm, zoneLabel } from "../../lib/format";
import { DetChips, Drawer, Empty, ErrorNote, FrameDetail, Skeleton } from "../../components/ui";

const ALIASES = { people: "person", persons: "person", trucks: "truck", cars: "car", vans: "van", vehicles: "vehicle", bike: "motorbike", scooter: "motorbike", pickup: "truck", "f-150": "f150" };

// Same semantics as the SQLite index, for when the server is asleep.
function localQuery(run, { object, zone, from, to, q }) {
  const toks = (object || "").toLowerCase().match(/[a-z0-9-]+/g)?.map((t) => ALIASES[t] || t) || [];
  const words = (q || "").toLowerCase().match(/\w+/g) || [];
  const inTime = (ts) => {
    if (!from && !to) return true;
    const t = ts.slice(11, 16), a = from || "00:00", b = to || "23:59";
    return a <= b ? t >= a && t <= b : t >= a || t <= b;
  };
  const frames = run.frames.filter((f) => {
    if (!inTime(f.ts)) return false;
    if (zone && f.telemetry?.zone !== zone && !f.detections.some((d) => d.zone === zone)) return false;
    if (toks.length && !f.detections.some((d) => toks.every((t) => [d.obj_class, d.subtype, d.color, d.make, d.model].some((v) => (v || "").toLowerCase() === t) || d.attributes.some((a) => a.includes(t))))) return false;
    if (words.length && !words.every((w) => `${f.description} ${f.caption || ""}`.toLowerCase().includes(w))) return false;
    return true;
  });
  return { total: frames.length, frames };
}

const PRESETS = [
  ["All truck events", { object: "truck" }],
  ["People after 22:00", { object: "person", from: "22:00", to: "05:00" }],
  ["Everything at the main gate", { zone: "main_gate" }],
  ["Frames mentioning smoke", { q: "smoke" }],
];

export default function FrameIndex() {
  const { index, health } = useData();
  const [runId] = useSelectedRun();
  const { run, error } = useRun(runId);
  const [params] = useSearchParams();
  const [form, setForm] = useState({ object: "", zone: params.get("zone") || "", from: "", to: "", q: "" });
  const [query, setQuery] = useState(form);
  const [res, setRes] = useState(null);
  const [source, setSource] = useState("");
  const [frame, setFrame] = useState(null);
  const local = useMemo(() => (run ? localQuery(run, query) : null), [run, query]);

  useEffect(() => {
    if (!run) return;
    let live = true;
    if (health.state !== "online") { setRes(local); setSource("Searched in your browser from the saved run."); return; }
    const p = new URLSearchParams();
    Object.entries(query).forEach(([k, v]) => v && p.set(k === "from" ? "from" : k === "to" ? "to" : k, v));
    const t0 = performance.now();
    api(`/api/runs/${runId}/frames?${p}&limit=200`)
      .then((r) => { if (live) { setRes(r); setSource(`Searched the SQLite frame index on the server in ${Math.round(performance.now() - t0)} ms.`); } })
      .catch(() => { if (live) { setRes(local); setSource("The server did not answer, so this was searched in your browser."); } });
    return () => { live = false; };
  }, [query, runId, health.state, run]); // eslint-disable-line

  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  const zones = index?.property?.zones || {};
  const apply = (f) => { const next = { object: "", zone: "", from: "", to: "", q: "", ...f }; setForm(next); setQuery(next); };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Frame index</h1>
          <p className="lede">Every frame is stored with its time, telemetry and detected objects. Search by time, object, zone or words.</p>
        </div>
      </div>
      <form className="panel panel-pad" onSubmit={(e) => { e.preventDefault(); setQuery(form); }}
        style={{ display: "grid", gridTemplateColumns: "1.3fr 1fr 0.7fr 0.7fr 1.2fr auto", gap: 12, alignItems: "end" }} id="index-form">
        <label className="field"><span>Object</span><input className="input" placeholder="truck, blue f150, person" value={form.object} onChange={(e) => setForm({ ...form, object: e.target.value })} /></label>
        <label className="field"><span>Zone</span>
          <select className="select" value={form.zone} onChange={(e) => setForm({ ...form, zone: e.target.value })}>
            <option value="">Any zone</option>
            {Object.entries(zones).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </label>
        <label className="field"><span>From</span><input className="input" type="time" value={form.from} onChange={(e) => setForm({ ...form, from: e.target.value })} /></label>
        <label className="field"><span>To</span><input className="input" type="time" value={form.to} onChange={(e) => setForm({ ...form, to: e.target.value })} /></label>
        <label className="field"><span>Words</span><input className="input" placeholder="hoodie, ladder" value={form.q} onChange={(e) => setForm({ ...form, q: e.target.value })} /></label>
        <button className="btn">Search</button>
      </form>
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", margin: "14px 0 22px" }}>
        {PRESETS.map(([l, f]) => <button key={l} className="chip" onClick={() => apply(f)}>{l}</button>)}
        <button className="chip" onClick={() => apply({})}>Clear</button>
      </div>

      {!res ? <Skeleton h={240} /> : res.total === 0 ? (
        <Empty title="No frames match">Try a broader object word such as “vehicle”, remove the time range, or pick a preset above.</Empty>
      ) : (
        <>
          <p className="small muted" style={{ margin: "0 0 8px" }}>{res.total} frame{res.total === 1 ? "" : "s"}. {source}</p>
          <div style={{ overflowX: "auto" }}>
            <table className="table">
              <thead><tr><th style={{ width: 64 }}>Time</th><th style={{ width: 150 }}>Drone looking at</th><th>Description</th><th>Objects</th></tr></thead>
              <tbody>
                {res.frames.map((f) => (
                  <tr key={f.frame_id} className="click" onClick={() => setFrame(run?.frames.find((x) => x.frame_id === f.frame_id) || f)} tabIndex={0}
                    onKeyDown={(e) => e.key === "Enter" && setFrame(f)}>
                    <td className="num" style={{ fontSize: 17 }}>{hhmm(f.ts)}</td>
                    <td>{zoneLabel(index, f.telemetry?.zone || f.zone)}</td>
                    <td>{f.description}</td>
                    <td><DetChips dets={f.detections} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <Drawer open={!!frame} onClose={() => setFrame(null)} label="Frame detail"><FrameDetail frame={frame} index={index} /></Drawer>
      <style>{`@media (max-width: 1100px){#index-form{grid-template-columns:1fr 1fr!important}}@media (max-width:560px){#index-form{grid-template-columns:1fr!important}}`}</style>
    </div>
  );
}
