import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, useData, useRun, useSelectedRun } from "../../lib/data";
import { hhmm, sevColor, zoneLabel } from "../../lib/format";
import PropertyPlan from "../../components/PropertyPlan";
import { Drawer, Empty, ErrorNote, FrameDetail, Sev, Skeleton } from "../../components/ui";
import { AlertFeedback } from "../../components/Feedback";
import SceneMap, { eventTime } from "../../components/SceneMap";
import { mmss } from "./SceneReplay";

const STATUS = { OPEN: "Open", ESCALATED: "Escalated", ACK: "Acknowledged", RESOLVED: "Resolved" };

export default function Alerts() {
  const { index, health } = useData();
  const [runId] = useSelectedRun();
  const { run, error } = useRun(runId);
  // footage is described in video time (m:ss), scenarios by the clock
  const when = (ts) => (run?.scene ? `${mmss(eventTime(run, ts))} into the video` : hhmm(ts));
  const [params, setParams] = useSearchParams();
  const [filter, setFilter] = useState("all");
  const [statusOverride, setStatusOverride] = useState({});
  const [frame, setFrame] = useState(null);
  const [note, setNote] = useState(null);

  const alerts = useMemo(() => (run?.alerts || [])
    .map((a) => ({ ...a, status: statusOverride[a.alert_id] || a.status }))
    .filter((a) => filter === "all" || a.category === filter), [run, filter, statusOverride]);

  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  if (!run || !index) return <div className="page"><Skeleton h={400} /></div>;

  const selId = params.get("id") || alerts[0]?.alert_id;
  const sel = alerts.find((a) => a.alert_id === selId) || alerts[0];
  const select = (id) => { const p = new URLSearchParams(params); p.set("id", id); setParams(p, { replace: true }); };
  const frameById = Object.fromEntries(run.frames.map((f) => [f.frame_id, f]));

  const setStatus = async (status) => {
    setStatusOverride((s) => ({ ...s, [sel.alert_id]: status }));
    if (health.state !== "online") { setNote("Saved in this browser only. The agent server is not reachable right now."); return; }
    try { await api("/api/alerts/status", { method: "POST", body: { alert_id: sel.alert_id, status } }); setNote(status === "ACK" ? "Acknowledged." : "Resolved."); }
    catch (e) { setNote(`The server did not save it: ${e.message}`); }
  };

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Alerts</h1>
          <p className="lede">Each alert names the rule that fired, the evidence frames, why it matters and one next step.</p>
        </div>
        <div style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
          <Link className="btn small ghost" to={`/console/report?run=${runId}`} style={{ marginRight: 8 }}>Incident report</Link>
          {[["all", "All"], ["security", "Security"], ["safety", "Drone safety"]].map(([k, l]) => (
            <button key={k} className={`chip ${filter === k ? "on" : ""}`} onClick={() => setFilter(k)}>{l}</button>
          ))}
        </div>
      </div>

      {alerts.length === 0 ? (
        <Empty title={run.alerts.length ? "No alerts in this category" : "This run needed no alerts"}>
          {run.alerts.length ? "Switch the filter to see the other alerts." : "Everything the drone saw was expected: registered vehicles, deliveries in the delivery window and known staff. Open the Visitors view to see who came."}
        </Empty>
      ) : (
        <div className="ov" data-tour="alerts" style={{ gridTemplateColumns: "minmax(0, 0.9fr) minmax(0, 1.4fr)" }}>
          <div role="listbox" aria-label="Alerts">
            {alerts.map((a) => (
              <button key={a.alert_id} role="option" aria-selected={a.alert_id === sel?.alert_id}
                className={`alert-row ${a.alert_id === sel?.alert_id ? "sel" : ""}`} style={{ "--c": sevColor(a.severity), padding: "14px 10px" }}
                onClick={() => select(a.alert_id)}>
                <span className="bar" />
                <span>
                  <span className="t">{a.text}</span>
                  <span className="small muted" style={{ display: "flex", gap: 12, marginTop: 4, flexWrap: "wrap" }}>
                    <Sev s={a.severity} /><span>{STATUS[a.status]}</span><span>{when(a.first_ts)}</span>
                  </span>
                </span>
              </button>
            ))}
          </div>

          <AnimatePresence mode="wait">
            {sel && (
              <motion.article key={sel.alert_id} className="panel" initial={{ opacity: 0, x: 12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0 }}
                transition={{ duration: 0.2 }} style={{ overflow: "hidden" }}>
                <div style={{ height: 5, background: sevColor(sel.severity) }} />
                <div className="panel-pad">
                  <div style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
                    <Sev s={sel.severity} />
                    <span className="small muted">{STATUS[sel.status]}. First at {when(sel.first_ts)}{sel.count > 1 ? `, seen ${sel.count} times until ${when(sel.last_ts)}` : ""}.</span>
                  </div>
                  <h2 className="d-3" style={{ margin: "12px 0 18px" }}>{sel.text}</h2>
                  <div style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) minmax(0,1fr)", gap: 22 }} className="alert-detail">
                    <div>
                      <p className="label" style={{ margin: "0 0 4px" }}>Why it matters</p>
                      <p style={{ margin: "0 0 16px" }}>{sel.rationale}</p>
                      <p className="label" style={{ margin: "0 0 4px" }}>Recommended action</p>
                      <p style={{ margin: "0 0 16px", fontWeight: 600 }}>{sel.recommendation}</p>
                      {sel.response && (
                        <div style={{ margin: "0 0 16px", padding: "10px 12px", borderLeft: `3px solid ${sevColor(sel.severity)}`, background: "var(--paper-3)", borderRadius: 3 }}>
                          <p className="label" style={{ margin: "0 0 2px" }}>Drone response, sent automatically</p>
                          <p style={{ margin: 0, fontWeight: 600 }}>{sel.response.text}</p>
                          <p className="small muted" style={{ margin: "2px 0 0" }}>{[sel.response.action.replace(/_/g, " ").toLowerCase(), sel.response.spotlight && "spotlight", sel.response.siren && "siren", sel.response.record && "recording"].filter(Boolean).join(", ")}</p>
                        </div>
                      )}
                      <p className="small muted" style={{ margin: 0 }}>
                        Rule {sel.rule_id}. Explanation written by {sel.enriched_by === "llm" ? "the LLM analyst" : "the fact template (no LLM needed)"}.
                      </p>
                    </div>
                    {run.scene ? (
                      <div style={{ alignSelf: "start" }}>
                        <SceneMap run={run} t={eventTime(run, sel.last_ts)} focusZone={sel.zone} focusEntity={sel.entity_id} compact />
                        <p className="small muted" style={{ margin: 0, padding: "6px 2px" }}>{sel.zone ? zoneLabel(index, sel.zone) : "The scene"}, on the map built from the video</p>
                      </div>
                    ) : (
                    <div className="plan-wrap" style={{ alignSelf: "start" }}>
                      <PropertyPlan zones={index.property.zones} dock={index.property.dock} droneZone={sel.zone || undefined}
                        heatByZone={sel.zone ? { [sel.zone]: sel.severity } : {}} focusZone={sel.zone} showLabels={false} compact
                        commands={sel.response ? [{ ...sel.response, severity: sel.severity }] : []} />
                      <p className="small muted" style={{ margin: 0, padding: "6px 10px" }}>{sel.zone ? zoneLabel(index, sel.zone) : "Drone"}</p>
                    </div>
                    )}
                  </div>
                  <hr className="rule" style={{ margin: "20px 0 14px" }} />
                  <p className="label" style={{ margin: "0 0 8px" }}>Evidence frames</p>
                  <div style={{ display: "grid", gap: 6 }}>
                    {sel.evidence_frame_ids.map((id) => {
                      const f = frameById[id];
                      return f ? (
                        <button key={id} className="chip" style={{ justifyContent: "flex-start", borderRadius: 4, whiteSpace: "normal", textAlign: "left", padding: "7px 10px" }}
                          onClick={() => setFrame(f)}>
                          <strong style={{ fontWeight: 600 }}>{when(f.ts)}</strong> {f.description}
                        </button>
                      ) : null;
                    })}
                  </div>
                  <div style={{ display: "flex", gap: 10, marginTop: 20, flexWrap: "wrap", alignItems: "center" }}>
                    <button className="btn small" disabled={sel.status === "ACK" || sel.status === "RESOLVED"} onClick={() => setStatus("ACK")}>Acknowledge</button>
                    <button className="btn small ghost" disabled={sel.status === "RESOLVED"} onClick={() => setStatus("RESOLVED")}>Resolve</button>
                    {note && <span className="small muted">{note}</span>}
                  </div>
                  <AlertFeedback alert={sel} entity={run.entities.find((e) => e.entity_id === sel.entity_id)}
                    zoneName={sel.zone ? zoneLabel(index, sel.zone).toLowerCase() : "this zone"} runId={runId} live={runId.startsWith("live-") || runId.startsWith("vid-")} />
                </div>
              </motion.article>
            )}
          </AnimatePresence>
        </div>
      )}
      <Drawer open={!!frame} onClose={() => setFrame(null)} label="Frame detail"><FrameDetail frame={frame} index={index} /></Drawer>
    </div>
  );
}
