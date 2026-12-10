import { whenIn } from "../../components/SceneMap";
import { useState } from "react";
import { useData, useRun, useSelectedRun } from "../../lib/data";
import { clockAt, minutesOf, zoneLabel } from "../../lib/format";
import { Drawer, Empty, ErrorNote, Skeleton } from "../../components/ui";

const GROUPS = [["vehicle", "Vehicles"], ["person", "People"], ["other", "Hazards, animals and other"]];

export default function Visitors() {
  const { index } = useData();
  const [runId] = useSelectedRun();
  const { run, error } = useRun(runId);
  const [sel, setSel] = useState(null);
  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  if (!run || !index) return <div className="page"><Skeleton h={300} /></div>;

  const start = minutesOf(run.frames[0].ts);
  const end = Math.max(minutesOf(run.frames.at(-1).ts), start + 1);
  const pct = (ts) => ((minutesOf(ts) - start) / (end - start)) * 100;
  const alertEntities = new Set(run.alerts.map((a) => a.entity_id));
  const frameById = Object.fromEntries(run.frames.map((f) => [f.frame_id, f]));
  const group = (e) => (e.obj_class === "vehicle" || e.obj_class === "person" ? e.obj_class : "other");

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Visitors</h1>
          <p className="lede">Everyone and everything the agent tracked, matched across frames and split into visits.
            People are only matched within one session by what they wear; nobody is identified.</p>
        </div>
      </div>
      {run.entities.length === 0 ? (
        <Empty title="No visitors on this run">The drone saw no people, vehicles or hazards. Pick another run from the menu above.</Empty>
      ) : GROUPS.map(([g, title]) => {
        const list = run.entities.filter((e) => group(e) === g);
        if (!list.length) return null;
        return (
          <section key={g} data-tour={g === GROUPS[0][0] ? "visitors" : undefined} style={{ marginBottom: 34 }}>
            <h2 className="d-3" style={{ margin: "0 0 6px" }}>{title}</h2>
            <div className="visitor" style={{ cursor: "default", padding: "4px 0", borderBottom: 0 }}>
              <span />
              <div className="visit-axis">
                {[0, 0.25, 0.5, 0.75, 1].map((f) => (
                  <span key={f} style={{ left: `${f * 100}%`, transform: f === 0 ? "none" : f === 1 ? "translateX(-100%)" : undefined }}>
                    {run.scene && run.stats?.clock_known === false
                      ? `${Math.floor(((end - start) * f * 60) / 60)}:${String(Math.round((end - start) * f * 60) % 60).padStart(2, "0")}`
                      : clockAt(run.frames[0].ts, (end - start) * f)}
                  </span>
                ))}
              </div>
            </div>
            {list.map((e) => (
              <button key={e.entity_id} className="visitor" onClick={() => setSel(e)}>
                <div>
                  <div className="name" style={{ fontWeight: 600 }}>{e.label}</div>
                  <div className="small muted">
                    {e.visit_count === 1 ? "1 visit" : `${e.visit_count} visits`}
                    {e.known ? ", registered" : ""}{alertEntities.has(e.entity_id) ? ", raised an alert" : ""}
                  </div>
                </div>
                <div className="track" aria-label={`${e.label}: ${e.visits.map((v) => whenIn(run, v.start_ts)).join(", ")}`}>
                  {e.visits.map((v) => (
                    <span key={v.visit_id} className={`v ${alertEntities.has(e.entity_id) ? "heat" : e.known ? "known" : ""}`}
                      style={{ left: `${Math.min(99, pct(v.start_ts))}%`, width: `${Math.max(0.9, pct(v.end_ts || e.last_seen) - pct(v.start_ts))}%` }} />
                  ))}
                </div>
              </button>
            ))}
          </section>
        );
      })}
      <div className="small muted" style={{ display: "flex", gap: 18, flexWrap: "wrap" }}>
        <span><span className="v" style={{ display: "inline-block", width: 18, height: 8, background: "var(--heat-high)", borderRadius: 2, marginRight: 6 }} />Linked to an alert</span>
        <span><span style={{ display: "inline-block", width: 18, height: 8, background: "var(--clear)", borderRadius: 2, marginRight: 6 }} />Registered</span>
        <span><span style={{ display: "inline-block", width: 18, height: 8, background: "var(--ink-2)", borderRadius: 2, marginRight: 6 }} />Other visits</span>
      </div>

      <Drawer open={!!sel} onClose={() => setSel(null)} label="Visitor detail">
        {sel && (
          <div>
            <p className="label" style={{ margin: "4px 0 2px" }}>{sel.short_id}, {sel.obj_class}</p>
            <h2 className="d-3" style={{ margin: "0 0 6px" }}>{sel.label}</h2>
            <p className="muted" style={{ marginTop: 0 }}>
              {sel.known ? `Registered as ${sel.known_label}. Rules that exclude registered vehicles stay silent for it.` : "Not registered."}
              {sel.match_confidence === "low" ? " Some sightings were matched with low confidence." : ""}
            </p>
            {sel.visits.map((v, k) => (
              <section key={v.visit_id} className="sheet" style={{ marginTop: 14 }}>
                <h3 className="d-4" style={{ margin: 0 }}>Visit {k + 1}: {whenIn(run, v.start_ts)}{v.end_ts ? ` to ${whenIn(run, v.end_ts)}` : ", still on site"}</h3>
                <p className="small muted" style={{ margin: "4px 0 8px" }}>{v.zones.map((z) => zoneLabel(index, z)).join(", then ")}</p>
                <ul style={{ margin: 0, paddingLeft: 18 }} className="small">
                  {v.frame_ids.map((id) => frameById[id] && <li key={id}>{whenIn(run, frameById[id].ts)}, {frameById[id].description}</li>)}
                </ul>
              </section>
            ))}
          </div>
        )}
      </Drawer>
    </div>
  );
}
