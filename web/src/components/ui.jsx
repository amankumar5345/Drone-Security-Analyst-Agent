import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, animate, useInView } from "framer-motion";
import { sevColor, sevName, hhmm, detLabel } from "../lib/format";
import { IconClose } from "./Icons";

export const Sev = ({ s }) => <span className={`sev ${s}`}>{sevName[s] || s}</span>;

export function Counter({ value, decimals = 0, suffix = "", duration = 1.1 }) {
  const ref = useRef(null);
  const inView = useInView(ref, { once: true, margin: "-40px" });
  const [v, setV] = useState(0);
  useEffect(() => {
    if (!inView || value == null) return;
    const c = animate(0, value, { duration, ease: [0.2, 0.7, 0.1, 1], onUpdate: setV });
    return () => c.stop();
  }, [inView, value, duration]);
  return <span ref={ref}>{value == null ? "–" : v.toFixed(decimals)}{suffix}</span>;
}

export function Skeleton({ h = 16, w = "100%", style }) {
  return <div className="skel" style={{ height: h, width: w, ...style }} />;
}

export function Empty({ title, children, action }) {
  return (
    <div className="empty">
      <h3 className="d-4">{title}</h3>
      <div className="muted" style={{ maxWidth: "62ch" }}>{children}</div>
      {action}
    </div>
  );
}

export function ErrorNote({ error, onRetry }) {
  return (
    <div className="empty" role="alert">
      <h3 className="d-4">The data for this view didn’t load</h3>
      <p className="muted" style={{ margin: 0 }}>{String(error?.message || error)}. Check your connection, then retry.</p>
      {onRetry && <button className="btn small ghost" onClick={onRetry}>Retry</button>}
    </div>
  );
}

export function DetChips({ dets }) {
  if (!dets?.length) return <span className="faint small">Nothing detected</span>;
  return (
    <span style={{ display: "inline-flex", flexWrap: "wrap", gap: 6 }}>
      {dets.map((d, i) => (
        <span className="chip" key={i} title={`${Math.round((d.confidence || 0) * 100)}% confidence, from ${d.source}`}>
          {detLabel(d)}{d.action ? `, ${d.action}` : ""}
        </span>
      ))}
    </span>
  );
}

export function Drawer({ open, onClose, children, label }) {
  useEffect(() => {
    if (!open) return;
    const k = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="scrim" onClick={onClose} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} />
          <motion.aside className="drawer" role="dialog" aria-label={label} initial={{ x: "100%" }} animate={{ x: 0 }} exit={{ x: "100%" }}
            transition={{ type: "spring", stiffness: 260, damping: 32 }}>
            <button className="icon-btn" onClick={onClose} aria-label="Close" style={{ float: "right" }}><IconClose /></button>
            {children}
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}

export function FrameDetail({ frame, index }) {
  if (!frame) return null;
  const t = frame.telemetry;
  return (
    <div>
      <p className="label" style={{ margin: "4px 0 2px" }}>Frame {frame.seq} at {hhmm(frame.ts)}</p>
      <h2 className="d-3" style={{ margin: "0 0 16px", maxWidth: "20ch" }}>{frame.description || frame.caption || "No description"}</h2>
      {frame.image_url && <img src={frame.image_url} alt={frame.caption || "Video frame"} style={{ borderRadius: 6, marginBottom: 16 }} />}
      <p className="label">What the agent saw</p>
      <DetChips dets={frame.detections} />
      <p className="small muted" style={{ marginTop: 8 }}>Read by {frame.perception === "regex" ? "the text parser" : frame.perception}.</p>
      <hr className="rule" style={{ margin: "18px 0" }} />
      <p className="label">Drone telemetry</p>
      {t ? (
        <div className="tele" style={{ borderTop: 0, marginTop: 0 }}>
          <div><span className="num">{index?.property?.zones?.[t.zone]?.label || "–"}</span><span className="small muted">Looking at</span></div>
          <div><span className="num">{t.alt_m ?? "–"} m</span><span className="small muted">Altitude</span></div>
          <div><span className="num">{t.battery_pct != null ? Math.round(t.battery_pct) : "–"}%</span><span className="small muted">Battery</span></div>
          <div><span className="num">{t.drone_state?.toLowerCase()}</span><span className="small muted">State</span></div>
        </div>
      ) : <p className="small" style={{ color: "var(--heat-high)" }}>No telemetry arrived with this frame.</p>}
      <p className="small faint" style={{ marginTop: 18 }}>{frame.frame_id}</p>
    </div>
  );
}

export function AlertBar({ s }) { return <span className="bar" style={{ "--c": sevColor(s), background: sevColor(s) }} />; }

export function useToasts() {
  const [toasts, setToasts] = useState([]);
  const push = (t) => {
    const id = Math.random().toString(36).slice(2);
    setToasts((x) => [...x.slice(-2), { ...t, id }]);
    setTimeout(() => setToasts((x) => x.filter((y) => y.id !== id)), t.ttl || 5200);
  };
  const view = (
    <div className="toast-stack" aria-live="polite">
      <AnimatePresence>
        {toasts.map((t) => (
          <motion.div key={t.id} className="toast" initial={{ opacity: 0, y: 20, scale: 0.96 }} animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, x: 40 }} transition={{ type: "spring", stiffness: 300, damping: 26 }}>
            <span className="bar" style={{ background: sevColor(t.severity) }} />
            <div><div style={{ fontWeight: 600 }}>{t.title}</div>{t.body && <div className="small" style={{ opacity: 0.8, marginTop: 2 }}>{t.body}</div>}</div>
            <button className="icon-btn" style={{ color: "inherit", borderColor: "transparent", width: 26, height: 26 }}
              onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))} aria-label="Dismiss"><IconClose size={16} /></button>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
  return [push, view];
}
