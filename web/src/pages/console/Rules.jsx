/* Rules: write one in plain English, test any change on every saved scenario before it goes live,
   and switch your own rules on or off. The agent server does the drafting and the testing. */
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { api, useData } from "../../lib/data";
import { hhmm, sevColor, zoneLabel } from "../../lib/format";
import { Sev } from "../../components/ui";

const EXAMPLES = [
  "Alert me if anyone is near the shed after 9 pm",
  "Tell me when a red truck comes back",
  "An unknown car parked in visitor parking between 10 pm and 6 am",
  "Someone standing at the main gate for more than 5 minutes at night, urgent",
];
const pct = (v) => `${Math.round(v * 100)}%`;

function Delta({ label, a, b }) {
  const d = Math.round((b - a) * 100);
  return (
    <div className="delta">
      <span className="small muted">{label}</span>
      <span className="num" style={{ fontSize: 26 }}>{pct(b)}</span>
      <span className="small" style={{ color: d === 0 ? "var(--muted)" : d > 0 ? "var(--clear)" : "var(--heat-high)" }}>
        {d === 0 ? "no change" : `${d > 0 ? "+" : ""}${d} points (was ${pct(a)})`}</span>
    </div>
  );
}

export function WhatIf({ res, isNew }) {
  return (
    <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="whatif">
      <p style={{ margin: "0 0 12px", fontSize: 17 }}>
        On the {res.scenarios} saved scenarios this {isNew ? "rule would add" : "change would add"} <strong>{res.added}</strong> alert{res.added === 1 ? "" : "s"}
        {res.removed ? <> and remove <strong>{res.removed}</strong></> : null}. Tested in {res.ms} ms.</p>
      <div className="deltas">
        <Delta label="Precision" a={res.before.precision} b={res.after.precision} />
        <Delta label="Recall" a={res.before.recall} b={res.after.recall} />
        <Delta label="F1" a={res.before.f1} b={res.after.f1} />
      </div>
      {isNew && res.added > 0 && (
        <p className="small muted" style={{ margin: "10px 0 0" }}>Scores are against the hand-written answers, which don’t know about your new rule,
          so its alerts count as extra. What matters is that recall stays the same: nothing that should alert was lost.</p>
      )}
      {res.changes.length > 0 && (
        <div style={{ marginTop: 14 }}>
          {res.changes.map((c) => (
            <div key={c.scenario} className="whatif-run">
              <Link to={`/console/replay?run=${c.scenario}`} className="t">{c.title}</Link>
              {c.added.map((a, i) => (
                <p key={`a${i}`} className="whatif-alert" style={{ "--c": sevColor(a.severity) }}>
                  <span className="tag add">{a.expected ? "Correct alert" : "New alert"}</span> {hhmm(a.at)} {a.text}</p>
              ))}
              {c.removed.map((a, i) => (
                <p key={`r${i}`} className="whatif-alert" style={{ "--c": sevColor(a.severity) }}>
                  <span className={`tag ${a.expected ? "lost" : "gone"}`}>{a.expected ? "Correct alert lost" : "False alarm gone"}</span> {hhmm(a.at)} {a.text}</p>
              ))}
            </div>
          ))}
        </div>
      )}
    </motion.div>
  );
}

function Writer({ onEnabled }) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState(null);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState(null);
  const go = async (t = text) => {
    setBusy("draft"); setErr(null); setDraft(null); setRes(null);
    try {
      const d = await api("/api/rules/draft", { method: "POST", body: { text: t } });
      setDraft(d);
      setBusy("test");
      setRes(await api("/api/rules/test", { method: "POST", body: { add: [d.rule] } }));
    } catch (e) { setErr(e.message); } finally { setBusy(null); }
  };
  const enable = async () => {
    setBusy("enable"); setErr(null);
    try { await api("/api/rules/custom", { method: "POST", body: draft.rule }); onEnabled(); setDraft(null); setRes(null); setText(""); }
    catch (e) { setErr(e.message); } finally { setBusy(null); }
  };
  return (
    <section className="sheet">
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>Write a rule</h2>
      <p className="muted" style={{ margin: "0 0 14px", maxWidth: "75ch" }}>Say it the way you’d tell a guard. The agent turns it into a rule it can check,
        tests it on every saved scenario, and shows you what it would have done before you switch it on.</p>
      <form onSubmit={(e) => { e.preventDefault(); if (text.trim()) go(); }} className="rule-form">
        <input className="input" value={text} onChange={(e) => setText(e.target.value)} maxLength={300}
          placeholder="Alert me if anyone is near the shed after 9 pm" aria-label="Your rule, in plain English" />
        <button className="btn" disabled={!text.trim() || !!busy}>{busy === "draft" ? "Reading it" : busy === "test" ? "Testing" : "Draft and test"}</button>
      </form>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
        {EXAMPLES.map((x) => <button key={x} className="chip chip-btn" onClick={() => { setText(x); go(x); }} disabled={!!busy}>{x}</button>)}
      </div>
      {err && <p style={{ color: "var(--heat-high)", margin: "14px 0 0" }}>{err}</p>}
      <AnimatePresence>
        {draft && (
          <motion.div key="d" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="rule-draft">
            <p className="label" style={{ margin: "0 0 4px" }}>The agent understood</p>
            <p className="d-4" style={{ margin: "0 0 8px" }}>{draft.sentence}</p>
            <p className="small muted" style={{ margin: 0 }}>Drafted by the {draft.drafted_by}, then checked against the rule schema.
              Severity: <Sev s={draft.rule.severity} />. {draft.notes.join(" ")}</p>
            {res && <WhatIf res={res} isNew />}
            {res && (
              <div style={{ display: "flex", gap: 10, marginTop: 16, flexWrap: "wrap" }}>
                <button className="btn" onClick={enable} disabled={!!busy}>Switch it on</button>
                <button className="btn ghost" onClick={() => { setDraft(null); setRes(null); }}>Discard</button>
                <span className="small muted" style={{ alignSelf: "center" }}>Applies to new live runs and streams. Saved runs and the evaluation stay as they are.</span>
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </section>
  );
}

function BuiltIn({ rules, index }) {
  const [edits, setEdits] = useState({});
  const [off, setOff] = useState([]);
  const [res, setRes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const obs = rules.filter((r) => r.trigger === "observation");
  const set = (id, k, v) => { setRes(null); setEdits((e) => ({ ...e, [id]: { ...e[id], [k]: v } })); };
  const changed = Object.keys(edits).length + off.length > 0;
  const test = async () => {
    setBusy(true); setErr(null);
    const change = Object.fromEntries(Object.entries(edits).map(([id, e]) => [id, Object.fromEntries(Object.entries(e).filter(([, v]) => v !== "" && v != null))]));
    try { setRes(await api("/api/rules/test", { method: "POST", body: { change, disable: off } })); }
    catch (e) { setErr(e.message); } finally { setBusy(false); }
  };
  return (
    <section className="sheet" style={{ marginTop: 28 }}>
      <h2 className="d-3" style={{ margin: "0 0 6px" }}>What if a built-in rule changed?</h2>
      <p className="muted" style={{ margin: "0 0 14px", maxWidth: "80ch" }}>Adjust a threshold, a severity or the time window, or switch a rule off, then test it against
        the hand-written answers for all 13 scenarios. Nothing changes until someone edits <code>config/rules.yaml</code>; this shows what that edit would do.</p>
      <div style={{ overflowX: "auto" }}>
        <table className="table rules-table">
          <thead><tr><th>On</th><th>Rule</th><th>Watches</th><th>Minutes there</th><th>Visits</th><th>When</th><th>Severity</th></tr></thead>
          <tbody>
            {obs.map((r) => {
              const e = edits[r.id] || {};
              const isOff = off.includes(r.id);
              return (
                <tr key={r.id} style={isOff ? { opacity: 0.45 } : undefined}>
                  <td><input type="checkbox" checked={!isOff} aria-label={`${r.id} on`} onChange={() => { setRes(null); setOff((o) => (isOff ? o.filter((x) => x !== r.id) : [...o, r.id])); }} /></td>
                  <td><span style={{ fontWeight: 600 }}>{r.id}</span><span className="small muted" style={{ display: "block", maxWidth: 300 }}>{r.sentence || r.text.replace(/\{[^}]+\}/g, "…").replace(/(…[ ,.()]*)+/g, "… ").trim()}</span></td>
                  <td className="small">{[].concat(r.obj_class).join(", ")}{r.zones ? ` at ${r.zones.map((z) => zoneLabel(index, z).toLowerCase()).join(", ")}` : ""}{r.actions ? `, ${r.actions.join("/")}` : ""}</td>
                  <td>{r.dwell_min != null ? <input className="input num-in" type="number" min="0.5" max="720" step="0.5" value={e.dwell_min ?? r.dwell_min}
                    onChange={(ev) => set(r.id, "dwell_min", ev.target.value === "" ? "" : Number(ev.target.value))} aria-label={`${r.id} minutes`} /> : <span className="faint">–</span>}</td>
                  <td>{r.visit_count_gte != null ? <input className="input num-in" type="number" min="2" max="50" value={e.visit_count_gte ?? r.visit_count_gte}
                    onChange={(ev) => set(r.id, "visit_count_gte", ev.target.value === "" ? "" : Number(ev.target.value))} aria-label={`${r.id} visits`} /> : <span className="faint">–</span>}</td>
                  <td><select className="select" value={e.window ?? r.window ?? "any"} onChange={(ev) => set(r.id, "window", ev.target.value)} aria-label={`${r.id} time window`}>
                    <option value="any">Any time</option><option value="after_hours">After hours</option></select></td>
                  <td><select className="select" value={e.severity ?? r.severity} onChange={(ev) => set(r.id, "severity", ev.target.value)} aria-label={`${r.id} severity`}>
                    {["LOW", "MEDIUM", "HIGH", "CRITICAL"].map((s) => <option key={s} value={s}>{s[0] + s.slice(1).toLowerCase()}</option>)}</select></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <div style={{ display: "flex", gap: 10, marginTop: 14, alignItems: "center", flexWrap: "wrap" }}>
        <button className="btn" onClick={test} disabled={!changed || busy}>{busy ? "Testing" : "Test these changes"}</button>
        {changed && <button className="btn ghost" onClick={() => { setEdits({}); setOff([]); setRes(null); }}>Reset</button>}
        {!changed && <span className="small muted">Change something above to test it.</span>}
      </div>
      {err && <p style={{ color: "var(--heat-high)" }}>{err}</p>}
      {res && <WhatIf res={res} />}
    </section>
  );
}

export default function Rules() {
  const { index, health } = useData();
  const [data, setData] = useState(null);
  const online = health.state === "online";
  const load = () => api("/api/rules").then(setData).catch(() => setData(null));
  useEffect(() => { if (online) load(); }, [online]);
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Rules</h1>
          <p className="lede">Rules decide every alert. Add your own in plain words, and see exactly what any change would have done before it goes live.</p>
        </div>
      </div>
      {!online ? (
        <div className="empty"><h3 className="d-4">The agent server is waking up</h3><p className="muted" style={{ margin: 0 }}>Drafting and testing rules run on the server. This page fills in once it shows “Agent online”.</p></div>
      ) : (
        <>
          <Writer onEnabled={load} />
          <section className="sheet" style={{ marginTop: 28 }}>
            <h2 className="d-3" style={{ margin: "0 0 6px" }}>Your rules</h2>
            {!data ? <p className="muted">Loading</p> : data.custom.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>None switched on yet. Rules you switch on apply to new live runs and streams (Replay → Live on the server). This demo server is shared and resets when it restarts.</p>
            ) : (
              <ul className="feedback-list">
                {data.custom.map((r) => (
                  <li key={r.id}>
                    <span><span className="t">{r.sentence}</span>
                      <span className="small muted" style={{ display: "block" }}>“{r.source_text}”, {r.severity.toLowerCase()}, since {r.created_at.slice(0, 16).replace("T", " ")}. <Link to="/console/replay?run=04_intrusion&live=1">Try it live</Link></span></span>
                    <button className="btn small ghost" onClick={() => api(`/api/rules/custom/${r.id}`, { method: "DELETE" }).then(load)}>Switch off</button>
                  </li>
                ))}
              </ul>
            )}
          </section>
          {data && <BuiltIn rules={data.built_in} index={index} />}
        </>
      )}
    </div>
  );
}
