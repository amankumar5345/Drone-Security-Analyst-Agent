import { Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { motion, useReducedMotion } from "framer-motion";
import { useData, useRun } from "../lib/data";
import { clockAt, hhmm, minutesOf, sevColor } from "../lib/format";
import { Counter, Sev } from "../components/ui";
import { Mark } from "../components/Icons";
import { useTour } from "../components/Tour";
import PropertyPlan from "../components/PropertyPlan";
import { Magnetic, Marquee, Reticle, Reveal, ScrollProgress, Tilt, Topo, useParallax } from "../components/fx";

const Hero3D = lazy(() => import("../components/Hero3D"));

function webglOK() {
  try { const c = document.createElement("canvas"); return !!(c.getContext("webgl2") || c.getContext("webgl")); } catch { return false; }
}

function HeroLog() {
  const { run } = useRun("03_night_loiter");
  const lines = useMemo(() => {
    if (!run) return [];
    const animals = new Set(run.entities.filter((e) => e.obj_class === "animal").map((e) => e.entity_id));
    const ev = run.events.filter((e) => !animals.has(e.entity_id) && (e.kind !== "DWELL" || e.data?.dwell_min >= 3)).map((e) => ({ t: hhmm(e.ts), text: e.log_text.replace(/, \d\d:\d\d\.?$/, "."), alert: false }));
    const al = run.alerts.map((a) => ({ t: hhmm(a.first_ts), text: a.text.replace(/, \d\d:\d\d.*$/, "."), alert: true }));
    return [...ev, ...al].sort((a, b) => (a.t < "12" ? "24" + a.t : a.t).localeCompare(b.t < "12" ? "24" + b.t : b.t));
  }, [run]);
  const [n, setN] = useState(1);
  useEffect(() => {
    if (!lines.length) return;
    const id = setInterval(() => setN((x) => (x >= lines.length ? 1 : x + 1)), 1900);
    return () => clearInterval(id);
  }, [lines.length]);
  const shown = lines.slice(Math.max(0, n - 4), n);
  return (
    <div className="hero-log" aria-label="Agent log from the midnight replay">
      <p style={{ margin: "0 0 8px", color: "#87978f" }}>From last night’s log</p>
      <ul>
        {shown.map((l, k) => (
          <motion.li key={l.t + l.text} initial={k === shown.length - 1 ? { opacity: 0, x: -8 } : false} animate={{ opacity: k === 0 && shown.length > 3 ? 0.55 : 1, x: 0 }}
            transition={{ duration: 0.5 }} className={l.alert ? "alert-line" : ""}>
            <span className="t">{l.t}</span>{l.text}
          </motion.li>
        ))}
      </ul>
    </div>
  );
}

function VisitStrip() {
  const { run } = useRun("02_repeat_visitor");
  if (!run) return <div className="skel" style={{ height: 180 }} />;
  const start = minutesOf(run.frames[0].ts), end = minutesOf(run.frames.at(-1).ts);
  const pct = (ts) => ((minutesOf(ts) - start) / (end - start)) * 100;
  const rows = run.entities.filter((e) => ["vehicle", "person"].includes(e.obj_class));
  const alert = run.alerts[0];
  return (
    <div>
      <div className="visitor axis-row" style={{ cursor: "default", padding: 0, borderBottom: 0 }}>
      <span />
      <div className="visit-axis">
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <span key={f} style={{ left: `${f * 100}%`, transform: f === 0 ? "none" : f === 1 ? "translateX(-100%)" : undefined }}>
            {clockAt(run.frames[0].ts, (end - start) * f)}
          </span>
        ))}
      </div>
      </div>
      {rows.map((e) => (
        <div key={e.entity_id} className="visitor" style={{ cursor: "default" }}>
          <div>
            <div className="name" style={{ fontWeight: 600 }}>{e.label}</div>
            <div className="small muted">{e.visit_count === 1 ? "1 visit" : `${e.visit_count} visits`}</div>
          </div>
          <div className="track">
            {e.visits.map((v, i) => (
              <motion.span key={v.visit_id} className={`v ${e.label.includes("F150") ? "heat" : ""}`}
                style={{ left: `${pct(v.start_ts)}%`, width: `${Math.max(1.2, pct(v.end_ts || v.start_ts) - pct(v.start_ts))}%`, transformOrigin: "left" }}
                initial={{ scaleX: 0 }} whileInView={{ scaleX: 1 }} viewport={{ once: true }} transition={{ delay: 0.25 + i * 0.35, duration: 0.6 }} />
            ))}
          </div>
        </div>
      ))}
      {alert && (
        <p style={{ marginTop: 18, display: "flex", gap: 12, alignItems: "baseline", flexWrap: "wrap" }}>
          <Sev s={alert.severity} /> <span style={{ fontWeight: 600 }}>{alert.text}</span>
        </p>
      )}
    </div>
  );
}

function AlertSlip() {
  const { run } = useRun("03_night_loiter");
  const a = run?.alerts[0];
  if (!a) return <div className="skel" style={{ height: 280, background: "#1a2c33" }} />;
  return (
    <Tilt><article className="spot glow" style={{ border: "1px solid #31474d", borderRadius: 6, overflow: "hidden", background: "#132228", boxShadow: "0 30px 60px -30px #000" }}>
      <div style={{ height: 6, background: `linear-gradient(90deg, ${sevColor("HIGH")}, ${sevColor(a.severity)})` }} />
      <div style={{ padding: "26px 28px" }}>
        <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
          <Sev s={a.severity} />
          <span style={{ color: "#87978f", fontSize: 13.5 }}>Raised {hhmm(a.first_ts)}, seen {a.count} times until {hhmm(a.last_ts)}</span>
        </div>
        <h3 className="d-3" style={{ margin: "14px 0 18px", color: "#eef3ee" }}>{a.text.replace(/ — .*/, "")}</h3>
        <p style={{ color: "#87978f", margin: "0 0 4px", fontSize: 13.5 }}>Why</p>
        <p style={{ margin: "0 0 18px", color: "#dce5dd" }}>{a.rationale}</p>
        <p style={{ color: "#87978f", margin: "0 0 4px", fontSize: 13.5 }}>What to do</p>
        <p style={{ margin: 0, color: "#eef3ee", fontWeight: 600 }}>{a.recommendation}</p>
        <p style={{ margin: "20px 0 0", color: "#5d6e69", fontSize: 13 }}>Evidence: {a.evidence_frame_ids.length} frames. Rule {a.rule_id}.</p>
      </div>
    </article></Tilt>
  );
}

function LogTape() {
  const a = useRun("03_night_loiter").run, b = useRun("04_intrusion").run, c = useRun("02_repeat_visitor").run;
  const items = useMemo(() => {
    const out = [];
    for (const r of [c, a, b]) {
      if (!r) continue;
      const animals = new Set(r.entities.filter((e) => e.obj_class === "animal").map((e) => e.entity_id));
      for (const e of r.events) if (!animals.has(e.entity_id) && e.kind !== "DWELL") out.push({ t: hhmm(e.ts), text: e.log_text.replace(/, \d\d:\d\d\.?( — .*)?$/, "$1") });
      for (const al of r.alerts) out.push({ t: hhmm(al.first_ts), text: al.text.replace(/, \d\d:\d\d.*$/, ""), alert: true });
    }
    return out.slice(0, 28);
  }, [a, b, c]);
  return <Marquee items={items} speed={70} />;
}

export default function Landing() {
  const { metrics, index } = useData();
  const { start: startTour } = useTour();
  const reduced = useReducedMotion();
  const [gl] = useState(webglOK);
  const agent = metrics?.modes?.agent, base = metrics?.modes?.baseline;
  const zones = index?.property?.zones;
  const heroRef = useRef(null);
  const par = useParallax(140);

  useEffect(() => { document.documentElement.dataset.time = "night"; document.title = "Vigil: drone security analyst"; }, []);

  return (
    <div className="landing">
      <ScrollProgress />
      <nav className="l-nav" aria-label="Main">
        <Link to="/" className="brand" style={{ color: "#eef3ee" }}><Mark /> Vigil</Link>
        <a className="nav-link" href="#memory">Memory</a>
        <a className="nav-link" href="#alerts">Alerts</a>
        <a className="nav-link" href="#evidence">Results</a>
        <Link className="nav-link" to="/how">How it works</Link>
        <Magnetic><Link className="btn small" to="/console">Open the console</Link></Magnetic>
      </nav>

      <header className="hero" ref={(el) => { heroRef.current = el; par.ref.current = el; }}>
        <div className="hero-canvas" aria-hidden="true">
          {gl ? (
            <Suspense fallback={null}><Hero3D reduced={!!reduced} /></Suspense>
          ) : (
            <div data-time="night" style={{ opacity: 0.8 }}>{zones && <PropertyPlan zones={zones} droneZone="main_gate" heatByZone={{ main_gate: "HIGH" }} showLabels={false} />}</div>
          )}
        </div>
        <div className="hero-shade" />
        <Reticle zoneRef={heroRef} />
        <motion.div className="hero-copy" style={{ y: par.y, opacity: par.opacity }}>
          <h1 className="d-1">
            {["The drone watches.", "Vigil remembers."].map((l, i) => (
              <motion.span key={l} className="line" initial={{ opacity: 0, y: 40 }} animate={{ opacity: 1, y: 0 }}
                transition={{ delay: 0.15 + i * 0.18, duration: 0.9, ease: [0.2, 0.7, 0.1, 1] }}>{l}</motion.span>
            ))}
          </h1>
          <motion.p className="lede" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.7, duration: 0.8 }}>
            A security analyst for a docked drone. It reads every frame and every telemetry beat, remembers who came and how often,
            and tells you only what needs you, with the reason and the next step.
          </motion.p>
          <motion.div className="hero-actions" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.9 }}>
            <Magnetic><Link className="btn" to="/console/replay?run=03_night_loiter">Watch the midnight replay</Link></Magnetic>
            <Magnetic><button className="btn ghost" onClick={startTour}>Take the two-minute tour</button></Magnetic>
          </motion.div>
        </motion.div>
        <HeroLog />
      </header>
      <LogTape />

      <section id="memory" className="section paper" data-time="day">
        <Topo className="topo abs" />
        <div className="split">
          <div>
            <p className="kicker">Memory across the whole day</p>
            <Reveal className="d-2">A blue pickup at 9:14 is a visitor. The same pickup at 13:52 is a pattern.</Reveal>
            <p className="lede">Vigil keeps a record of every vehicle and person it tracks, split into visits. When an unregistered vehicle comes back,
              it says so. The owner’s registered car comes and goes all day without a single alert.</p>
          </div>
          <div className="panel panel-pad" style={{ background: "var(--paper)", boxShadow: "var(--shadow)" }}><VisitStrip /></div>
        </div>
      </section>

      <section id="alerts" className="section">
        <div className="split rev">
          <AlertSlip />
          <div>
            <p className="kicker">Rules decide, the analyst explains</p>
            <Reveal className="d-2" style={{ color: "#eef3ee" }}>Every alert arrives with its reason and its next step.</Reveal>
            <p className="lede">Alerts come from plain rules you can read and test: after hours, how long, how often, which zone. An analyst
              layer adds why it matters and what to do. It can raise a warning but never quietly drop one.</p>
          </div>
        </div>
      </section>

      <section id="evidence" className="section paper" data-time="day">
        <Topo className="topo abs" lines={10} />
        <p className="kicker">Measured on labelled scenarios</p>
        <Reveal className="d-2" style={{ maxWidth: "18ch" }}>Memory is what makes the alerts worth reading.</Reveal>
        <div className="stats" style={{ marginTop: 36 }}>
          <div><span className="num"><Counter value={agent ? agent.dev.f1 * 100 : null} />%</span><span className="label">Alert F1 with memory</span></div>
          <div><span className="num"><Counter value={base ? base.dev.f1 * 100 : null} />%</span><span className="label">Same rules, no memory</span></div>
          <div><span className="num"><Counter value={agent?.heldout ? agent.heldout.f1 * 100 : null} />%</span><span className="label">On held-out scenarios</span></div>
          <div><span className="num"><Counter value={base?.false_alerts_per_hour} decimals={2} /></span><span className="label">False alerts an hour without memory</span></div>
        </div>
        <p className="lede" style={{ marginTop: 26 }}>
          Without memory the same rules cannot see loitering or a returning car, and they repeat every alert frame after frame.
          The held-out scenarios were written after tuning. They caught a real weakness: a courier waiting at the gate at night was flagged as loitering.
        </p>
        <Magnetic style={{ marginTop: 10 }}><Link className="btn ghost" to="/console/evaluation">See the full evaluation</Link></Magnetic>
      </section>

      <section className="section paper" data-time="day" style={{ borderTop: "1px solid var(--line)" }}>
        <p className="kicker">How a frame becomes a decision</p>
        <Reveal className="d-2" style={{ maxWidth: "20ch" }}>Six steps, the same code offline and live.</Reveal>
        <ol className="pipeline" style={{ padding: 0 }}>
          <span className="signal" aria-hidden="true" />
          {[
            ["Perceive", "Text or video frames become structured objects: what, colour, make, where, doing what."],
            ["Check the drone", "Telemetry is watched for low battery, lost link, geofence and altitude."],
            ["Remember", "Each object is matched to someone or something seen before, and its visit is updated."],
            ["Decide", "Readable rules fire on what memory knows: dwell time, visit count, zone, hour."],
            ["Explain", "Each new alert gets a reason and one recommended action."],
            ["Index", "Every frame is stored by time and object, so you can ask about any moment."],
          ].map(([t, d], i) => (
            <li key={t}><span className="n">{i + 1}</span><h3>{t}</h3><p>{d}</p></li>
          ))}
        </ol>
      </section>

      <section className="section" style={{ paddingTop: 100, paddingBottom: 100 }}>
        <Reveal className="d-2" style={{ color: "#eef3ee", maxWidth: "16ch" }}>See a night at Hillcrest Residence, frame by frame.</Reveal>
        <div className="hero-actions" style={{ marginTop: 26 }}>
          <Magnetic><Link className="btn" to="/console/replay?run=04_intrusion">Replay the fence intrusion</Link></Magnetic>
          <Magnetic><Link className="btn ghost" to="/console/video">Upload your own video</Link></Magnetic>
          <Magnetic><Link className="btn ghost" to="/console/ask">Ask the analyst a question</Link></Magnetic>
        </div>
      </section>
      <footer className="footer">
        <span>Vigil, a drone security analyst agent. Prototype for the FlytBase agentic AI assignment.</span>
        <span>Simulated property and scenarios. No faces or number plates are identified.</span>
      </footer>
    </div>
  );
}
