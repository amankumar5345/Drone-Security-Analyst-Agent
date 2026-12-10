import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useData, useRun, useSelectedRun } from "../../lib/data";
import { finalState } from "../../lib/replay";
import { SEV, sevColor } from "../../lib/format";
import PropertyPlan from "../../components/PropertyPlan";
import SceneMap, { whenIn } from "../../components/SceneMap";
import { mmss } from "./SceneReplay";
import { Counter, Empty, ErrorNote, Sev, Skeleton } from "../../components/ui";
import { useState } from "react";

export function Timeline({ run, at, onSeek }) {
  const n = Math.max(run.frames.length, run.expected || 0);  // a live run reserves room for frames still coming
  const [hover, setHover] = useState(null);
  const pos = (i) => (n <= 1 ? 50 : (i / (n - 1)) * 100);
  const idx = new Map(run.frames.map((f, i) => [f.frame_id, i]));
  const seek = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.round(((e.clientX - r.left) / r.width) * (n - 1));
    onSeek?.(Math.max(0, Math.min(n - 1, i)));
  };
  return (
    <div>
      <div className="timeline" onPointerDown={(e) => { seek(e); e.currentTarget.setPointerCapture(e.pointerId); }}
        onPointerMove={(e) => {
          if (e.buttons) seek(e);
          const r = e.currentTarget.getBoundingClientRect();
          setHover(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width) * (n - 1)))));
        }}
        onPointerLeave={() => setHover(null)} role="slider" aria-label="Frames" aria-valuemin={1} aria-valuemax={n}
        aria-valuenow={(at ?? n - 1) + 1} tabIndex={0}
        onKeyDown={(e) => { if (e.key === "ArrowRight") onSeek?.(Math.min(n - 1, (at ?? 0) + 1)); if (e.key === "ArrowLeft") onSeek?.(Math.max(0, (at ?? 0) - 1)); }}>
        {run.frames.map((f, i) => (
          <span key={f.frame_id} className={`tick ${f.detections.length ? "has" : ""}`}
            style={{ left: `${pos(i)}%`, height: f.detections.length ? 16 + Math.min(f.detections.length, 3) * 5 : 8 }} />
        ))}
        {run.alerts.map((a) => {
          const i = idx.get(a.evidence_frame_ids[0]) ?? 0;
          return <span key={a.alert_id} className="spike" title={a.text}
            style={{ left: `${pos(i)}%`, height: 22 + SEV.indexOf(a.severity) * 8, background: sevColor(a.severity) }} />;
        })}
        {at != null && <span className="head" style={{ left: `calc(${pos(at)}% - 1px)` }} />}
        {hover != null && run.frames[hover] && (
          <>
            <span className="tl-hover" style={{ left: `${pos(hover)}%` }} />
            <span className="tl-tip" style={{ left: `clamp(80px, ${pos(hover)}%, calc(100% - 80px))` }}>
              {whenIn(run, run.frames[hover]?.ts)}, {run.frames[hover]?.description}
            </span>
          </>
        )}
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", marginTop: 6 }} className="small muted">
        {run.scene ? (<><span>0:00</span><span>{n} frames</span><span>{mmss(run.frames.at(-1).t_s || 0)}</span></>) : (<>
        <span>{whenIn(run, run.frames[0].ts)}</span><span>{n} frames</span><span>{whenIn(run, run.expected && run.stats?.end ? run.stats.end : run.frames.at(-1).ts)}</span></>)}
      </div>
    </div>
  );
}

export default function Overview() {
  const { index } = useData();
  const [runId] = useSelectedRun();
  const { run, error } = useRun(runId);
  const nav = useNavigate();
  const st = useMemo(() => (run ? finalState(run) : null), [run]);
  const zones = index?.property?.zones;

  if (error) return <div className="page"><ErrorNote error={error} /></div>;
  if (!run || !zones) {
    return <div className="page"><div className="ov"><Skeleton h={520} /><div style={{ display: "grid", gap: 14 }}><Skeleton h={90} /><Skeleton h={60} /><Skeleton h={200} /></div></div></div>;
  }
  const top = run.alerts.reduce((m, a) => (SEV.indexOf(a.severity) > SEV.indexOf(m) ? a.severity : m), null);
  const visitors = run.entities.filter((e) => ["person", "vehicle"].includes(e.obj_class)).length;
  const windows = run.summaries.filter((s) => s.scope === "window");
  const frameIdx = new Map(run.frames.map((f, k) => [f.frame_id, k]));
  const unusual = run.events.filter((e) => e.kind === "UNUSUAL")
    .filter((e, k, all) => all.findIndex((x) => x.log_text === e.log_text) === k).slice(0, 5);

  return (
    <div className="page">
      <div className="ov">
        <div>
          {run.scene ? (
            <div data-tour="plan">
              <SceneMap run={run} onSeek={() => nav(`/console/replay?run=${runId}`)} />
            </div>
          ) : (
          <div className="plan-wrap" data-tour="plan">
            <PropertyPlan zones={zones} dock={index.property.dock} droneZone={st.droneZone} trail={st.trail}
              present={st.present} heatByZone={st.heatByZone}
              onZoneClick={(z) => nav(`/console/index?run=${runId}&zone=${z}`)} />
            <div className="plan-legend">
              <span><svg width="14" height="14"><circle cx="7" cy="7" r="6" fill="var(--heat-high)" opacity=".6" /></svg>Heat marks an alert</span>
              <span><svg width="12" height="12"><rect x="1" y="1" width="10" height="10" fill="none" stroke="var(--ink)" strokeWidth="1.5" /></svg>Restricted at night</span>
              <span><svg width="18" height="6"><line x1="0" y1="3" x2="18" y2="3" stroke="var(--ink-2)" strokeDasharray="4 3" strokeWidth="1.6" /></svg>Drone route</span>
              <span>Select a zone to see its frames</span>
            </div>
          </div>
          )}
          <div style={{ marginTop: 18 }}>
            <Timeline run={run} onSeek={(i) => nav(`/console/replay?run=${runId}&at=${i}`)} />
          </div>
        </div>

        <aside style={{ display: "grid", gap: 22, alignContent: "start" }}>
          <div data-tour="summary">
            <p className="label" style={{ margin: "0 0 8px" }}>In one sentence</p>
            <p className="summary-line">{run.one_sentence}</p>
          </div>
          {run.scene && (
            <div className="scene-facts">
              <p className="label" style={{ margin: "0 0 6px" }}>What the agent worked out from the video</p>
              <dl>
                <dt>Camera</dt><dd>{run.scene.view.tilt}</dd>
                <dt>Drone</dt><dd>{run.scene.view.views > 1 ? `${run.scene.view.views} separate views` : "one continuous view"}
                  {run.scene.view.height_change > 1.15 ? `; height or zoom changed up to ${run.scene.view.height_change}×` : ""}</dd>
                <dt>Areas</dt><dd>{run.scene.areas.length ? run.scene.areas.map((a) => a.name).join(", ") : "none drawn; a grid fixed to the ground"}</dd>
              </dl>
            </div>
          )}
          <div className="stats">
            <div><span className="num"><Counter value={run.frames.length} duration={0.8} /></span><span className="small muted">Frames</span></div>
            <div><span className="num"><Counter value={visitors} duration={0.8} /></span><span className="small muted">{run.scene ? "Objects tracked" : "Visitors"}</span></div>
            <div><span className="num"><Counter value={run.alerts.length} duration={0.8} /></span><span className="small muted">Alerts</span></div>
            <div><span className="num" style={{ color: top ? sevColor(top) : "var(--clear)", fontSize: 30, paddingTop: 6 }}>{top ? top[0] + top.slice(1).toLowerCase() : "Clear"}</span><span className="small muted">Highest</span></div>
          </div>
          <div>
            <p className="label" style={{ margin: "0 0 4px" }}>Alerts</p>
            {run.alerts.length === 0 ? (
              <p className="muted" style={{ margin: "8px 0" }}>Nothing needed attention on this run. Registered vehicles and expected visitors were logged without alerts.</p>
            ) : run.alerts.map((a) => (
              <Link key={a.alert_id} to={`/console/alerts?run=${runId}&id=${encodeURIComponent(a.alert_id)}`} className="alert-row" style={{ "--c": sevColor(a.severity) }}>
                <span className="bar" />
                <span>
                  <span className="t">{a.text}</span>
                  <span className="small muted" style={{ display: "block", marginTop: 2 }}><Sev s={a.severity} /></span>
                </span>
              </Link>
            ))}
          </div>
          {unusual.length > 0 && (
            <div>
              <p className="label" style={{ margin: "0 0 2px" }}>Out of the usual routine</p>
              <p className="small muted" style={{ margin: "0 0 6px" }}>Rare for the zone and hour, judged against four weeks of patrols. Context, not alerts.</p>
              {unusual.map((e) => (
                <Link key={e.event_id} className="unusual-row" to={`/console/replay?run=${runId}&at=${frameIdx.get(e.frame_id) ?? 0}`}>
                  <span className="clock">{whenIn(run, e.ts)}</span><span>{e.log_text}</span>
                </Link>
              ))}
            </div>
          )}
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
            <Link className="btn" to={`/console/replay?run=${runId}`}>Replay this run</Link>
            <Link className="btn ghost" to={`/console/report?run=${runId}`}>Incident report</Link>
          </div>
        </aside>
      </div>

      <section className="sheet" style={{ marginTop: 36 }}>
        <h2 className="d-3" style={{ margin: "0 0 6px" }}>What the agent wrote down</h2>
        <p className="muted" style={{ margin: "0 0 16px" }}>{run.scene ? "Written from this video's tracks: what the camera did, what stood out, and why each alert was raised."
          : "Every ten frames the agent condenses its log into a short note. Summaries are built from these notes, not from raw frames, so their cost stays flat on long videos."}</p>
        {run.scene ? <p style={{ maxWidth: "90ch", fontSize: 16, lineHeight: 1.55 }}>{run.paragraph}</p> : windows.length === 0 ? <Empty title="No notes yet">This run was too short for a rolling note.</Empty> : (
          <ol style={{ listStyle: "none", padding: 0, margin: 0, display: "grid", gap: 10 }}>
            {windows.map((w, i) => <li key={i} style={{ maxWidth: "90ch" }}>{w.text}</li>)}
          </ol>
        )}
      </section>
    </div>
  );
}
