/* The map of an uploaded video, built from the footage itself: every analysed frame is placed
   where the drone was looking (from its estimated pan and zoom), so together they form a mosaic
   of the ground it covered. On top: the areas you drew, each object's track up to the current
   moment, alerts, and the drone's current view (outline) and path. A cut to a new view starts a
   new patch to the right. Positions are estimates from image motion, not GPS. */
import { useMemo } from "react";
import { mediaUrl } from "../lib/data";
import { SEV, hhmm } from "../lib/format";

const KIND_COLOR = { restricted: "var(--heat-high)", no_parking: "var(--heat-medium)", watch: "var(--clear)" };
const CLASS_COLOR = { person: "var(--heat-high)", vehicle: "var(--heat-low)" };

export function frameTimes(run) {
  return run.frames.map((f, i) => f.t_s ?? run.scene?.frames?.[i]?.t_s ?? i);
}

export function eventTime(run, ts) {
  const f0 = run.frames[0];
  const t0 = Date.parse(f0.ts) / 1000 - (f0.t_s ?? 0);
  return Date.parse(ts) / 1000 - t0;
}

const mmss = (x) => `${Math.floor(Math.max(0, x) / 60)}:${String(Math.floor(Math.max(0, x) % 60)).padStart(2, "0")}`;

/* A moment in a run, as people should read it: the clock for scenarios and footage with a known
   recording time, time into the video (m:ss) when the recording time is not known. */
export function whenIn(run, ts) {
  if (!ts) return "";
  return run?.scene && run.stats?.clock_known === false ? mmss(eventTime(run, ts)) : hhmm(ts);
}

export default function SceneMap({ run, t = null, focusZone, focusEntity, compact = false, onSeek }) {
  const sc = run.scene;
  const times = useMemo(() => frameTimes(run), [run]);
  const T = t ?? times[times.length - 1];
  const cur = useMemo(() => {
    let k = 0;
    for (let i = 0; i < times.length; i++) if (times[i] <= T + 1e-6) k = i;
    return k;
  }, [times, T]);
  // separate views (cuts) are not spatially related: show the patch of ground of the current view
  const seg = sc.frames[cur]?.segment ?? 0;
  const segs = Math.max(...sc.frames.map((p) => p.segment)) + 1;
  const segFrames = sc.frames.filter((p) => p.segment === seg);
  const [x0, y0, x1, y1] = segs > 1 ? [
    Math.min(...segFrames.map((p) => p.footprint[0])), Math.min(...segFrames.map((p) => p.footprint[1])),
    Math.max(...segFrames.map((p) => p.footprint[0] + p.footprint[2])), Math.max(...segFrames.map((p) => p.footprint[1] + p.footprint[3])),
  ] : sc.extent;
  const pad = Math.max(x1 - x0, y1 - y0) * 0.04;
  const vb = [x0 - pad, y0 - pad, x1 - x0 + 2 * pad, y1 - y0 + 2 * pad];
  const unit = vb[2] / 900;                         // stroke widths scale with the map

  // a manageable mosaic: about 36 frames spread over the clip, plus the current one on top
  const shown = useMemo(() => {
    const n = sc.frames.length, step = Math.max(1, Math.ceil(n / 36));
    return sc.frames.map((p, i) => ({ ...p, i })).filter((p) => (p.i % step === 0 || p.i === n - 1) && p.segment === seg);
  }, [sc, seg]);
  const fp = sc.frames[cur]?.footprint;
  const path = sc.frames.slice(0, cur + 1).filter((p) => p.segment === sc.frames[cur]?.segment)
    .map((p) => [p.footprint[0] + p.footprint[2] / 2, p.footprint[1] + p.footprint[3] / 2]);
  const ents = useMemo(() => Object.fromEntries(run.entities.map((e) => [e.entity_id, e])), [run]);
  const gap = (sc.interval_s || 1) * 1.6;

  const alertMarks = run.alerts.map((a) => {
    const at = eventTime(run, a.first_ts);
    const tr = a.entity_id && sc.tracks[a.entity_id];
    let p = tr && tr.reduce((best, q) => (Math.abs(q[0] - at) < Math.abs(best[0] - at) ? q : best), tr[0]);
    if (!p && a.zone && sc.zones[a.zone]) { const r = sc.zones[a.zone].rect; p = [at, r[0] + r[2] / 2, r[1] + r[3] / 2]; }
    return p && { a, at, x: p[1], y: p[2] };
  }).filter((m) => m && m.at <= T + 0.01);

  return (
    <div className={`scene-map${compact ? " compact" : ""}`}>
      {segs > 1 && <span className="seg-tag">View {seg + 1} of {segs}</span>}
      <svg viewBox={vb.join(" ")} role="img" aria-label="Map of the area the drone covered, built from the video">
        <rect x={vb[0]} y={vb[1]} width={vb[2]} height={vb[3]} className="bg" />
        {shown.map((p) => {
          const f = run.frames[p.i];
          return f?.image_url ? (
            <image key={p.i} href={mediaUrl(f.image_url)} x={p.footprint[0]} y={p.footprint[1]} width={p.footprint[2]} height={p.footprint[3]}
              preserveAspectRatio="none" opacity={p.i <= cur ? 0.62 : 0.18} />
          ) : null;
        })}
        {run.frames[cur]?.image_url && fp && (
          <image href={mediaUrl(run.frames[cur].image_url)} x={fp[0]} y={fp[1]} width={fp[2]} height={fp[3]} preserveAspectRatio="none" opacity={0.95} />
        )}
        <rect x={vb[0]} y={vb[1]} width={vb[2]} height={vb[3]} className="veil" />

        {focusZone && sc.zones[focusZone] && !sc.areas.some((a) => a.id === focusZone) && (() => {
          const r = sc.zones[focusZone].rect;
          return <rect x={r[0]} y={r[1]} width={r[2]} height={r[3]} className="focus-zone" strokeWidth={2.5 * unit} />;
        })()}
        {sc.areas.map((a) => (
          <g key={a.id} className="area">
            <rect x={a.rect[0]} y={a.rect[1]} width={a.rect[2]} height={a.rect[3]} style={{ "--c": KIND_COLOR[a.kind] }}
              strokeWidth={(focusZone === a.id ? 4 : 2) * unit} />
            <text x={a.rect[0] + 6 * unit} y={a.rect[1] + 16 * unit} fontSize={13 * unit}>{a.name}</text>
          </g>
        ))}

        {Object.entries(sc.tracks).map(([id, pts]) => {
          const e = ents[id];
          if (!e || !["person", "vehicle"].includes(e.obj_class)) return null;
          const seen = pts.filter((p) => p[0] <= T + 0.01);
          if (!seen.length) return null;
          const last = seen[seen.length - 1];
          const here = T - last[0] <= gap;
          const hot = focusEntity === id;
          return (
            <g key={id} className={`trk ${e.obj_class}${hot ? " hot" : ""}`} style={{ "--c": CLASS_COLOR[e.obj_class] }}>
              {seen.length > 1 && <polyline points={seen.map((p) => `${p[1]},${p[2]}`).join(" ")} strokeWidth={(hot ? 3.5 : 1.6) * unit} />}
              {here && <circle cx={last[1]} cy={last[2]} r={(hot ? 7 : e.obj_class === "person" ? 4 : 5) * unit} strokeWidth={unit} />}
            </g>
          );
        })}

        {alertMarks.map(({ a, x, y }) => (
          <circle key={a.alert_id} cx={x} cy={y} r={16 * unit} className="alert-ring" style={{ "--c": `var(--heat-${a.severity.toLowerCase()})` }}
            strokeWidth={2.5 * unit} opacity={SEV.indexOf(a.severity) >= 2 ? 0.95 : 0.7} />
        ))}

        {path.length > 1 && <polyline points={path.map((p) => p.join(",")).join(" ")} className="drone-path" strokeWidth={2 * unit} strokeDasharray={`${6 * unit} ${4 * unit}`} />}
        {fp && (
          <g className="drone">
            <rect x={fp[0]} y={fp[1]} width={fp[2]} height={fp[3]} strokeWidth={2.5 * unit} />
            <g transform={`translate(${fp[0] + fp[2] / 2} ${fp[1] + fp[3] / 2}) scale(${unit * 1.1})`}>
              <line x1="-9" y1="-9" x2="9" y2="9" /><line x1="9" y1="-9" x2="-9" y2="9" />
              {[[-9, -9], [9, -9], [-9, 9], [9, 9]].map(([cx, cy]) => <circle key={`${cx}${cy}`} cx={cx} cy={cy} r="5" />)}
            </g>
          </g>
        )}
        {onSeek && sc.frames.map((p, i) => p.segment !== seg ? null : (
          <rect key={`s${i}`} x={p.footprint[0]} y={p.footprint[1]} width={p.footprint[2]} height={p.footprint[3]} className="seek"
            onClick={() => onSeek(times[i])}><title>{`Jump to frame ${i + 1}`}</title></rect>
        )).filter((_, i) => i % Math.max(1, Math.ceil(sc.frames.length / 36)) === 0)}
      </svg>
      {!compact && (
        <div className="plan-legend">
          <span><svg width="22" height="12"><rect x="1" y="1" width="20" height="10" fill="none" stroke="var(--ink)" strokeWidth="2" /></svg>What the drone sees now</span>
          <span><svg width="18" height="6"><line x1="0" y1="3" x2="18" y2="3" stroke="var(--ink)" strokeDasharray="4 3" strokeWidth="1.6" /></svg>Drone path</span>
          <span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="var(--heat-low)" /></svg>Vehicle</span>
          <span><svg width="12" height="12"><circle cx="6" cy="6" r="4" fill="var(--heat-high)" /></svg>Person</span>
          <span>Positions estimated from the video’s motion, not GPS</span>
        </div>
      )}
    </div>
  );
}
