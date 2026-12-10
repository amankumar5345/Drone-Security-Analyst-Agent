import { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { useData } from "../../lib/data";
import { Counter, Skeleton } from "../../components/ui";

const ALL_MODES = [
  ["agent", "Vigil (memory + rules)"],
  ["hybrid", "Vigil + LLM perception and analyst"],
  ["llm_only", "LLM decides alone"],
  ["agent_no_fuzzy", "Vigil without typo repair"],
  ["baseline", "Same rules, no memory"],
];

function Bars({ metric, label, split, better = "high", fmt = (v) => `${Math.round(v * 100)}%`, max = 1 }) {
  const { metrics } = useData();
  const MODES = ALL_MODES.filter(([m]) => metrics.modes[m] && !metrics.modes[m].pending);
  const vals = MODES.map(([m]) => metrics.modes[m]?.[split]?.[metric] ?? null);
  const best = better === "high" ? Math.max(...vals) : Math.min(...vals);
  const worst = better === "high" ? Math.min(...vals) : Math.max(...vals);
  const top = Math.max(max, ...vals);
  return (
    <div>
      <h3 className="d-4" style={{ margin: "0 0 8px" }}>{label}</h3>
      {MODES.map(([m, name], i) => (
        <div className="barrow" key={m}>
          <span className="small">{name}</span>
          <div className="track2">
            <motion.div className={`fill ${vals[i] === best ? "best" : vals[i] === worst ? "worst" : ""}`}
              initial={{ width: 0 }} whileInView={{ width: `${((vals[i] ?? 0) / (top || 1)) * 100}%` }} viewport={{ once: true }}
              transition={{ duration: 0.8, delay: i * 0.1 }} />
          </div>
          <span className="num" style={{ fontSize: 18, textAlign: "right" }}>{vals[i] == null ? "–" : fmt(vals[i])}</span>
        </div>
      ))}
    </div>
  );
}

export default function Evaluation() {
  const { metrics, index } = useData();
  if (!metrics || !index) return <div className="page"><Skeleton h={400} /></div>;
  const a = metrics.modes.agent, b = metrics.modes.baseline;
  const titles = Object.fromEntries(index.scenarios.map((s) => [s.id, s.title]));
  const scenarios = Object.entries(metrics.per_scenario).filter(([id]) => metrics.splits?.[id] !== "video");

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Evaluation</h1>
          <p className="lede">Every scenario carries hand-written ground truth: which alerts should fire, where and when, and how many visits each vehicle made.
            Eight scenarios were used while building. Five held-out scenarios were written separately: one before any tuning, four after the first weakness was found.</p>
        </div>
      </div>

      <div className="stats" data-tour="eval" style={{ marginBottom: 40 }}>
        <div className="big-metric"><span className="num"><Counter value={a.dev.f1 * 100} />%</span><span className="label">Alert F1, development scenarios</span></div>
        <div className="big-metric"><span className="num"><Counter value={a.heldout ? a.heldout.f1 * 100 : null} />%</span><span className="label">Alert F1, held-out scenarios</span></div>
        <div className="big-metric"><span className="num"><Counter value={b.dev.f1 * 100} />%</span><span className="label">Without memory</span></div>
        <div className="big-metric"><span className="num"><Counter value={a.p50_ms_per_frame} decimals={2} /></span><span className="label">Milliseconds per frame</span></div>
      </div>

      <div className="split" style={{ alignItems: "start", gap: 48 }}>
        <div style={{ display: "grid", gap: 28 }}>
          <Bars metric="precision" label="Precision: alerts that were right" split="dev" />
          <Bars metric="recall" label="Recall: real incidents caught" split="dev" />
          <Bars metric="false_alerts_per_hour" label="False alerts per hour of footage" split="dev" better="low" fmt={(v) => v.toFixed(2)} max={0.5} />
          <Bars metric="f1" label="F1 on the held-out scenarios" split="heldout" />
        </div>
        <div className="prose">
          <h2 className="d-3" style={{ marginTop: 0 }}>What the numbers say</h2>
          <p><strong>Memory carries the design.</strong> With the tracker switched off, the same rules cannot measure how long someone stays,
            so loitering is missed, and the return of the blue pickup looks like a stranger. Every frame also re-raises the same alert,
            which is where the false alerts come from.</p>
          <p><strong>Typo repair matters on noisy input.</strong> Without it the parser misses “prson near gat”, the loiterer’s first minutes are lost
            and the alert never fires in that scenario.</p>
          <p><strong>The first held-out set found a real weakness.</strong> A courier waiting at the gate at 22:51 was flagged as loitering.
            The fix is a context rule: loitering is suppressed only when the person is a courier <em>and</em> a delivery van is on site.
            A second held-out set, written before the fix, checks both sides: a “courier” at 01:10 with no van must still raise an alert,
            and a real delivery with the van in the visitor bay must not.</p>
          <p className="muted"><strong>Honest limits.</strong> Thirteen scenarios is a small test set. The second held-out set was written knowing the weakness,
            so it is a targeted check of the fix rather than an unbiased estimate. Read the scores as regression checks; the per-scenario table shows every error.</p>
        </div>
      </div>

      <ThreeWay metrics={metrics} />
      <Detector />
      <VisDrone />
      <Iterations history={metrics.history || []} />
      <Scale />

      <section className="sheet" style={{ marginTop: 44 }}>
        <h2 className="d-3" style={{ margin: "0 0 12px" }}>Per scenario</h2>
        <div style={{ overflowX: "auto" }}>
          <table className="table">
            <thead><tr><th>Scenario</th><th>Set</th><th>Expected alerts</th><th>Vigil: right, wrong, missed</th><th>No memory: right, wrong, missed</th><th>Visit counts</th></tr></thead>
            <tbody>
              {scenarios.map(([id, m]) => {
                const ag = m.agent, bl = m.baseline;
                const vis = ag.entity_checks.length ? ag.entity_checks.map((c) => `${c.match} ${c.got}/${c.expected}`).join(", ") : "–";
                return (
                  <tr key={id}>
                    <td style={{ fontWeight: 600 }}>{titles[id] || id}</td>
                    <td>{metrics.splits?.[id] === "heldout" ? "Held-out" : "Development"}</td>
                    <td>{ag.tp + ag.fn}</td>
                    <td><span style={{ color: "var(--clear)" }}>{ag.tp}</span>, <span style={{ color: ag.fp ? "var(--heat-high)" : undefined }}>{ag.fp}</span>, <span style={{ color: ag.fn ? "var(--heat-high)" : undefined }}>{ag.fn}</span>
                      {ag.false_alerts.length > 0 && <div className="small muted">False: {ag.false_alerts.map((f) => f.text).join(" ")}</div>}</td>
                    <td>{bl.tp}, {bl.fp}, {bl.fn}</td>
                    <td className="small">{vis}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="small muted">Built {metrics.generated_at}. {metrics.llm_calls} LLM calls; the whole evaluation runs in {metrics.build_seconds} s without any API key.</p>
      </section>
    </div>
  );
}

function ThreeWay({ metrics }) {
  const pending = metrics.modes.llm_only?.pending;
  return (
    <section className="sheet" style={{ marginTop: 44 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>Should the LLM decide alerts?</h2>
      <p className="muted" style={{ margin: "0 0 16px", maxWidth: "75ch" }}>Three designs on the same scenarios and ground truth: readable rules with memory (Vigil), the same plus an LLM for perception
        and explanations (hybrid), and an LLM that reads the frames in windows, keeps its own notes and decides every alert itself.</p>
      {pending ? (
        <div className="empty" style={{ maxWidth: 820 }}>
          <h3 className="d-4">The two LLM columns run once free keys are set</h3>
          <p className="muted" style={{ margin: 0 }}>Add a free Gemini key (and optionally Groq) to <code>.env</code>, then run the command below on a laptop. Every model answer is cached in the
            repository, so the numbers appear here after the next deploy and re-running costs nothing.</p>
          <pre className="code">{`python scripts/check_providers.py
python scripts/build.py --llm`}</pre>
        </div>
      ) : (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 32 }}>
          <Bars metric="f1" label="F1, development" split="dev" />
          <Bars metric="f1" label="F1, held-out" split="heldout" />
          <Bars metric="false_alerts_per_hour" label="False alerts per hour" split="dev" better="low" fmt={(v) => v.toFixed(2)} max={0.5} />
        </div>
      )}
    </section>
  );
}

function Iterations({ history }) {
  if (!history.length) return null;
  return (
    <section className="sheet" style={{ marginTop: 44 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>How the agent improved</h2>
      <p className="muted" style={{ margin: "0 0 14px" }}>Each change is measured on the same scenarios before and after.</p>
      <table className="table">
        <thead><tr><th>Version</th><th>Development F1</th><th>Held-out F1</th><th>False alerts left</th></tr></thead>
        <tbody>
          {history.map((h) => (
            <tr key={h.label}>
              <td style={{ fontWeight: 600 }}>{h.label}</td>
              <td className="num" style={{ fontSize: 18 }}>{Math.round(h.dev.f1 * 100)}%</td>
              <td className="num" style={{ fontSize: 18 }}>{Math.round(h.heldout.f1 * 100)}%</td>
              <td className="small">{Object.values(h.errors || {}).flat().join(" ") || "None"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

function Scale() {
  const [d, setD] = useState(null);
  useEffect(() => { fetch("/data/scale.json").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null)); }, []);
  if (!d) return null;
  const top = d.rows.at(-1);
  const f = d.finding;
  const maxMs = f ? Math.max(...Object.values(f.before_ms)) : 1;
  return (
    <section className="sheet" style={{ marginTop: 44 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>A full day, up to twenty drones</h2>
      <p className="muted" style={{ margin: "0 0 18px", maxWidth: "75ch" }}>Each drone sends a frame a minute for 24 hours: commutes, deliveries, visitors and a few night incidents.
        A single Python worker with deterministic perception processes {top.frames.toLocaleString()} frames ({top.footage_hours} hours of footage) in {top.seconds} s.</p>
      <div className="stats" style={{ marginBottom: 22 }}>
        <div><span className="num">{Math.round(top.frames_per_second).toLocaleString()}</span><span className="small muted">Frames per second, one worker</span></div>
        <div><span className="num">{top.peak_memory_mb} MB</span><span className="small muted">Peak memory, flat as drones grow</span></div>
        <div><span className="num">{(top.analyst_llm_calls / top.drones).toFixed(1)}</span><span className="small muted">LLM analyst calls per drone per day</span></div>
        <div><span className="num">{(top.db_mb / top.drones).toFixed(2)} MB</span><span className="small muted">Index size per drone per day</span></div>
      </div>
      <div style={{ overflowX: "auto" }}>
        <table className="table">
          <thead><tr><th>Drones</th><th>Frames</th><th>Time</th><th>Frames / s</th><th>Peak memory</th><th>Index size</th><th>Alerts</th><th>Analyst LLM calls</th><th>Unique descriptions (cached perception calls)</th><th>Search by object</th></tr></thead>
          <tbody>
            {d.rows.map((r) => (
              <tr key={r.drones}>
                <td style={{ fontWeight: 600 }}>{r.drones}</td><td>{r.frames.toLocaleString()}</td><td>{r.seconds} s</td><td>{Math.round(r.frames_per_second).toLocaleString()}</td>
                <td>{r.peak_memory_mb} MB</td><td>{r.db_mb} MB</td><td>{r.alerts}</td><td>{r.analyst_llm_calls}</td><td>{r.perception_llm_calls_cached}</td><td>{r.query_ms.by_object} ms</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {f && (
        <div className="split" style={{ marginTop: 26, alignItems: "start" }}>
          <div>
            <h3 className="d-4" style={{ margin: "0 0 6px" }}>{f.title}</h3>
            <p className="muted" style={{ margin: 0 }}>{f.detail}</p>
          </div>
          <div>
            {Object.keys(f.before_ms).map((k) => (
              <div key={k} style={{ marginBottom: 10 }}>
                <p className="small" style={{ margin: "0 0 4px" }}>{k} drone{k === "1" ? "" : "s"}</p>
                {[["Before", f.before_ms[k], "worst"], ["After", f.after_ms[k], "best"]].map(([l, v, c]) => (
                  <div className="barrow" key={l} style={{ padding: "2px 0" }}>
                    <span className="small muted">{l}</span>
                    <div className="track2"><motion.div className={`fill ${c}`} initial={{ width: 0 }} whileInView={{ width: `${Math.max(1, (v / maxMs) * 100)}%` }} viewport={{ once: true }} transition={{ duration: 0.7 }} /></div>
                    <span className="num" style={{ fontSize: 16, textAlign: "right" }}>{v} ms</span>
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      )}
      <p className="small muted" style={{ marginTop: 14 }}>The agent is per-property state, so scaling out means one worker per group of drones behind a queue; with deterministic perception one worker keeps up with roughly
        {" "}{Math.round(top.frames_per_second).toLocaleString()} drones sending a frame every second; with LLM perception the cached calls, not the agent, set the limit. LLM calls grow with alerts, not with frames.</p>
    </section>
  );
}

const pct = (v) => (v == null ? "–" : `${Math.round(v * 100)}%`);

function VisDrone() {
  const { index } = useData();
  const [d, setD] = useState(undefined);
  useEffect(() => {
    if (!index) return;
    if (!index.has_visdrone_eval) { setD(null); return; }       // not run yet: show how to run it
    fetch("/data/visdrone_eval.json").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null));
  }, [index]);
  if (d === undefined) return null;
  const t = d?.tracking, det = d?.detection, td = d?.tracking_detector;
  return (
    <section className="sheet" style={{ marginTop: 44 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>Real drone footage: VisDrone</h2>
      <p className="muted" style={{ margin: "0 0 16px", maxWidth: "78ch" }}>
        VisDrone-VID is real aerial video with every vehicle and person boxed and given a persistent identity across frames.
        That makes it possible to test the two things hand-written scenarios cannot: whether the agent’s memory keeps one identity per
        real object, and how well an off-the-shelf detector sees from a drone.</p>
      {!t && !det && !td && (
        <div className="empty" style={{ maxWidth: 860 }}>
          <h3 className="d-4">Run the free GPU notebook to fill this in</h3>
          <p className="muted" style={{ margin: 0 }}>notebooks/train_visdrone_gpu.ipynb on Kaggle or Colab downloads the videos and scores tracking with true boxes and with the detector.
            Or, on a laptop, download VisDrone2019-VID-val (1.49 GB) from github.com/VisDrone/VisDrone-Dataset, unzip it into data/, then:</p>
          <pre className="code">{`python scripts/visdrone.py track-eval  --root data/VisDrone2019-VID-val
python scripts/visdrone.py detect-eval --root data/VisDrone2019-VID-val      # needs: pip install ultralytics
python scripts/visdrone.py convert     --root data/VisDrone2019-VID-val --seq <sequence> --zone parking --start 23:40
python scripts/build.py`}</pre>
        </div>
      )}
      {t && (
        <>
          <h3 className="d-4" style={{ margin: "8px 0 6px" }}>Does memory keep one identity per real object?</h3>
          <p className="small muted" style={{ margin: "0 0 10px" }}>Perception is replaced by the ground-truth boxes, so these numbers measure the tracker alone. {t.rows[0]?.sequences} sequences.</p>
          <div style={{ overflowX: "auto" }}>
            <table className="table">
              <thead><tr><th>Tracker</th><th>Frames per second sampled</th><th>Real objects</th><th>Identities created</th><th>Identity switches</th><th>Coverage</th><th>Purity</th><th>Identity F1</th></tr></thead>
              <tbody>
                {t.rows.map((r) => (
                  <tr key={r.tracker + r.sample_fps}>
                    <td style={{ fontWeight: 600 }}>{r.tracker}</td><td>{r.sample_fps}</td><td>{r.real_objects.toLocaleString()}</td>
                    <td>{r.identities.toLocaleString()}</td><td>{r.id_switches.toLocaleString()}</td>
                    <td>{pct(r.coverage)}</td><td>{pct(r.purity)}</td><td className="num" style={{ fontSize: 18 }}>{pct(r.identity_f1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">Coverage: share of each real object’s boxes that carry its main identity. Purity: share of each identity’s boxes that belong to one real object.</p>
        </>
      )}
      {td && (
        <>
          <h3 className="d-4" style={{ margin: "22px 0 6px" }}>The whole chain: detector, then memory</h3>
          <p className="small muted" style={{ margin: "0 0 10px" }}>{td.perception}{td.camera_motion ? ", with the drone’s own movement compensated" : ""}. Identity is scored only on objects the detector found.</p>
          <div style={{ overflowX: "auto" }}>
            <table className="table">
              <thead><tr><th>Tracker</th><th>Frames per second sampled</th><th>Objects found</th><th>Identity switches</th><th>Coverage</th><th>Purity</th><th>Identity F1</th></tr></thead>
              <tbody>
                {td.rows.map((r) => (
                  <tr key={r.tracker + r.sample_fps}>
                    <td style={{ fontWeight: 600 }}>{r.tracker}</td><td>{r.sample_fps}</td><td>{pct(r.detection_recall)}</td>
                    <td>{r.id_switches.toLocaleString()}</td><td>{pct(r.coverage)}</td><td>{pct(r.purity)}</td>
                    <td className="num" style={{ fontSize: 18 }}>{pct(r.identity_f1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {det && (
        <>
          <h3 className="d-4" style={{ margin: "22px 0 6px" }}>How well does a standard detector see from a drone?</h3>
          <p className="small muted" style={{ margin: "0 0 10px" }}>{det.model} at {det.imgsz} px, confidence {det.conf}, match at IoU {det.iou}. Small means under 32 × 32 pixels.</p>
          <table className="table">
            <thead><tr><th>Objects</th><th>Precision</th><th>Recall</th><th>Found</th><th>Missed</th><th>False</th></tr></thead>
            <tbody>
              {Object.entries(det.rows).map(([k, r]) => (
                <tr key={k}><td style={{ fontWeight: k === "all" ? 600 : 400 }}>{k.replace("/", ", ")}</td><td>{pct(r.precision)}</td><td>{pct(r.recall)}</td><td>{r.tp}</td><td>{r.fn}</td><td>{r.fp}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {(t || det) && <p className="small muted" style={{ marginTop: 10 }}>Data: {d.credit}. Used for evaluation; see the dataset’s terms before publishing frames.</p>}
    </section>
  );
}

const CFG_LABEL = (r) => `${r.imgsz} px${r.tiles ? ` + ${r.tiles[0]}×${r.tiles[1]} tiles` : ""}`;

function DetectorSweep({ sweep }) {
  const [modes, setModes] = useState(null);
  useEffect(() => { fetch("/models/yolo-visdrone/meta.json").then((r) => r.json()).then((m) => setModes(m)).catch(() => {}); }, []);
  const used = (r) => {
    if (!modes?.modes || r.imgsz !== modes.imgsz) return null;
    return Object.entries(modes.modes).find(([, m]) => JSON.stringify(m.tiles) === JSON.stringify(r.tiles))?.[0] || null;
  };
  const best = Math.max(...sweep.results.map((r) => r.rows.all.f1));
  return (
    <>
      <h3 className="d-4" style={{ margin: "26px 0 6px" }}>Same model, different ways of looking</h3>
      <p className="small muted" style={{ margin: "0 0 10px", maxWidth: "80ch" }}>
        Small objects shrink below a few pixels when a 1360 px frame is squeezed into the model. Running it at a larger size, or on
        overlapping tiles merged back together, lets it see them closer to real size. Each setting below uses the threshold that scored best on
        the same {sweep.images} validation images; time is per image on this 2-core CPU.</p>
      <div style={{ overflowX: "auto" }}>
        <table className="table">
          <thead><tr><th>Setting</th><th>Time</th><th>Threshold</th><th>Precision</th><th>Recall</th><th>Small objects found</th><th>People found</th><th>F1</th><th>In the app</th></tr></thead>
          <tbody>
            {sweep.results.map((r) => {
              const u = used(r);
              return (
                <tr key={r.config} style={u ? { background: "var(--paper-2)" } : undefined}>
                  <td style={{ fontWeight: 600 }}>{CFG_LABEL(r)}</td><td>{r.ms_per_image} ms</td><td>{r.best_conf}</td>
                  <td>{pct(r.rows.all.precision)}</td><td>{pct(r.rows.all.recall)}</td><td>{pct(r.rows["all/small"]?.recall)}</td>
                  <td>{pct(r.rows.person?.recall)}</td>
                  <td className="num" style={{ fontSize: 18, color: r.rows.all.f1 === best ? "var(--clear)" : undefined }}>{pct(r.rows.all.f1)}</td>
                  <td>{u ? (u === "fast" ? "Fast mode" : "Thorough mode") : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="small muted">The browser also now runs the model on the full-resolution video frame. Before this, frames were shrunk to 512 px first,
        smaller than the model was measured at.</p>
    </>
  );
}

function MoreTraining({ tr, before, after }) {
  return (
    <>
      <h3 className="d-4" style={{ margin: "26px 0 6px" }}>Training longer, on more images</h3>
      <p className="small muted" style={{ margin: "0 0 10px", maxWidth: "80ch" }}>
        The model above was trained further on {tr.train_images.toLocaleString()} images for {tr.hours} hours on the same CPU, at a lower learning rate.
        Same validation images, same 640 px setting, threshold 0.25.</p>
      {after ? (
        <table className="table" style={{ maxWidth: 720 }}>
          <thead><tr><th></th><th>Precision</th><th>Recall</th><th>Small objects found</th><th>People found</th><th>F1</th></tr></thead>
          <tbody>
            {[["Before", before], ["After", after]].map(([l, x]) => x && (
              <tr key={l}><td style={{ fontWeight: 600 }}>{l}</td><td>{pct(x.all.precision)}</td><td>{pct(x.all.recall)}</td>
                <td>{pct(x["all/small"]?.recall)}</td><td>{pct(x.person?.recall)}</td><td className="num" style={{ fontSize: 18 }}>{pct(x.all.f1)}</td></tr>
            ))}
          </tbody>
        </table>
      ) : <p className="muted">Results appear here when the run is measured.</p>}
    </>
  );
}

function Detector() {
  const [d, setD] = useState(undefined);
  useEffect(() => { fetch("/data/detector.json").then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null)); }, []);
  if (!d?.baseline) return null;
  const b = d.baseline.rows, f = d.finetuned?.rows, tr = d.training;
  const groups = [["all", "All objects"], ["person", "People"], ["vehicle", "Vehicles"], ["all/small", "Small (under 32 px)"], ["all/medium", "Medium"], ["all/large", "Large"]];
  const Row = ({ label, base, tuned }) => (
    <div style={{ marginBottom: 12 }}>
      <p className="small" style={{ margin: "0 0 4px", fontWeight: 600 }}>{label}</p>
      {[["Standard YOLOv8n (COCO)", base, "worst"], ["Fine-tuned on VisDrone", tuned, "best"]].map(([l, v, c]) => v != null && (
        <div className="barrow" key={l} style={{ padding: "2px 0", gridTemplateColumns: "190px minmax(0,1fr) 56px" }}>
          <span className="small muted">{l}</span>
          <div className="track2"><motion.div className={`fill ${c}`} initial={{ width: 0 }} whileInView={{ width: `${Math.max(1, v * 100)}%` }} viewport={{ once: true, amount: 0 }} transition={{ duration: 0.8 }} /></div>
          <span className="num" style={{ fontSize: 17, textAlign: "right" }}>{Math.round(v * 100)}%</span>
        </div>
      ))}
    </div>
  );
  return (
    <section className="sheet" style={{ marginTop: 44 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>Teaching the detector to see from a drone</h2>
      <p className="muted" style={{ margin: "0 0 18px", maxWidth: "78ch" }}>
        Standard detectors are trained on photos taken at eye level. From a drone, people and cars are a few pixels wide.
        YOLOv8n was fine-tuned on VisDrone-DET and compared with the standard model on the same {d.baseline.images} validation
        images it never trained on (IoU 0.5, people and vehicles).</p>
      <div className="split" style={{ alignItems: "start", gap: 48 }}>
        <div>
          <h3 className="d-4" style={{ margin: "0 0 10px" }}>Recall: share of real objects found</h3>
          {groups.map(([k, l]) => <Row key={k} label={l} base={b[k]?.recall} tuned={f?.[k]?.recall} />)}
        </div>
        <div>
          <h3 className="d-4" style={{ margin: "0 0 10px" }}>Precision: share of detections that were right</h3>
          {groups.slice(0, 3).map(([k, l]) => <Row key={k} label={l} base={b[k]?.precision} tuned={f?.[k]?.precision} />)}
          {tr && (
            <table className="table" style={{ marginTop: 14 }}>
              <tbody>
                <tr><td className="muted">Training data</td><td>{tr.train_images.toLocaleString()} VisDrone-DET images (random sample of 6,471)</td></tr>
                <tr><td className="muted">Schedule</td><td>{tr.epochs} epochs at {tr.imgsz} px, from the COCO weights</td></tr>
                <tr><td className="muted">Hardware</td><td>{tr.device === "cpu" ? `2 CPU cores, no GPU, ${tr.hours} hours` : `GPU, ${tr.hours} hours`}</td></tr>
                {tr.map50_10class && (
                  <tr><td className="muted">mAP50 by epoch (10 classes)</td><td>
                    <span style={{ display: "inline-flex", alignItems: "flex-end", gap: 3, height: 34, verticalAlign: "middle", marginRight: 10 }}>
                      {tr.map50_10class.map((v, i) => <motion.span key={i} title={`Epoch ${i + 1}: ${v}`} initial={{ height: 0 }} whileInView={{ height: `${(v / 0.25) * 100}%` }} viewport={{ once: true }}
                        transition={{ delay: i * 0.05 }} style={{ display: "block", width: 8, background: i === tr.map50_10class.length - 1 ? "var(--clear)" : "var(--ink-2)", borderRadius: 1 }} />)}
                    </span>
                    {tr.map50_10class[0]} to {tr.map50_10class.at(-1)}
                  </td></tr>
                )}
                {tr.note && <tr><td className="muted">Note</td><td className="small">{tr.note}</td></tr>}
                <tr><td className="muted">In the app</td><td>Exported to ONNX (13 MB) and run in your browser at 960 px on full-resolution frames, in Fast or Thorough mode</td></tr>
              </tbody>
            </table>
          )}
          {!f && <p className="muted">Fine-tuning is running; its numbers appear here when it finishes.</p>}
        </div>
      </div>
      {d.sweep && <DetectorSweep sweep={d.sweep} />}
      {d.training_more && <MoreTraining tr={d.training_more} before={f} after={d.finetuned_more?.rows} />}
      <p className="small muted" style={{ marginTop: 10 }}>
        A short CPU fine-tune on part of the data, so this is a floor, not a ceiling: the same script on a free GPU with all 6,471 images and more
        epochs should do better. Size buckets show recall only, because a false detection has no ground-truth size.
        Data: VisDrone (Zhu et al., AISKYEYE). Model: Ultralytics YOLOv8n (AGPL-3.0).</p>
    </section>
  );
}
