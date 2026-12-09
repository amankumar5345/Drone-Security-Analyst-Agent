import { memo, useMemo, useState } from "react";
import { motion, useReducedMotion } from "framer-motion";
import { sevColor } from "../lib/format";

/* The property plan: a survey drawing of the site. Static layers (contours, walls,
   buildings) are drawn once; live layers (drone, sensor sweep, heat, visitors) follow
   the agent's state. Heat is the only saturated colour on the plan. */

const W = 1000, H = 640;
// where each zone's label sits relative to its marker, so labels clear the drone and the walls
const LABEL_AT = { main_gate: [-16, -6, "end"], shed: [-12, 26, "end"], parking: [12, -14, "start"], perimeter_fence: [14, 5, "start"] };

function seeded(n) { const x = Math.sin(n * 9301 + 49297) * 233280; return x - Math.floor(x); }

const Contours = memo(function Contours() {
  const paths = useMemo(() => {
    const out = [];
    for (let k = 0; k < 26; k++) {
      const base = -40 + k * 28;
      const a1 = 14 + seeded(k) * 22, f1 = 0.004 + seeded(k + 3) * 0.004, p1 = seeded(k + 7) * 6;
      const a2 = 6 + seeded(k + 11) * 10, f2 = 0.011 + seeded(k + 13) * 0.01, p2 = seeded(k + 17) * 6;
      let d = "";
      for (let x = -20; x <= W + 20; x += 20) {
        const y = base + a1 * Math.sin(x * f1 + p1) + a2 * Math.sin(x * f2 + p2) + x * 0.06;
        d += `${x === -20 ? "M" : "L"}${x},${y.toFixed(1)} `;
      }
      out.push({ d, major: k % 5 === 0 });
    }
    return out;
  }, []);
  return (
    <g fill="none">
      {paths.map((p, i) => (
        <path key={i} d={p.d} stroke={p.major ? "var(--contour)" : "var(--contour-soft)"} strokeWidth={p.major ? 1.2 : 0.8} />
      ))}
    </g>
  );
});

const Site = memo(function Site() {
  return (
    <g>
      <defs>
        <pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="7" stroke="var(--ink-2)" strokeWidth="1" opacity="0.55" />
        </pattern>
        <pattern id="hatch-light" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
          <line x1="0" y1="0" x2="0" y2="9" stroke="var(--ink-2)" strokeWidth="0.8" opacity="0.35" />
        </pattern>
        <pattern id="stipple" width="14" height="14" patternUnits="userSpaceOnUse">
          <circle cx="3" cy="3" r="1" fill="var(--contour)" />
          <circle cx="10" cy="9" r="0.8" fill="var(--contour)" />
        </pattern>
      </defs>
      {/* street */}
      <rect x="0" y="612" width={W} height="28" fill="var(--paper-3)" />
      <line x1="0" y1="626" x2={W} y2="626" stroke="var(--faint)" strokeDasharray="14 12" strokeWidth="1" />
      <text x="24" y="631" className="plan-text" fill="var(--muted)">Hill Road</text>
      {/* lawn */}
      <rect x="96" y="58" width="676" height="156" fill="url(#stipple)" opacity="0.9" />
      {/* driveway + paving */}
      <path d="M440 600 L440 470 L340 470 L340 430 L560 430 L560 600 Z" fill="var(--paper-3)" opacity="0.9" />
      <rect x="712" y="500" width="196" height="84" fill="var(--paper-3)" opacity="0.9" />
      {[0, 1, 2, 3].map((i) => <line key={i} x1={712 + i * 49} y1="500" x2={712 + i * 49} y2="584" stroke="var(--line-strong)" />)}
      {/* compound wall with the gate opening */}
      <path d="M440 600 L60 600 L60 40 L960 40 L960 600 L560 600" fill="none" stroke="var(--ink)" strokeWidth="3" />
      <line x1="440" y1="600" x2="470" y2="584" stroke="var(--ink)" strokeWidth="2" />
      <line x1="560" y1="600" x2="530" y2="584" stroke="var(--ink)" strokeWidth="2" />
      {/* house */}
      <path d="M390 232 H700 V300 H742 V372 H390 Z" fill="var(--paper)" stroke="var(--ink)" strokeWidth="2" />
      <path d="M390 232 H700 V300 H742 V372 H390 Z" fill="url(#hatch)" />
      <rect x="566" y="366" width="38" height="8" fill="var(--paper)" stroke="var(--ink)" strokeWidth="1.5" />
      <text x="408" y="258" className="plan-text strong" fill="var(--ink)">House</text>
      {/* garage */}
      <rect x="188" y="350" width="152" height="100" fill="var(--paper)" stroke="var(--ink)" strokeWidth="2" />
      <rect x="188" y="350" width="152" height="100" fill="url(#hatch-light)" />
      <line x1="340" y1="372" x2="340" y2="428" stroke="var(--paper)" strokeWidth="4" />
      {/* shed */}
      <rect x="800" y="78" width="100" height="80" fill="var(--paper)" stroke="var(--ink)" strokeWidth="2" />
      <rect x="800" y="78" width="100" height="80" fill="url(#hatch-light)" />
      {/* trees */}
      {[[130, 90, 26], [176, 128, 18], [730, 190, 22], [120, 530, 30], [170, 560, 18], [930, 250, 20], [928, 300, 15]].map(([x, y, r], i) => (
        <g key={i}>
          <circle cx={x} cy={y} r={r} fill="var(--paper)" stroke="var(--ink-2)" strokeWidth="1.2" strokeDasharray="3 3" />
          <circle cx={x} cy={y} r="2" fill="var(--ink-2)" />
        </g>
      ))}
      {/* dock */}
      <g transform="translate(915 462)">
        <circle r="22" fill="var(--paper)" stroke="var(--ink)" strokeWidth="1.5" />
        <text y="6" textAnchor="middle" className="plan-text strong" fill="var(--ink)">H</text>
      </g>
      {/* north arrow and scale */}
      <g transform="translate(925 92)">
        <path d="M0 -26 L9 6 L0 0 L-9 6 Z" fill="var(--ink)" />
        <text y="24" textAnchor="middle" className="plan-text" fill="var(--muted)">N</text>
      </g>
      <g transform="translate(96 30)">
        <rect width="40" height="5" fill="var(--ink)" /><rect x="40" width="40" height="5" fill="none" stroke="var(--ink)" />
        <text x="86" y="7" className="plan-text" fill="var(--muted)">20 m</text>
      </g>
    </g>
  );
});

function Glyph({ obj_class }) {
  switch (obj_class) {
    case "vehicle":
      return (<g><rect x="-13" y="-7" width="26" height="14" rx="3" fill="var(--ink)" /><rect x="3" y="-5" width="6" height="10" rx="1" fill="var(--paper)" opacity="0.7" /></g>);
    case "person":
      return (<g><circle r="9" fill="var(--paper)" stroke="var(--ink)" strokeWidth="2" /><circle r="4.5" fill="var(--ink)" /></g>);
    case "fire":
    case "smoke":
      return <path d="M0 -12 C7 -4 9 2 6 7 C4 11 -4 11 -6 7 C-9 2 -5 -2 -2 -6 C-1 -2 1 -1 2 -3 Z" fill="var(--heat-critical)" />;
    case "animal":
      return (<g fill="var(--ink-2)"><circle r="4" /><circle cx="-6" cy="-6" r="2.4" /><circle cx="0" cy="-8.5" r="2.4" /><circle cx="6" cy="-6" r="2.4" /></g>);
    case "package":
      return <rect x="-7" y="-7" width="14" height="14" fill="var(--paper)" stroke="var(--ink)" strokeWidth="2" />;
    default:
      return <circle r="7" fill="none" stroke="var(--ink-2)" strokeWidth="2" strokeDasharray="3 2" />;
  }
}

function Drone({ x, y, reduced }) {
  return (
    <motion.g initial={false} animate={{ x, y }} transition={{ type: "spring", stiffness: 40, damping: 14 }}>
      {/* sensor footprint and sweep */}
      <ellipse rx="96" ry="64" fill="url(#footprint)" />
      <g className={reduced ? "" : "sweep"}>
        <path d="M0 0 L96 0 A96 64 0 0 0 67.9 -45.3 Z" fill="url(#sweepGrad)" />
      </g>
      <ellipse rx="96" ry="64" fill="none" stroke="var(--ink-2)" strokeWidth="1" strokeDasharray="2 5" opacity="0.6" />
      {/* drone body, lifted with a shadow */}
      <ellipse cx="34" cy="-4" rx="20" ry="7" fill="var(--ink)" opacity="0.16" />
      <line x1="0" y1="0" x2="34" y2="-50" stroke="var(--ink-2)" strokeWidth="1" strokeDasharray="2 3" opacity="0.7" />
      <g transform="translate(34 -68)">
        <line x1="-15" y1="-15" x2="15" y2="15" stroke="var(--ink)" strokeWidth="3" />
        <line x1="15" y1="-15" x2="-15" y2="15" stroke="var(--ink)" strokeWidth="3" />
        {[[-15, -15], [15, -15], [-15, 15], [15, 15]].map(([cx, cy], i) => (
          <g key={i} transform={`translate(${cx} ${cy})`}>
            <circle r="9" fill="var(--paper)" stroke="var(--ink)" strokeWidth="1.5" />
            <g className={reduced ? "" : "rotor"}><line x1="-8" x2="8" stroke="var(--ink-2)" strokeWidth="1.5" /></g>
          </g>
        ))}
        <rect x="-6" y="-6" width="12" height="12" rx="2" fill="var(--ink)" />
        <circle cx="0" cy="0" r="2.5" fill="var(--heat-high)" className={reduced ? "" : "beacon"} />
      </g>
    </motion.g>
  );
}

export default function PropertyPlan({ zones, droneZone, dock, trail = [], present = [], heatByZone = {}, focusZone, onZoneClick, showLabels = true, compact = false, commands = [] }) {
  const reduced = useReducedMotion();
  const [hz, setHz] = useState(null);
  const pos = (z) => (z && zones?.[z] ? [zones[z].x, zones[z].y] : dock ? [dock.x, dock.y] : [915, 462]);
  const [dx, dy] = pos(droneZone);
  const byZone = {};
  for (const p of present) (byZone[p.zone] ||= []).push(p);
  const trailPts = trail.map(pos);

  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Plan of the property with the drone, visitors and alerts">
      <style>{`
        .plan-text{font:500 15px var(--text)}
        .heat-g{mix-blend-mode:multiply}
        [data-time="night"] .heat-g{mix-blend-mode:screen}
        .plan-text.strong{font-weight:600}
        .zone-label{font:600 14px var(--text)}
        .sweep{animation:sweep 3.2s linear infinite;transform-origin:0 0}
        .rotor{animation:spin .25s linear infinite;transform-origin:0 0}
        .beacon{animation:beacon 1.2s ease-in-out infinite}
        .bloom{animation:bloom 2.4s ease-out infinite;transform-box:fill-box;transform-origin:center}
        @keyframes sweep{to{transform:rotate(360deg)}}
        @keyframes spin{to{transform:rotate(360deg)}}
        @keyframes beacon{50%{opacity:.15}}
        @keyframes bloom{0%{transform:scale(.55);opacity:.95}100%{transform:scale(1.25);opacity:0}}
      `}</style>
      <defs>
        <radialGradient id="footprint"><stop offset="0" stopColor="var(--ink)" stopOpacity="0.10" /><stop offset="1" stopColor="var(--ink)" stopOpacity="0" /></radialGradient>
        <linearGradient id="sweepGrad" x1="0" y1="0" x2="1" y2="-0.6"><stop offset="0" stopColor="var(--clear)" stopOpacity="0.05" /><stop offset="1" stopColor="var(--clear)" stopOpacity="0.4" /></linearGradient>
        {["low", "medium", "high", "critical"].map((s) => (
          <radialGradient id={`heat-${s}`} key={s}>
            <stop offset="0" stopColor={`var(--heat-${s})`} stopOpacity="0.85" />
            <stop offset="0.45" stopColor={`var(--heat-${s})`} stopOpacity="0.35" />
            <stop offset="1" stopColor={`var(--heat-${s})`} stopOpacity="0" />
          </radialGradient>
        ))}
      </defs>
      <rect width={W} height={H} fill="var(--paper)" />
      <Contours />
      <Site />

      {/* heat: where attention is needed */}
      {Object.entries(heatByZone).map(([z, sev]) => {
        const [x, y] = pos(z);
        const s = sev.toLowerCase();
        return (
          <g key={z} transform={`translate(${x} ${y})`} className="heat-g">
            <circle r="78" fill={`url(#heat-${s})`} />
            {!reduced && <circle r="78" fill="none" stroke={sevColor(sev)} strokeWidth="2" className="bloom" />}
          </g>
        );
      })}

      {/* the drone's route so far */}
      {trailPts.length > 1 && (
        <polyline points={trailPts.map((p) => p.join(",")).join(" ")} fill="none" stroke="var(--ink-2)"
          strokeWidth="1.6" strokeDasharray="6 6" opacity="0.8" />
      )}

      {/* zones */}
      {zones && Object.entries(zones).map(([z, info]) => {
        const active = z === droneZone || z === focusZone;
        return (
          <g key={z} transform={`translate(${info.x} ${info.y})`} onClick={onZoneClick ? () => onZoneClick(z) : undefined}
            onPointerEnter={() => setHz(z)} onPointerLeave={() => setHz(null)}
            style={{ cursor: onZoneClick ? "pointer" : "default" }}>
            <motion.circle r="44" fill="var(--ink)" fillOpacity="0.05" stroke="var(--ink)" strokeWidth="1.2" strokeDasharray="4 4"
              initial={false} animate={{ scale: hz === z ? 1 : 0.3, opacity: hz === z ? 1 : 0 }} transition={{ type: "spring", stiffness: 260, damping: 22 }} />
            {info.restricted
              ? <rect x="-5" y="-5" width="10" height="10" fill={active ? "var(--ink)" : "var(--paper)"} stroke="var(--ink)" strokeWidth="1.5" />
              : <circle r={compact ? 4 : 5} fill={active ? "var(--ink)" : "var(--paper)"} stroke="var(--ink)" strokeWidth="1.5" />}
            {showLabels && (() => {
              const [lx, ly, anchor] = LABEL_AT[z] || [12, 24, "start"];
              return (
                <text x={lx} y={ly} textAnchor={anchor} className="zone-label" fill={active ? "var(--ink)" : "var(--muted)"}
                  style={{ paintOrder: "stroke", stroke: "var(--paper)", strokeWidth: 5, strokeLinejoin: "round" }}>
                  {info.label}
                </text>
              );
            })()}
            <circle r="40" fill="transparent" />
          </g>
        );
      })}

      {/* visitors on site */}
      {Object.entries(byZone).map(([z, list]) => {
        const [x, y] = pos(z);
        return list.slice(0, 5).map((p, k) => {
          const ox = (k - (Math.min(list.length, 5) - 1) / 2) * 30;
          return (
            <motion.g key={p.id} initial={{ opacity: 0, scale: 0.4, x: x + ox - 8, y: y - 26 }} animate={{ opacity: 1, scale: 1, x: x + ox - 8, y: y - 26 }}
              transition={{ type: "spring", stiffness: 120, damping: 16 }}>
              <title>{p.label}</title>
              <Glyph obj_class={p.obj_class} />
            </motion.g>
          );
        });
      })}

      {/* drone commands: a target reticle on the zone and the path the drone is told to take */}
      {commands.map((c, k) => {
        const [tx, ty] = c.target_zone === "dock" ? (dock ? [dock.x, dock.y] : [915, 462]) : pos(c.target_zone);
        const col = `var(--heat-${(c.severity || "HIGH").toLowerCase()})`;
        return (
          <g key={k} style={{ pointerEvents: "none" }}>
            <motion.line x1={dx + 34} y1={dy - 68} x2={tx} y2={ty} stroke={col} strokeWidth="2" strokeDasharray="7 6"
              initial={{ opacity: 0 }} animate={{ opacity: 0.9, strokeDashoffset: reduced ? 0 : [0, -26] }}
              transition={{ opacity: { duration: 0.4 }, strokeDashoffset: { repeat: Infinity, duration: 1, ease: "linear" } }} />
            <motion.g initial={{ scale: 1.8, opacity: 0, x: tx, y: ty }} animate={{ scale: 1, opacity: 1, x: tx, y: ty }} transition={{ type: "spring", stiffness: 180, damping: 16 }}>
              <circle r="26" fill="none" stroke={col} strokeWidth="2" />
              <path d="M-36 0h14M22 0h14M0 -36v14M0 22v14" stroke={col} strokeWidth="2" />
              {c.spotlight && <circle r="18" fill={col} opacity="0.18" />}
            </motion.g>
            {k === 0 && (
              <g transform={`translate(${Math.min(tx + 34, W - 250)} ${ty < 80 ? ty + 40 : ty - 34})`}>
                <rect width={Math.min(240, 16 + c.action.length * 9.5)} height="26" rx="4" fill={col} />
                <text x="9" y="18" style={{ font: "600 13.5px var(--text)" }} fill="#18252a">{c.action.replace(/_/g, " ").toLowerCase()}</text>
              </g>
            )}
          </g>
        );
      })}

      <Drone x={dx} y={dy} reduced={reduced} />

      {hz && zones?.[hz] && (() => {
        const z = zones[hz];
        const here = (byZone[hz] || []).length;
        const lines = [z.label, z.restricted ? "Restricted 22:00 to 05:00" : "Open zone", here ? `${here} on site now` : "Nobody here now"];
        if (heatByZone[hz]) lines.push(`${heatByZone[hz][0]}${heatByZone[hz].slice(1).toLowerCase()} alert`);
        if (onZoneClick) lines.push("Select to see its frames");
        const w = 210, h = 22 + lines.length * 21;
        const x = Math.min(Math.max(z.x - w / 2, 8), W - w - 8), y = z.y > 300 ? z.y - h - 56 : z.y + 52;
        return (
          <motion.g initial={{ opacity: 0, y: y + 6 }} animate={{ opacity: 1, y }} style={{ pointerEvents: "none" }}>
            <rect x={x} y={0} width={w} height={h} rx="6" fill="var(--ink)" />
            {lines.map((l, i) => (
              <text key={i} x={x + 14} y={30 + i * 21} fill="var(--paper)" style={{ font: `${i === 0 ? 600 : 400} ${i === 0 ? 16 : 14}px var(--text)`, opacity: i === 0 ? 1 : 0.8 }}>{l}</text>
            ))}
          </motion.g>
        );
      })()}
    </svg>
  );
}
