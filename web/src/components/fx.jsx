import { useEffect, useMemo, useRef } from "react";
import { motion, useMotionValue, useReducedMotion, useScroll, useSpring, useTransform } from "framer-motion";

/* Motion layer. Every effect here belongs to the drone's world: a sensor reticle,
   drifting contour lines, a telemetry tape, a signal travelling through the pipeline. */

// Cards with class "spot" get a border glow that follows the pointer (one listener for the page).
export function SpotlightTracker() {
  useEffect(() => {
    const move = (e) => {
      const el = e.target.closest?.(".spot, .panel, .frame-card, .plan-wrap, .chat");
      if (!el) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, []);
  return null;
}

// Buttons drift a little towards the pointer.
export function Magnetic({ children, strength = 0.28, style }) {
  const reduced = useReducedMotion();
  const x = useSpring(0, { stiffness: 260, damping: 18 });
  const y = useSpring(0, { stiffness: 260, damping: 18 });
  if (reduced) return <span style={{ display: "inline-flex", ...style }}>{children}</span>;
  return (
    <motion.span style={{ display: "inline-flex", x, y, ...style }}
      onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        x.set((e.clientX - r.left - r.width / 2) * strength);
        y.set((e.clientY - r.top - r.height / 2) * strength);
      }}
      onPointerLeave={() => { x.set(0); y.set(0); }}>
      {children}
    </motion.span>
  );
}

// Headline wipes in from below as it scrolls into view.
export function Reveal({ as = "h2", className, style, children, delay = 0 }) {
  // Observe an unclipped wrapper: a fully clipped element never counts as "in view".
  const M = motion[as];
  return (
    <motion.div initial="hidden" whileInView="show" viewport={{ once: true, amount: 0.2 }}>
      <M className={className} style={style}
        variants={{ hidden: { clipPath: "inset(0 0 100% 0)", y: 24 }, show: { clipPath: "inset(0 0 -10% 0)", y: 0 } }}
        transition={{ duration: 0.9, delay, ease: [0.2, 0.7, 0.1, 1] }}>
        {children}
      </M>
    </motion.div>
  );
}

export function ScrollProgress() {
  const { scrollYProgress } = useScroll();
  const scaleX = useSpring(scrollYProgress, { stiffness: 120, damping: 30 });
  return <motion.div className="scroll-progress" style={{ scaleX }} aria-hidden="true" />;
}

// Horizontal tape of real log lines.
export function Marquee({ items, speed = 60 }) {
  const reduced = useReducedMotion();
  if (!items.length) return null;
  const row = items.map((it, i) => (
    <span key={i} className={`tape-item ${it.alert ? "alert" : ""}`}><b>{it.t}</b>{it.text}</span>
  ));
  return (
    <div className="tape" aria-label="Recent agent log">
      <div className="tape-track" style={{ animationDuration: `${speed}s`, animationPlayState: reduced ? "paused" : "running" }}>
        {row}{row}
      </div>
    </div>
  );
}

// Sensor reticle that follows the pointer over the hero.
export function Reticle({ zoneRef }) {
  const reduced = useReducedMotion();
  const x = useSpring(-200, { stiffness: 300, damping: 30 });
  const y = useSpring(-200, { stiffness: 300, damping: 30 });
  const visible = useMotionValue(0);
  const opacity = useSpring(visible, { stiffness: 200, damping: 30 });
  useEffect(() => {
    const el = zoneRef.current;
    if (!el || reduced || window.matchMedia("(pointer: coarse)").matches) return;
    const move = (e) => { const r = el.getBoundingClientRect(); x.set(e.clientX - r.left); y.set(e.clientY - r.top); visible.set(1); };
    const leave = () => visible.set(0);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerleave", leave);
    return () => { el.removeEventListener("pointermove", move); el.removeEventListener("pointerleave", leave); };
  }, [zoneRef, reduced, x, y, visible]);
  if (reduced) return null;
  return (
    <motion.div className="reticle" style={{ x, y, opacity }} aria-hidden="true">
      <svg width="120" height="120" viewBox="-60 -60 120 120">
        <circle r="34" fill="none" stroke="currentColor" strokeWidth="1" strokeDasharray="3 5" className="reticle-spin" />
        <circle r="3" fill="var(--heat-high)" />
        {[0, 90, 180, 270].map((a) => (
          <line key={a} x1="0" y1="-46" x2="0" y2="-38" stroke="currentColor" strokeWidth="1.5" transform={`rotate(${a})`} />
        ))}
        <path d="M-52 -40 v-12 h12 M52 -40 v-12 h-12 M-52 40 v12 h12 M52 40 v12 h-12" fill="none" stroke="currentColor" strokeWidth="1.2" />
      </svg>
    </motion.div>
  );
}

// Card that tilts towards the pointer.
export function Tilt({ children, max = 6, style, className }) {
  const reduced = useReducedMotion();
  const rx = useSpring(0, { stiffness: 150, damping: 18 });
  const ry = useSpring(0, { stiffness: 150, damping: 18 });
  if (reduced) return <div className={className} style={style}>{children}</div>;
  return (
    <motion.div className={className} style={{ rotateX: rx, rotateY: ry, transformPerspective: 900, ...style }}
      onPointerMove={(e) => {
        const r = e.currentTarget.getBoundingClientRect();
        ry.set(((e.clientX - r.left) / r.width - 0.5) * max * 2);
        rx.set(-((e.clientY - r.top) / r.height - 0.5) * max * 2);
      }}
      onPointerLeave={() => { rx.set(0); ry.set(0); }}>
      {children}
    </motion.div>
  );
}

// Slowly drifting contour lines, used behind the console and the paper sections.
export function Topo({ className = "topo", lines = 14 }) {
  const paths = useMemo(() => {
    const out = [];
    for (let k = 0; k < lines; k++) {
      let d = "";
      const base = 40 + k * (900 / lines);
      for (let x = 0; x <= 2400; x += 40) {
        const y = base + 26 * Math.sin(x * 0.0042 + k * 0.9) + 12 * Math.sin(x * 0.011 + k * 1.7);
        d += `${x === 0 ? "M" : "L"}${x},${y.toFixed(1)} `;
      }
      out.push(d);
    }
    return out;
  }, [lines]);
  return (
    <svg className={className} viewBox="0 0 1200 960" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      <g className="topo-drift">
        {paths.map((d, i) => <path key={i} d={d} fill="none" stroke="var(--contour)" strokeWidth={i % 4 === 0 ? 1.3 : 0.7} />)}
      </g>
    </svg>
  );
}

// Parallax on scroll for a hero layer.
export function useParallax(range = 120) {
  const ref = useRef(null);
  const { scrollYProgress } = useScroll({ target: ref, offset: ["start start", "end start"] });
  const y = useTransform(scrollYProgress, [0, 1], [0, range]);
  const opacity = useTransform(scrollYProgress, [0, 0.8], [1, 0]);
  return { ref, y, opacity };
}
