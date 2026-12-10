import { useEffect } from "react";
import { useData, useRun, useSelectedRun } from "../../lib/data";
import { KIND_TEXT, hhmm, sevColor, sevName, zoneLabel } from "../../lib/format";
import SceneMap, { whenIn } from "../../components/SceneMap";
import PropertyPlan from "../../components/PropertyPlan";
import { finalState } from "../../lib/replay";
import { ErrorNote, FrameImage, Skeleton } from "../../components/ui";

/* Printable incident report for one run. "Save as PDF" uses the browser's print dialog. */
export default function Report() {
  const { index } = useData();
  const [runId] = useSelectedRun();
  const { run, error } = useRun(runId);
  useEffect(() => { document.body.classList.add("print-report"); return () => document.body.classList.remove("print-report"); }, []);
  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  if (!run || !index) return <div className="page"><Skeleton h={400} /></div>;
  const st = finalState(run);
  const frameById = Object.fromEntries(run.frames.map((f) => [f.frame_id, f]));
  const title = run.scenario?.title || index.scenarios.find((s) => s.id === runId)?.title;
  const generated = new Date().toLocaleString();
  const visitors = run.entities.filter((e) => ["person", "vehicle"].includes(e.obj_class));

  return (
    <div className="page report">
      <div className="no-print" style={{ display: "flex", gap: 10, marginBottom: 22 }}>
        <button className="btn" onClick={() => window.print()}>Save as PDF</button>
        <span className="small muted" style={{ alignSelf: "center" }}>Opens your browser’s print dialog; choose “Save as PDF”.</span>
      </div>
      <header style={{ borderBottom: "2px solid var(--ink)", paddingBottom: 14, marginBottom: 22 }}>
        <p className="label" style={{ margin: 0 }}>{run.scene ? "Drone footage" : index.property.name}, incident report</p>
        <h1 className="d-2" style={{ margin: "6px 0" }}>{title}</h1>
        <p className="muted" style={{ margin: 0 }}>{run.stats.clock_known === false
          ? `${Math.round(run.frames[run.frames.length - 1]?.t_s || 0)} s of footage, recording time not known`
          : `${run.frames[0].ts.slice(0, 10)}, ${hhmm(run.stats.start)} to ${hhmm(run.stats.end)}`}. {run.frames.length} frames. Generated {generated} by Vigil.</p>
      </header>

      <section className="report-sec">
        <h2 className="d-4">Summary</h2>
        <p style={{ fontSize: 17, maxWidth: "75ch" }}>{run.one_sentence}</p>
        <div className="report-grid">
          {run.scene ? <SceneMap run={run} compact /> : (
          <div className="plan-wrap"><PropertyPlan zones={index.property.zones} dock={index.property.dock} droneZone={st.droneZone}
            trail={st.trail} heatByZone={st.heatByZone} showLabels /></div>)}
          <table className="table">
            <tbody>
              <tr><td className="muted">Alerts</td><td>{run.alerts.length}</td></tr>
              {["CRITICAL", "HIGH", "MEDIUM", "LOW"].map((s) => {
                const n = run.alerts.filter((a) => a.severity === s).length;
                return n ? <tr key={s}><td className="muted">{sevName[s]}</td><td>{n}</td></tr> : null;
              })}
              <tr><td className="muted">Visitors tracked</td><td>{visitors.length}</td></tr>
              <tr><td className="muted">Registered vehicles seen</td><td>{run.entities.filter((e) => e.known).map((e) => e.known_label).join(", ") || "None"}</td></tr>
              <tr><td className="muted">Suppressed by context</td><td>{(run.stats.suppressed || []).length ? [...new Set(run.stats.suppressed.map((s) => s.reason))].join("; ") : "None"}</td></tr>
            </tbody>
          </table>
        </div>
      </section>

      <section className="report-sec">
        <h2 className="d-4">Alerts</h2>
        {run.alerts.length === 0 ? <p>No alerts were raised.</p> : run.alerts.map((a, k) => (
          <article key={a.alert_id} className="report-alert" style={{ borderLeftColor: sevColor(a.severity) }}>
            <p className="small muted" style={{ margin: 0 }}>{k + 1}. {sevName[a.severity]}, {whenIn(run, a.first_ts)}{a.count > 1 ? ` to ${whenIn(run, a.last_ts)}, ${a.count} sightings` : ""}, {zoneLabel(index, a.zone)}. Rule {a.rule_id}.</p>
            <h3 className="d-4" style={{ margin: "4px 0 6px" }}>{a.text}</h3>
            <p style={{ margin: "0 0 4px" }}><strong>Why:</strong> {a.rationale}</p>
            <p style={{ margin: "0 0 4px" }}><strong>Recommended:</strong> {a.recommendation}</p>
            {a.response && <p style={{ margin: "0 0 4px" }}><strong>Drone response:</strong> {a.response.text}</p>}
            <p className="small muted" style={{ margin: "6px 0 0" }}>Evidence: {a.evidence_frame_ids.map((id) => frameById[id]).filter(Boolean).map((f) => `${whenIn(run, f.ts)} ${f.description}`).join("; ")}</p>
            {a.evidence_frame_ids.some((id) => frameById[id]?.image_url) && (
              <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 8, marginTop: 8 }}>
                {a.evidence_frame_ids.slice(0, 4).map((id) => frameById[id]?.image_url && <FrameImage key={id} src={frameById[id].image_url} dets={frameById[id].detections} />)}
              </div>
            )}
          </article>
        ))}
      </section>

      <section className="report-sec">
        <h2 className="d-4">Visitor log</h2>
        <table className="table">
          <thead><tr><th>Visitor</th><th>Visits</th><th>Times</th><th>Notes</th></tr></thead>
          <tbody>
            {visitors.map((e) => (
              <tr key={e.entity_id}>
                <td style={{ fontWeight: 600 }}>{e.label}</td><td>{e.visit_count}</td>
                <td>{e.visits.map((v) => `${whenIn(run, v.start_ts)}${v.end_ts ? "–" + whenIn(run, v.end_ts) : ""}`).join(", ")}</td>
                <td className="small">{e.known ? `Registered: ${e.known_label}` : run.alerts.some((a) => a.entity_id === e.entity_id) ? "Linked to an alert" : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="report-sec">
        <h2 className="d-4">Event log</h2>
        <table className="table small">
          <tbody>
            {run.events.map((e) => (
              <tr key={e.event_id}><td style={{ width: 60 }}>{whenIn(run, e.ts)}</td><td style={{ width: 130 }} className="muted">{KIND_TEXT[e.kind] || e.kind}</td><td>{e.log_text}</td></tr>
            ))}
          </tbody>
        </table>
      </section>
      <p className="small muted">Drone commands are simulated. People are matched only within one session by clothing; no faces or number plates are identified.</p>
    </div>
  );
}
