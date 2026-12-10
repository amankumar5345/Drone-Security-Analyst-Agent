/* Owner feedback: tell the agent whether an alert was right. The server keeps it and applies it
   to every new live session, stream and upload. Saved runs and the evaluation never change. */
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, useData } from "../lib/data";

let shared = null;              // one copy for the whole app, so Alerts and Settings agree
const listeners = new Set();
const publish = (items) => { shared = items; listeners.forEach((f) => f(items)); };

export function useFeedback() {
  const { health } = useData();
  const [items, setItems] = useState(shared);
  const online = health.state === "online";
  useEffect(() => { listeners.add(setItems); return () => listeners.delete(setItems); }, []);
  const refresh = useCallback(async () => {
    try { publish((await api("/api/feedback")).items); } catch { /* offline: keep what we have */ }
  }, []);
  useEffect(() => { if (online && shared === null) refresh(); }, [online, refresh]);
  const give = async (alert_id, verdict) => {
    const fb = await api("/api/feedback", { method: "POST", body: { alert_id, verdict } });
    publish([fb, ...(shared || []).filter((x) => x.alert_id !== alert_id)]);
    return fb;
  };
  const undo = async (id) => {
    await api(`/api/feedback/${id}`, { method: "DELETE" });
    publish((shared || []).filter((x) => x.feedback_id !== id));
  };
  return { items: items || [], online, give, undo, refresh };
}

const RESULT = {
  real: () => "Marked as a real incident. Nothing changes in how the agent works; it is kept as a confirmation.",
  expected: (fb) => `${fb.label} is now registered. New live runs, streams and uploads treat it as expected.`,
  false_alarm: (fb, zoneName) => `This rule will stay quiet for ${fb.label.toLowerCase()} at ${zoneName} in new live runs, streams and uploads. The log says why.`,
};

export function AlertFeedback({ alert, entity, zoneName, runId, live }) {
  const { items, online, give, undo } = useFeedback();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const current = items.find((x) => x.alert_id === alert.alert_id);
  const isVehicle = entity?.obj_class === "vehicle";
  const canRegister = isVehicle && !entity?.known;
  const choose = async (verdict) => {
    setBusy(true); setErr(null);
    try { await give(alert.alert_id, verdict); } catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  if (!online) return <p className="small muted" style={{ margin: "18px 0 0" }}>Feedback needs the agent server, which is not reachable right now.</p>;
  if (alert.category === "safety") return null; // battery and telemetry alerts are about the drone, not visitors

  return (
    <section className="feedback">
      <p className="label" style={{ margin: "0 0 8px" }}>Was this alert right?</p>
      <div className="speed" role="group" aria-label="Your verdict">
        <button className={current?.verdict === "real" ? "on" : ""} disabled={busy} onClick={() => choose("real")}>Yes, a real incident</button>
        {canRegister && <button className={current?.verdict === "expected" ? "on" : ""} disabled={busy} onClick={() => choose("expected")}>I know this vehicle</button>}
        <button className={current?.verdict === "false_alarm" ? "on" : ""} disabled={busy} onClick={() => choose("false_alarm")}>False alarm here</button>
      </div>
      <AnimatePresence mode="wait">
        {current && (
          <motion.div key={current.feedback_id} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}
            className="feedback-note">
            <span>{RESULT[current.verdict](current, zoneName)}</span>
            <span style={{ display: "flex", gap: 14, flexWrap: "wrap" }}>
              {current.verdict !== "real" && !live && <Link to={`/console/replay?run=${runId}&live=1`}>Stream this run again to see it</Link>}
              <button className="link-btn" onClick={() => undo(current.feedback_id).catch((e) => setErr(e.message))}>Undo</button>
            </span>
          </motion.div>
        )}
      </AnimatePresence>
      {err && <p className="small" style={{ color: "var(--heat-high)", margin: "8px 0 0" }}>{err}</p>}
    </section>
  );
}

const VERDICT_TEXT = { real: "Confirmed real", expected: "Registered vehicle", false_alarm: "False alarm" };

export function FeedbackList({ zoneLabel }) {
  const { items, online, undo } = useFeedback();
  if (!online) return <p className="muted">The agent server is not reachable, so learned feedback can’t be shown right now.</p>;
  if (!items.length) return <p className="muted">Nothing yet. On any alert, say whether it was right: registering a vehicle or flagging a false alarm changes how new live runs behave.</p>;
  return (
    <ul className="feedback-list">
      <AnimatePresence initial={false}>
        {items.map((fb) => (
          <motion.li key={fb.feedback_id} layout initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0, height: 0 }}>
            <span>
              <span className="t">{fb.label}</span>
              <span className="small muted" style={{ display: "block" }}>
                {VERDICT_TEXT[fb.verdict]}{fb.verdict === "false_alarm" ? ` for ${fb.rule_id} at ${zoneLabel(fb.zone)}` : ""}, {fb.created_at.slice(0, 10)}
              </span>
            </span>
            <button className="btn small ghost" onClick={() => undo(fb.feedback_id)}>Undo</button>
          </motion.li>
        ))}
      </AnimatePresence>
    </ul>
  );
}
