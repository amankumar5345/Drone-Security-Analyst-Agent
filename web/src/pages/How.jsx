import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import { Mark } from "../components/Icons";

/* ---------------------------------------------------------------- architecture
   Drawn as a surveyor's sheet: one column per layer, the agent chain in the middle.
   Every block is clickable and explains itself below the drawing. */

const W = 1100, H = 600;
const CHAIN_X = 260, CHAIN_W = 210, CH = 44, CHAIN_Y = [56, 112, 168, 224, 280, 336, 392];

const NODES = [
  // sources
  { id: "sim", x: 20, y: 46, w: 186, h: 64, t: "Simulated patrols", s: ["text frames + telemetry", "14 scenarios, YAML"], g: "src",
    what: "Each scenario is a timed list of frames: what the drone saw, written as text, plus its zone, altitude, battery and state. Thirteen carry hand-written ground truth (which alerts must fire, how many visits each vehicle made), so the agent can be scored.",
    files: ["scenarios/*.yaml", "config/property.yaml"] },
  { id: "video", x: 20, y: 136, w: 186, h: 64, t: "Video", s: ["file upload, camera, screen", "detected in the browser"], g: "src",
    what: "Real footage comes in two ways. A camera or a shared screen is analysed as it plays: boxes are drawn on the picture and a frame goes to the agent about once a second. A video file is analysed whole: it is sampled at one frame a second (0.5 or 2 if you like, up to 180 frames), the drone model runs at 960 px with tiles only for people (tiling vehicles invented cars that were not there), and in every mode a vehicle counts only when the detector is at least 50% sure, and the frames go to the server as one job. In both, a YOLOv8n trained on drone footage boxes people and vehicles, an open-vocabulary YOLO-World model boxes a watch list of 73 things by name (weapons, tools, ladders, bags, animals, unusual vehicles, hazards), and the drone’s own motion is estimated from the picture. On the server real footage runs through the scene engine: frames are stitched into a map of the ground the drone covered, areas come from what you drew or a ground grid, and footage rules measured in body lengths and seconds replace the house rules. Logs, scene summaries and alerts appear the moment the video reaches them; an upload ends with a report and a one-sentence summary. Every session is saved as a run you can replay, live again if you like.",
    files: ["web/src/pages/console/UploadAnalyze.jsx", "agent/video.py", "web/src/lib/liveEngine.js", "web/src/lib/yoloDetector.js", "config/watchlist.yaml", "scripts/export_watchlist.py", "agent/scene.py"] },
  { id: "live", x: 20, y: 226, w: 186, h: 64, t: "Live on the server", s: ["streamed frame by frame", "or typed in by you"], g: "src",
    what: "Replay can stream any scenario through a fresh agent on the server, one frame at a time, over server-sent events. The live panel lets you type a new frame (“person climbing the fence”) into a running session.",
    files: ["api/main.py: /api/stream, /api/sandbox", "web/src/lib/stream.js"] },
  // agent chain
  { id: "perception", x: CHAIN_X, y: CHAIN_Y[0], w: CHAIN_W, h: CH, t: "Perception", s: ["text or boxes → detections"], g: "chain",
    what: "Turns each frame into typed detections: class, colour, make, model, clothing, action, zone. Text goes to an LLM with a strict JSON schema (cached), or to a typo-tolerant parser when no key is set. Video boxes are mapped from detector classes (bags become packages, aircraft and boats vehicles, furniture is ignored), and vehicle colour is read from the pixels after white balance.",
    files: ["agent/perception/text_llm.py", "agent/perception/regex.py", "agent/video.py"] },
  { id: "telemetry", x: CHAIN_X, y: CHAIN_Y[1], w: CHAIN_W, h: CH, t: "Telemetry monitor", s: ["battery, gaps, geofence, altitude"], g: "chain",
    what: "Watches the drone itself. Missing telemetry, low or critical battery, leaving the geofence and flying outside the altitude band become safety events, with recovery when they clear.",
    files: ["agent/telemetry.py"] },
  { id: "memory", x: CHAIN_X, y: CHAIN_Y[2], w: CHAIN_W, h: CH, t: "Memory", s: ["entities, visits, dwell"], g: "chain",
    what: "Matches each detection to someone or something already seen. Video boxes are placed on one ground plane built from the drone’s motion, so a parked car keeps its identity while the drone pans; text detections are matched by type, colour, make and model, people only by clothing within one session. Visits open and close, dwell is timed per zone.",
    files: ["agent/tracker.py"] },
  { id: "rules", x: CHAIN_X, y: CHAIN_Y[3], w: CHAIN_W, h: CH, t: "Rules", s: ["house rules or footage rules"], g: "chain", hot: true,
    what: "Readable YAML rules decide every alert, using what memory knows. For the simulated property, twelve house rules: after hours, restricted zone, dwell, visit count, registered or not; context can hold one back (a courier waiting while a delivery van is on site), and so can the owner’s feedback or a rule you wrote in plain English. For real footage, nineteen footage rules that work on any video: loitering, running, several people running, a possible fall, gatherings and large crowds, a bag left alone, a possible weapon, signs of intrusion (ladder, rope, cutters, mask, damaged fence), hazards (gas cylinder, fuel can, debris), emergency vehicles, animals, a vehicle stopping, your drawn areas, poor visibility, and after hours only when the recording time is known.",
    files: ["config/rules.yaml", "config/scene_rules.yaml", "agent/rules.py", "agent/custom_rules.py"] },
  { id: "alerts", x: CHAIN_X, y: CHAIN_Y[4], w: CHAIN_W, h: CH, t: "Alert manager", s: ["dedupe, escalate, resolve"], g: "chain",
    what: "A repeated hit updates one alert instead of creating another. Alerts that persist escalate; minor ones resolve when the subject leaves. Each alert keeps its evidence frames. Events the vision model is sure of (60% or more) arrive here too, with a severity set by their type.",
    files: ["agent/alerts.py"] },
  { id: "analyst", x: CHAIN_X, y: CHAIN_Y[5], w: CHAIN_W, h: CH, t: "Analyst", s: ["a reason and one action"], g: "chain", hot: true,
    what: "New and escalated alerts get a plain reason and one recommended action. An LLM writes it when a key is set, a fact template otherwise. It may raise severity one level, never lower it, and it never invents facts outside the alert.",
    files: ["agent/analyst.py", "config/prompts/"] },
  { id: "response", x: CHAIN_X, y: CHAIN_Y[6], w: CHAIN_W, h: CH, t: "Drone response", s: ["hold, track, capture, return"], g: "chain",
    what: "Every alert carries a structured, simulated command for the drone (hold over the gate with the spotlight, track a person, orbit a vehicle, return to dock). It is drawn on the map; a real dock would receive it through its mission API.",
    files: ["agent/response.py"] },
  // context
  { id: "llm", x: 520, y: 56, w: 160, h: 44, t: "Free LLMs", s: ["Gemini, then Groq"], g: "ctx",
    what: "An OpenAI-compatible provider chain: Gemini first, Groq if it fails or runs out of quota, then the deterministic fallback. Every response is cached by prompt, so rebuilding costs nothing. Nothing depends on a key being present.",
    files: ["agent/providers.py", "agent/cache.py", "cache/*.jsonl"] },
  { id: "vision", x: 520, y: 280, w: 160, h: 44, t: "Vision model", s: ["on scene changes, free"], g: "ctx",
    what: "On a video file, the vision model looks only when something changes: the first frame, a new kind of object, the drone cutting to a new view, an object moving to another area, or ten seconds without a look; at least three seconds apart and at most 40 looks a video, with answers cached by image so a re-run is free. Its scene sentence replaces that frame’s description in the index. It also counts the vehicles it sees: when it counts none and the scene is not a road or car park, the detector’s cars are left out until a later look sees one (the detector called people and lanterns at a night fire show cars, at up to 71%). On live video it looks every few seconds. It describes the scene in a sentence, boxes any object the detectors can’t name, and reports events from a fixed list: fire, smoke, weapon, fight, fall, crash, medical emergency, flood, climbing, trespass, vandalism, theft, suspicious object, crowd panic, hazard, wildlife. Its answer is cleaned to a strict contract, and a gun or knife it names as an object also counts as a weapon event. The detectors cannot see fire (YOLO-World found it in 0 of 90 test photos), so fire, smoke and explosions come from here. Providers are asked in order: NVIDIA Nemotron 3.5 Super VL through OpenRouter, Gemini Flash models, then Groq; a busy one is retried once, one whose free quota is used up rests until it resets and the next takes over, and a per-minute cap protects the quotas. Without a key, everything else still works.",
    files: ["agent/vision.py", "agent/video.py: VisionPlan", "api/main.py: /api/live/{id}/look", ".env.example"] },
  { id: "routine", x: 520, y: 168, w: 160, h: 44, t: "Learned routine", s: ["rare for this hour?"], g: "ctx",
    what: "Learned from four weeks of (simulated) patrols: on how many days each object type was seen in each zone around each hour. A sighting seen on under 10% of days becomes an “unusual for the hour” insight. Insights are context, kept apart from alerts.",
    files: ["agent/routine.py", "config/routine.yaml", "scripts/learn_routine.py"] },
  { id: "feedback", x: 520, y: 224, w: 160, h: 44, t: "Owner feedback", s: ["registered, false alarm"], g: "ctx",
    what: "The owner’s verdict on an alert: “I know this vehicle” adds it to the allowlist; “false alarm here” silences that rule for that kind of object in that zone. It applies to new live runs, streams and uploads, and the log says when it held an alert back.",
    files: ["agent/feedback.py", "web/src/components/Feedback.jsx"] },
  // store
  { id: "index", x: 730, y: 46, w: 150, h: 390, t: "Index", s: ["SQLite + FTS5"], g: "store",
    what: "Everything is written as it happens: frames with full-text search, detections with boxes, entities and visits, events (arrivals, dwell, scene summaries, unusual), alerts, rolling summaries and feedback. Queries by time, object, zone or words take under a millisecond at 20 drones’ worth of frames. Saved footage runs are also kept as files and indexed again on demand after a restart.",
    files: ["db/schema.sql", "agent/index.py", "agent/memory.py"],
    rows: ["frames", "detections", "entities", "visits", "events", "alerts", "summaries", "feedback"] },
  // interfaces
  { id: "api", x: 930, y: 46, w: 150, h: 120, t: "API", s: ["FastAPI", "REST, SSE stream", "Q&A agent"], g: "out",
    what: "Read endpoints for runs, frames, entities, alerts and summaries; live video sessions (frames, vision looks, finish or discard); recent runs; the scenario stream and sandbox; custom rules with what-if tests; feedback; and the Q&A agent, which answers only through tools over the index and cites the frames it used. Rate-limited for the free host.",
    files: ["api/main.py", "agent/qa/"] },
  { id: "console", x: 930, y: 196, w: 150, h: 86, t: "Console", s: ["live video, replay", "alerts, index, ask"], g: "out",
    what: "React dashboard: live video analysis, replay (recorded, or live again for footage), the property plan or the footage map, alerts with evidence and owner feedback, visitors and their visits, the searchable frame index, questions, rules in plain English, an incident report and the evaluation. Saved runs load as static files, so it works while the server wakes.",
    files: ["web/src/pages/console/", "web/src/components/PropertyPlan.jsx"] },
  { id: "phone", x: 930, y: 312, w: 150, h: 50, t: "Phone alerts", s: ["Telegram, optional"], g: "out",
    what: "High and critical alerts from live sessions, streams and uploads can go to a Telegram chat. Set two environment variables on the server; it is off otherwise.",
    files: ["agent/notify.py"] },
  // offline
  { id: "build", x: 40, y: 512, w: 235, h: 60, t: "Build and evaluate", s: ["→ seed DB, saved runs, metrics"], g: "off",
    what: "Runs every scenario through the agent and through the ablations (no memory, no typo repair, LLM-only), scores them against ground truth and writes the seed database, the run files the console loads and the metrics.",
    files: ["scripts/build.py", "agent/evaluate.py", "agent/llm_only.py"] },
  { id: "train", x: 300, y: 512, w: 235, h: 60, t: "Detector training", s: ["→ ONNX model for the browser"], g: "off",
    what: "Fine-tunes YOLOv8n on VisDrone drone imagery, sweeps input size and tiling (F1 52% at 640 px, 59% at 960 px, 63% at 960 px with 2×2 tiles), and exports it to ONNX. Live video runs it at 640 px for speed; uploads at 960 px. A benchmark on image patches with nothing labelled counts the objects it invents (0.21 vehicles a patch without tiles, 1.62 with them), which is why uploads tile only for people; raising the vehicle threshold to 50% cut that to 0.06, at precision 96%, for about a third fewer real vehicles found.",
    files: ["scripts/train_visdrone.py", "notebooks/train_visdrone_gpu.ipynb"] },
  { id: "learn", x: 560, y: 512, w: 235, h: 60, t: "Routine learning", s: ["→ routine baseline"], g: "off",
    what: "Simulates four weeks of patrols from the household routine and learns the per-zone, per-hour baseline the agent uses for “unusual for the hour”.",
    files: ["scripts/learn_routine.py", "config/routine_baseline.json"] },
  { id: "ci", x: 820, y: 512, w: 240, h: 60, t: "CI and deploy", s: ["→ tests, eval gate, Render"], g: "off",
    what: "Every push rebuilds, runs the tests and fails if evaluation scores drop. Render rebuilds the Docker image (dashboard + API) and deploys it on the free tier; a scheduled ping keeps it awake.",
    files: [".github/workflows/", "Dockerfile", "render.yaml"] },
];
const BY_ID = Object.fromEntries(NODES.map((n) => [n.id, n]));
const cy = (n) => n.y + n.h / 2;

function Box({ n, sel, onSelect }) {
  const on = sel === n.id;
  const dashed = n.g === "ctx";
  return (
    <g className={`arch-node g-${n.g}${on ? " on" : ""}`} role="button" tabIndex={0} aria-pressed={on} aria-label={n.t}
      onClick={() => onSelect(n.id)} onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && (e.preventDefault(), onSelect(n.id))}>
      <rect x={n.x} y={n.y} width={n.w} height={n.h} rx={4} strokeDasharray={dashed ? "5 4" : undefined} />
      {n.hot && <rect x={n.x} y={n.y} width={4} height={n.h} className="hot" />}
      <text x={n.x + 12} y={n.y + (n.h <= 50 ? 19 : 24)} className="t">{n.t}</text>
      {n.s.map((line, i) => <text key={i} x={n.x + 12} y={n.y + (n.h <= 50 ? 35 : 42) + i * 16} className="s">{line}</text>)}
      {n.rows && n.rows.map((r, i) => (
        <g key={r}>
          <line x1={n.x + 12} x2={n.x + n.w - 12} y1={n.y + 74 + i * 38} y2={n.y + 74 + i * 38} className="rowline" />
          <text x={n.x + 12} y={n.y + 98 + i * 38} className="s">{r}</text>
        </g>
      ))}
    </g>
  );
}

function Architecture({ sel, onSelect }) {
  const reduced = useReducedMotion();
  const p = BY_ID.perception, r = BY_ID.response, idx = BY_ID.index;
  // the packet: in from a source, down the chain, into the index, out to the API
  const path = [
    [205, cy(BY_ID.sim)], [230, cy(BY_ID.sim)], [230, cy(p)], [CHAIN_X, cy(p)],
    [CHAIN_X + CHAIN_W / 2, cy(p)], [CHAIN_X + CHAIN_W / 2, cy(r)],
    [482, 414], [726, 414], [805, 414], [805, 110], [926, 110],
  ];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="arch" role="group" aria-label="Vigil architecture. Select a block to read about it.">
      <defs>
        <marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0 0 L10 5 L0 10 z" className="ahead" />
        </marker>
      </defs>
      {[["Inputs", 20], ["Agent, one session per run", 248], ["Context", 520], ["Memory", 730], ["Out", 930]].map(([t, x]) => (
        <text key={t} x={x} y={28} className="col">{t}</text>
      ))}
      <rect x={248} y={44} width={234} height={404} rx={6} className="bracket" />
      <rect x={20} y={466} width={1060} height={122} rx={6} className="band" />
      <text x={40} y={494} className="col">Offline, on a laptop or in CI</text>

      {/* inputs → perception */}
      <path d={`M206 ${cy(BY_ID.sim)} H230 M206 ${cy(BY_ID.video)} H230 M206 ${cy(BY_ID.live)} H230 M230 ${cy(BY_ID.live)} V${cy(p)} H${CHAIN_X - 3}`} className="wire" markerEnd="url(#ah)" />
      {/* chain */}
      {CHAIN_Y.slice(0, -1).map((y, i) => (
        <path key={i} d={`M${CHAIN_X + CHAIN_W / 2} ${y + CH} V${CHAIN_Y[i + 1] - 2}`} className="wire" markerEnd="url(#ah)" />
      ))}
      {/* context */}
      <path d={`M520 ${cy(BY_ID.llm)} H${CHAIN_X + CHAIN_W + 4}`} className="wire soft" markerEnd="url(#ah)" />
      <path d={`M520 ${cy(BY_ID.llm) + 10} H500 V${cy(BY_ID.analyst)} H${CHAIN_X + CHAIN_W + 4}`} className="wire soft" markerEnd="url(#ah)" />
      <path d={`M520 ${cy(BY_ID.routine)} H${CHAIN_X + CHAIN_W + 4}`} className="wire soft" markerEnd="url(#ah)" />
      <path d={`M520 ${cy(BY_ID.feedback)} H${CHAIN_X + CHAIN_W + 4}`} className="wire soft" markerEnd="url(#ah)" />
      <path d={`M520 ${cy(BY_ID.vision)} H${CHAIN_X + CHAIN_W + 4}`} className="wire soft" markerEnd="url(#ah)" />
      {/* agent → index → API → console, phone */}
      <path d={`M482 414 H${idx.x - 4}`} className="wire" markerEnd="url(#ah)" />
      <text x={560} y={406} className="note">writes every frame</text>
      <path d={`M${idx.x + idx.w} 106 H926`} className="wire" markerEnd="url(#ah)" />
      <path d={`M1005 166 V192`} className="wire" markerEnd="url(#ah)" />
      <path d={`M1080 140 H1092 V337 H1084`} className="wire" markerEnd="url(#ah)" />
      {/* offline → index */}
      <path d={`M805 466 V${idx.y + idx.h + 4}`} className="wire soft" markerEnd="url(#ah)" />
      <text x={812} y={456} className="note">seed</text>

      {NODES.map((n) => <Box key={n.id} n={n} sel={sel} onSelect={onSelect} />)}

      {!reduced && (
        <motion.circle r={5} className="packet"
          animate={{ cx: path.map((q) => q[0]), cy: path.map((q) => q[1]) }}
          transition={{ duration: 6, ease: "linear", repeat: Infinity, repeatDelay: 1.2, times: path.map((_, i) => i / (path.length - 1)) }} />
      )}
    </svg>
  );
}

/* ---------------------------------------------------------------- life of a frame */

const STEPS = [
  ["Frame arrives", "perception", "A text description (simulated patrol) or a set of detector boxes (real video), with the drone’s zone, altitude, battery and state. Video frames also carry how far the drone moved since the last one."],
  ["Perception", "perception", "The frame becomes typed detections. Text: LLM with a strict schema, cached, or the typo-tolerant parser. Video: detector classes mapped to people and vehicle types, colour read from the pixels after white balance."],
  ["Telemetry check", "telemetry", "Battery, signal, geofence and altitude are checked before anything else, so a drone in trouble is flagged even on an empty frame."],
  ["Memory", "memory", "Remembered boxes are shifted by the drone’s motion, then each detection is matched to an entity: by position for video, by make, model and colour for text, by clothing for people. Arrivals, returns, moves and departures are logged with the zone and time."],
  ["Routine check", "routine", "For each arrival the agent asks how often this type of object is seen in this zone around this hour. If rarely, it logs an “unusual for the hour” insight. No alert is raised by this."],
  ["Rules", "rules", "Each observation is tested against the rules: the house rules for the simulated property, the footage rules for real video, plus any rule you wrote. Context and owner feedback can hold a rule back; the reason is recorded."],
  ["Alert manager", "alerts", "A hit opens an alert or updates the one already open for that subject. Persistent alerts escalate, minor ones resolve when the subject leaves. On video, what the vision model reports arrives here too."],
  ["Analyst and response", "analyst", "New and escalated alerts get a reason, one action and a drone command. High and critical alerts can go to a phone."],
  ["Index and notes", "index", "The frame, detections, events and alerts are written to SQLite at once. On footage, every ten seconds the log says what is in view and what it is doing; on scenarios, every ten frames the log is condensed into a note. The run summary is built from those, so cost stays flat on long footage."],
  ["Answers", "api", "Questions are answered by a tool-calling agent that can only search this index, so every answer points to the frames behind it."],
];

/* ---------------------------------------------------------------- four ways in */

const FLOWS = [
  ["Saved runs", "What the console shows by default, ready instantly.", ["Scenario YAML", "build.py runs the agent", "Seed database, run files, metrics", "Console replays them"]],
  ["Video file", "A drone clip, analysed whole.", ["Sampled at a frame a second, detected in the browser", "Frames sent to the server as one job", "Vision model looks when something changes", "Report, one sentence, replay with the map"]],
  ["Live video", "A camera or screen, analysed as it plays.", ["Detectors box every object, every pass", "A frame a second to the agent: logs and alerts", "A keyframe every few seconds to the vision model", "Stop: saved as a run; replay it recorded or live"]],
  ["Live on the server", "The agent working in real time.", ["Replay: Live on the server", "GET /api/stream", "One frame processed per tick", "Server-sent event updates map, log, alerts"]],
  ["Questions", "About any run, or about Vigil itself.", ["Ask", "Gemini or Groq picks tools", "Search frames, alerts, visitors, or the built-in guide", "Answer with cited frames or guide sections; no key → rule-based router"]],
];

const STACK = [
  ["Agent", "Python 3.11, Pydantic, YAML rules", "Readable, testable, no framework lock-in"],
  ["Language models", "Gemini and Groq free tiers, OpenAI-compatible client", "Fallback chain and a response cache; works with no key at all"],
  ["Detection", "YOLOv8n fine-tuned on VisDrone + YOLO-World watch list, ONNX Runtime Web", "Runs in the visitor’s browser, so the free server needs no GPU"],
  ["Vision model", "NVIDIA Nemotron VL via OpenRouter, Gemini Flash, Groq vision", "Sees fire and context the detectors cannot; called on events, cached, quota-aware"],
  ["Storage", "SQLite with FTS5", "One file, full-text search, sub-millisecond queries at this scale"],
  ["API", "FastAPI, server-sent events, slowapi rate limits", "Streaming without websockets; safe on a shared demo"],
  ["Dashboard", "React, Vite, Framer Motion, three.js", "Static files for saved runs, so it works while the server wakes"],
  ["Hosting", "Render free web service (Docker), GitHub Actions", "Tests and an evaluation gate on every push"],
];

export default function How() {
  const [sel, setSel] = useState("memory");
  useEffect(() => { document.documentElement.dataset.time = "day"; document.title = "How Vigil works"; }, []);
  const n = BY_ID[sel];
  const pick = (id) => {
    setSel(id);
    document.getElementById("arch")?.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  };
  return (
    <div className="grain" style={{ minHeight: "100vh" }}>
      <nav className="topbar" style={{ position: "sticky" }}>
        <Link to="/" className="brand" style={{ color: "var(--ink)", "--mark-fill": "var(--paper)" }}><Mark size={24} /> Vigil</Link>
        <span style={{ marginLeft: "auto", display: "flex", gap: 10 }}>
          <Link className="btn small ghost" to="/console/evaluation">Evaluation</Link>
          <Link className="btn small" to="/console">Open the console</Link>
        </span>
      </nav>
      <main className="page" style={{ maxWidth: 1180, margin: "0 auto", position: "relative", zIndex: 2 }}>
        <h1 className="d-1" style={{ margin: "40px 0 18px", maxWidth: "11ch" }}>How a frame becomes a decision</h1>
        <p className="lede">One agent pipeline runs in three places: offline, to build the saved runs and score them; on the server, for uploaded videos, live video, live streams and your typed frames; and behind every answer in Ask.
          Rules decide alerts, memory supplies the facts, and language and vision models describe, explain and report what they see.</p>

        <section id="arch" className="sheet" style={{ marginTop: 48, scrollMarginTop: 80 }}>
          <div style={{ display: "flex", alignItems: "baseline", gap: 16, flexWrap: "wrap" }}>
            <h2 className="d-2" style={{ margin: "0 0 6px" }}>Architecture</h2>
            <span className="muted">Select any block to see what it does and where it lives.</span>
          </div>
          <p className="small muted arch-hint">Scroll sideways to see the whole drawing.</p>
          <div className="arch-scroll"><Architecture sel={sel} onSelect={setSel} /></div>
          <AnimatePresence mode="wait">
            <motion.div key={n.id} className="arch-detail" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.18 }}
              aria-live="polite">
              <h3 className="d-3" style={{ margin: 0 }}>{n.t}</h3>
              <p style={{ margin: 0 }}>{n.what}</p>
              <p className="files">{n.files.map((f) => <code key={f}>{f}</code>)}</p>
            </motion.div>
          </AnimatePresence>
        </section>

        <section className="sheet" style={{ marginTop: 56 }}>
          <h2 className="d-2" style={{ margin: "0 0 6px" }}>The life of one frame</h2>
          <p className="muted" style={{ margin: 0, maxWidth: "70ch" }}>The same ten steps run for every frame, in this order, whether it comes from a scenario, a video or a live stream. About 0.3 ms per frame without language models.</p>
          <ol className="frame-steps">
            {STEPS.map(([t, node, d], i) => (
              <li key={t}>
                <span className="num">{i + 1}</span>
                <div>
                  <h3 className="d-4" style={{ margin: "0 0 4px" }}>{t}</h3>
                  <p style={{ margin: 0 }}>{d}</p>
                  <button className="link-btn" onClick={() => pick(node)}>Find {BY_ID[node].t} on the diagram</button>
                </div>
              </li>
            ))}
          </ol>
        </section>

        <section className="sheet" style={{ marginTop: 56 }}>
          <h2 className="d-2" style={{ margin: "0 0 18px" }}>Five ways in</h2>
          <div className="flows">
            {FLOWS.map(([t, why, steps]) => (
              <div key={t} className="flow">
                <div><h3 className="d-4" style={{ margin: 0 }}>{t}</h3><p className="small muted" style={{ margin: "2px 0 0" }}>{why}</p></div>
                <ol>{steps.map((s) => <li key={s}>{s}</li>)}</ol>
              </div>
            ))}
          </div>
        </section>

        <section className="sheet" style={{ marginTop: 56 }}>
          <h2 className="d-2" style={{ margin: "0 0 14px" }}>Built to run free</h2>
          <div className="split" style={{ alignItems: "start" }}>
            <div style={{ display: "grid", gap: 14 }}>
              <p style={{ margin: 0 }}>Expensive work happens offline: model calls are cached in the repository, the detector is trained once and runs in your browser, and the saved runs are static files.
                The free server only does the cheap work: tracking, rules, the index and answers; the vision model is a free API, called only when the footage changes.</p>
              <p style={{ margin: 0 }}>When the free LLM quota runs out, every stage falls back to deterministic code: the parser, fact-based explanations and a query router. Answers say which one produced them.</p>
              <p style={{ margin: 0 }}>At fleet scale the design becomes one queue per drone, stateless workers keyed by property, tracker state in Redis and Postgres instead of SQLite. One worker already handles about 1,400 frames a second.</p>
            </div>
            <table className="table">
              <thead><tr><th>Layer</th><th>Choice</th><th>Why</th></tr></thead>
              <tbody>{STACK.map(([a, b, c]) => <tr key={a}><td>{a}</td><td>{b}</td><td className="muted">{c}</td></tr>)}</tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
