import { motion } from "framer-motion";
import { useData } from "../../lib/data";
import { Counter, Skeleton } from "../../components/ui";

const MODES = [
  ["agent", "Vigil (memory + rules)"],
  ["agent_no_fuzzy", "Vigil without typo repair"],
  ["baseline", "Same rules, no memory"],
];

function Bars({ metric, label, split, better = "high", fmt = (v) => `${Math.round(v * 100)}%`, max = 1 }) {
  const { metrics } = useData();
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
            Seven scenarios were used while building; two were written afterwards and never tuned on.</p>
        </div>
      </div>

      <div className="stats" style={{ marginBottom: 40 }}>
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
            so loitering is missed, and the 13:52 return of the blue pickup looks like a stranger. Every frame also re-raises the same alert,
            which is where the false alerts come from.</p>
          <p><strong>Typo repair matters on noisy input.</strong> Without it the parser misses “prson near gat”, the loiterer’s first minutes are lost
            and the alert never fires in that scenario.</p>
          <p><strong>The held-out set found a real weakness.</strong> A courier in uniform waiting at the gate at 22:51 was flagged as loitering.
            The rules have no idea that a delivery van is parked right there. That is exactly the context an LLM analyst could weigh,
            and the next thing to fix.</p>
          <p className="muted"><strong>Honest limits.</strong> Nine scenarios is a small test set, and the development seven were written by the same person who tuned the rules.
            Read the development score as a regression check and the held-out score as the real estimate.</p>
          {metrics.modes.hybrid?.pending && (
            <p className="muted">The LLM-assisted mode is measured with <code>python scripts/build.py --llm</code> once free Gemini or Groq keys are set; results are cached so a rebuild costs nothing.</p>
          )}
        </div>
      </div>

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
