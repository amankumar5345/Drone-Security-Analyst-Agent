import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { api, useData, useRun, useSelectedRun } from "../../lib/data";
import { hhmm } from "../../lib/format";
import { Drawer, FrameDetail } from "../../components/ui";
import { IconSend } from "../../components/Icons";

const SUGGEST = {
  default: ["What objects were in the video?", "Summarise this run", "Any alerts?", "Show all truck events"],
  "02_repeat_visitor": ["When did the blue truck come back?", "What objects were in the video?", "Show all truck events", "Any alerts?"],
  "03_night_loiter": ["Who was at the gate at midnight?", "Why was the alert raised?", "What objects were in the video?", "Summarise this run"],
  "04_intrusion": ["What happened near the shed?", "Any critical alerts?", "How many people were there?", "Summarise this run"],
  "05_drone_safety": ["Any drone safety alerts?", "What happened to the battery?", "Summarise this run", "Any alerts?"],
  footage: ["Summarise this run", "How many vehicles were seen?", "How many people were seen?", "Any alerts?"],
};
// questions about Vigil itself, answered from the built-in guide (config/guide.md)
const ABOUT = ["How do I analyse a drone video?", "What models does Vigil use?", "How does Vigil decide to raise an alert?",
  "What is the watch list?", "Can it detect fire?", "Is my video private?", "Why is analysis slow?", "Can I write my own rules?"];

export default function Ask() {
  const { health, index } = useData();
  const [runId] = useSelectedRun();
  const { run } = useRun(runId);
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [frame, setFrame] = useState(null);
  const [topic, setTopic] = useState(null);             // a guide section opened from an answer
  const pending = useRef(null);
  const logRef = useRef(null);
  const online = health.state === "online";
  const title = index?.scenarios.find((s) => s.id === runId)?.title;

  useEffect(() => { setMsgs([]); }, [runId]);
  useEffect(() => { logRef.current?.scrollTo({ top: logRef.current.scrollHeight, behavior: "smooth" }); }, [msgs, busy]);

  const ask = async (q) => {
    q = q.trim();
    if (!q) return;
    setText("");
    setMsgs((m) => [...m, { role: "q", text: q }]);
    if (!online) { pending.current = q; setMsgs((m) => [...m, { role: "wait", text: "" }]); return; }
    setBusy(true);
    try {
      const r = await api("/api/ask", { method: "POST", body: { run_id: runId, question: q } });
      setMsgs((m) => [...m, { role: "a", ...r }]);
    } catch (e) {
      setMsgs((m) => [...m, { role: "err", text: e.status === 429 ? "That’s the question limit for this minute. Ask again in a moment." : `The analyst did not answer: ${e.message}` }]);
    } finally { setBusy(false); }
  };

  // questions asked while the server was waking are sent once it is up
  useEffect(() => {
    if (online && pending.current) {
      const q = pending.current; pending.current = null;
      setMsgs((m) => m.filter((x) => x.role !== "wait").slice(0, -1));
      ask(q);
    }
  }, [online]); // eslint-disable-line

  const frameById = Object.fromEntries((run?.frames || []).map((f) => [f.frame_id, f]));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Ask anything</h1>
          <p className="lede">Ask about {title ? `“${title}”` : "this run"}, answered from the frame index with the frames that prove each answer,
            or about Vigil itself: how to use it, how the models and rules work, the website, privacy and limits.</p>
        </div>
      </div>
      <div className="chat">
        <div className="chat-log" ref={logRef} aria-live="polite">
          {msgs.length === 0 && (
            <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
              <p className="muted" style={{ margin: 0 }}>Try one of these, or write your own.</p>
              <p className="label" style={{ margin: "6px 0 0" }}>About this run</p>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {(SUGGEST[runId] || (run?.scene ? SUGGEST.footage : SUGGEST.default)).map((s) => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}
              </div>
              <p className="label" style={{ margin: "10px 0 0" }}>About Vigil</p>
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                {ABOUT.map((s) => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}
              </div>
            </div>
          )}
          <AnimatePresence initial={false}>
            {msgs.map((m, k) => (
              <motion.div key={k} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className={`msg ${m.role === "q" ? "q" : "a"}`}>
                {m.role === "q" && m.text}
                {m.role === "wait" && <span className="muted">The analyst is waking up on free hosting. Your question will send as soon as it’s ready.</span>}
                {m.role === "err" && <span style={{ color: "var(--heat-high)" }}>{m.text}</span>}
                {m.role === "a" && (
                  <>
                    <div className="who">Vigil <span className="small muted" style={{ fontFamily: "var(--text)", fontWeight: 400 }}>
                      {m.answered_by === "fallback" ? (m.guide?.length ? "answered from the guide" : "answered by the built-in query router") : `answered by ${m.answered_by}`}, {m.latency_ms} ms
                    </span></div>
                    <div>{m.answer}</div>
                    {m.guide?.length > 0 && (
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10, alignItems: "center" }}>
                        <span className="small muted">{m.answered_by === "fallback" ? "Also in the guide:" : "From the guide:"}</span>
                        {(m.answered_by === "fallback" ? m.guide.slice(1) : m.guide).map((g) => (
                          <button key={g.title} className="chip" onClick={() => setTopic(g)}>{g.title}</button>
                        ))}
                      </div>
                    )}
                    {m.citations?.length > 0 && (
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 10 }}>
                        {m.citations.map((c) => (
                          <button key={c} className="chip" onClick={() => setFrame(frameById[c])} disabled={!frameById[c]}>
                            Frame {Number(c.split("/F")[1])}{frameById[c] ? ` at ${hhmm(frameById[c].ts)}` : ""}
                          </button>
                        ))}
                      </div>
                    )}
                  </>
                )}
              </motion.div>
            ))}
          </AnimatePresence>
          {busy && <div className="msg a muted">Looking it up…</div>}
        </div>
        <form data-tour="ask" className="chat-input" onSubmit={(e) => { e.preventDefault(); ask(text); }}>
          <label htmlFor="q" className="sr-only" style={{ position: "absolute", left: -9999 }}>Question</label>
          <input id="q" className="input" value={text} onChange={(e) => setText(e.target.value)} maxLength={300}
            placeholder={run?.scene ? "How many white cars were seen? Or: how does the watch list work?" : "When did the blue truck come back? Or: how do I analyse a video?"} autoComplete="off" />
          <button className="btn" disabled={busy || !text.trim()} aria-label="Ask"><IconSend size={18} /> Ask</button>
        </form>
      </div>
      <Drawer open={!!frame} onClose={() => setFrame(null)} label="Frame detail"><FrameDetail frame={frame} index={index} /></Drawer>
      <Drawer open={!!topic} onClose={() => setTopic(null)} label="From the guide">
        {topic && (
          <div style={{ display: "grid", gap: 12 }}>
            <p className="label" style={{ margin: 0 }}>From the guide</p>
            <h2 className="d-3" style={{ margin: 0 }}>{topic.title}</h2>
            <p style={{ margin: 0, lineHeight: 1.6 }}>{topic.text}</p>
            <button className="btn small ghost" style={{ justifySelf: "start" }} onClick={() => { setTopic(null); ask(topic.title); }}>Ask this</button>
          </div>
        )}
      </Drawer>
    </div>
  );
}
