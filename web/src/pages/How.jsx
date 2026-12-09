import { useEffect } from "react";
import { Link } from "react-router-dom";
import { motion } from "framer-motion";
import { Mark } from "../components/Icons";

const STEPS = [
  ["Frames and telemetry arrive", "Each frame is a text description (simulated) or an image (real video), plus the drone’s position, altitude, battery and state."],
  ["Perception", "Text goes to an LLM with a strict JSON schema, cached, with a typo-tolerant parser as fallback. Video goes through YOLO for objects and a vision-language model for the caption; the two are merged into the same detections."],
  ["Telemetry monitor", "Missing telemetry, low battery, leaving the geofence and flying outside the altitude band become safety events."],
  ["Memory", "Each detection is matched to a known entity by type, colour, make and model, or to clothing for people. Visits open and close, dwell time is measured per zone."],
  ["Rules", "Twelve readable rules in a YAML file decide alerts, using what memory knows: after hours, dwell, visit count, registered or not."],
  ["Alert manager", "Repeated hits update one alert instead of creating new ones. Alerts that persist are escalated; minor ones close when the subject leaves."],
  ["Analyst", "New and escalated alerts get a reason and one action. An LLM writes it when available, a fact template otherwise. It may raise severity, never lower it."],
  ["Index and answers", "Frames, detections, entities, visits, events and alerts go into SQLite with full-text search. The Q&A agent answers only through tools over this index and cites frames."],
];

export default function How() {
  useEffect(() => { document.documentElement.dataset.time = "day"; document.title = "How Vigil works"; }, []);
  return (
    <div className="grain" style={{ minHeight: "100vh" }}>
      <nav className="topbar" style={{ position: "sticky" }}>
        <Link to="/" className="brand" style={{ color: "var(--ink)", "--mark-fill": "var(--paper)" }}><Mark size={24} /> Vigil</Link>
        <span style={{ marginLeft: "auto", display: "flex", gap: 10 }}>
          <Link className="btn small ghost" to="/console/evaluation">Evaluation</Link>
          <Link className="btn small" to="/console">Open the console</Link>
        </span>
      </nav>
      <main className="page" style={{ maxWidth: 1120, margin: "0 auto", position: "relative", zIndex: 2 }}>
        <h1 className="d-1" style={{ margin: "40px 0 18px", maxWidth: "11ch" }}>How a frame becomes a decision</h1>
        <p className="lede">One pipeline runs in two places: offline, to build the saved runs and the evaluation, and live on the server, when you test the agent with your own frames.</p>
        <ol style={{ listStyle: "none", padding: 0, margin: "48px 0 0" }}>
          {STEPS.map(([t, d], i) => (
            <motion.li key={t} initial={{ opacity: 0 }} whileInView={{ opacity: 1 }} viewport={{ once: true, margin: "-60px" }}
              style={{ display: "grid", gridTemplateColumns: "72px minmax(0, 1fr)", gap: 20, padding: "22px 0", borderTop: "1px solid var(--line)" }}>
              <span className="num" style={{ fontSize: 44, lineHeight: 1, color: i === 4 || i === 6 ? "var(--heat-high)" : "var(--ink)" }}>{i + 1}</span>
              <div><h2 className="d-3" style={{ margin: "0 0 6px" }}>{t}</h2><p style={{ margin: 0, maxWidth: "70ch", color: "var(--ink-2)" }}>{d}</p></div>
            </motion.li>
          ))}
        </ol>
        <section className="sheet" style={{ marginTop: 40 }}>
          <h2 className="d-2" style={{ margin: "0 0 14px" }}>Built to run free</h2>
          <div className="split" style={{ alignItems: "start" }}>
            <p style={{ margin: 0 }}>Expensive model calls happen offline and are cached in the repository, so rebuilding costs nothing and reviewers always see complete runs.
              The deployed server only does the cheap work: replaying runs, processing frames you inject and answering questions.</p>
            <p style={{ margin: 0 }}>When the free LLM quota runs out, every stage falls back to deterministic code: the parser, fact-based explanations and a query router.
              Answers say which one produced them. Scaling to many drones means one queue per drone, stateless workers and tracker state in Redis.</p>
          </div>
        </section>
      </main>
    </div>
  );
}
