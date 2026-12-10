import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, animate, useInView } from "framer-motion";
import { sevColor, sevName, hhmm, detLabel } from "../lib/format";
import { mediaUrl } from "../lib/data";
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
  if (error?.status === 404) {
    // a live session or upload from earlier: the free server keeps them a day, and a restart clears them
    return (
      <div className="empty" role="alert">
        <h3 className="d-4">This footage is no longer on the server</h3>
        <p className="muted" style={{ margin: "0 0 12px" }}>Analysed clips are kept for a day on the free server, and a restart clears them sooner. Analyse the clip again, or open another run.</p>
        <span style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <a className="btn small" href="/console/video">Analyse a video</a>
          <a className="btn small ghost" href="/console">Open the saved runs</a>
        </span>
      </div>
    );
  }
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
  // Busy real footage can hold 80 objects: group identical labels so the list stays readable.
  if (dets.length > 12) {
    const groups = new Map();
    for (const d of dets) {
      const k = detLabel(d);
      const g = groups.get(k) || { n: 0, conf: 0, src: d.source };
      g.n += 1; g.conf += d.confidence || 0;
      groups.set(k, g);
    }
    return (
      <span style={{ display: "inline-flex", flexWrap: "wrap", gap: 6 }}>
        {[...groups.entries()].sort((a, b) => b[1].n - a[1].n).map(([k, g]) => (
          <span className="chip" key={k} title={`average ${Math.round((g.conf / g.n) * 100)}% confidence, from ${g.src}`}>
            <span className="num" style={{ fontWeight: 600 }}>{g.n}</span>&nbsp;{k.toLowerCase()}
          </span>
        ))}
      </span>
    );
  }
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
      {frame.image_url && <FrameImage src={frame.image_url} dets={frame.detections} alt={frame.caption} style={{ marginBottom: 16 }} />}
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

/* A frame with its detection boxes. bbox is in the pixels of the uploaded frame (512 wide). */
export function FrameImage({ src, dets = [], alt, style }) {
  const [size, setSize] = useState(null);
  return (
    <div style={{ position: "relative", borderRadius: 4, overflow: "hidden", background: "var(--paper-3)", ...style }}>
      <img src={mediaUrl(src)} alt={alt || "Video frame"} loading="lazy" style={{ width: "100%", display: "block" }}
        onLoad={(e) => setSize([e.currentTarget.naturalWidth, e.currentTarget.naturalHeight])} />
      {size && dets.filter((d) => d.bbox?.length === 4).map((d, i, all) => {
        const [x, y, w, h] = d.bbox;
        const busy = all.length > 12;  // labels only on hover, or a crowded frame is unreadable
        return (
          <span key={i} title={detLabel(d)} className={busy ? "fbox busy" : "fbox"} style={{
            position: "absolute", left: `${(x / size[0]) * 100}%`, top: `${(y / size[1]) * 100}%`,
            width: `${(w / size[0]) * 100}%`, height: `${(h / size[1]) * 100}%`,
            border: `${busy ? 1.5 : 2}px solid ${d.obj_class === "person" || d.class === "person" ? "var(--heat-high)" : "var(--heat-low)"}`, borderRadius: 2,
          }}>
            <span className="fbox-label" style={{ position: "absolute", left: 0, top: 0, fontSize: 11, fontWeight: 600, padding: "1px 5px", whiteSpace: "nowrap",
              background: d.obj_class === "person" || d.class === "person" ? "var(--heat-high)" : "var(--heat-low)", color: "#18252a", borderRadius: 2 }}>
              {d.class ? `${d.color ? d.color + " " : ""}${d.class}` : detLabel(d)}
            </span>
          </span>
        );
      })}
    </div>
  );
}
