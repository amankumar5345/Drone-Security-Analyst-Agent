import { API, useData } from "../../lib/data";
import { FeedbackList } from "../../components/Feedback";
import { zoneLabel } from "../../lib/format";
import { StatusPill } from "./Layout";

function Choice({ label, value, options, onChange, help }) {
  return (
    <div className="sheet" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) auto", gap: 16, alignItems: "center", paddingBottom: 18 }}>
      <div><div style={{ fontWeight: 600 }}>{label}</div>{help && <div className="small muted">{help}</div>}</div>
      <div className="speed" role="radiogroup" aria-label={label}>
        {options.map(([v, l]) => <button key={v} role="radio" aria-checked={value === v} className={value === v ? "on" : ""} onClick={() => onChange(v)}>{l}</button>)}
      </div>
    </div>
  );
}

export default function Settings() {
  const { prefs, setPref, health, index } = useData();
  const h = health.data;
  return (
    <div className="page" style={{ maxWidth: 860 }}>
      <div className="page-head"><div><h1 className="d-2">Settings</h1><p className="lede">Preferences are kept in this browser.</p></div></div>
      <Choice label="Ground" value={prefs.theme} onChange={(v) => setPref("theme", v)} help="Automatic follows the run’s local time: survey paper by day, night slate after 22:00."
        options={[["auto", "Automatic"], ["day", "Day"], ["night", "Night"]]} />
      <Choice label="Motion" value={prefs.motion} onChange={(v) => setPref("motion", v)} help="Reduced stops the radar sweep, rotors and pulsing heat. Your system setting is respected too."
        options={[["full", "Full"], ["reduced", "Reduced"]]} />
      <Choice label="Replay speed" value={prefs.speed} onChange={(v) => setPref("speed", v)} options={[[1, "1x"], [2, "2x"], [4, "4x"], [8, "8x"]]} />

      <section className="sheet" style={{ marginTop: 18 }}>
        <h2 className="d-3" style={{ margin: "0 0 10px" }}>Agent server</h2>
        <StatusPill />
        <table className="table" style={{ marginTop: 14 }}>
          <tbody>
            <tr><td className="muted" style={{ width: 220 }}>Address</td><td>{API || window.location.origin}</td></tr>
            <tr><td className="muted">Frames indexed</td><td>{h ? h.frames_indexed : "–"}</td></tr>
            <tr><td className="muted">Live sessions</td><td>{h ? h.sandboxes : "–"}</td></tr>
            <tr><td className="muted">Language models</td><td>
              {!h ? "–" : h.llm.enabled ? h.llm.providers.map((p) => `${p.name} (${p.model}): ${p.status}`).join("; ")
                : "None configured. Perception, explanations and answers use the deterministic fallbacks."}
            </td></tr>
            <tr><td className="muted">Meaning search</td><td>{!h ? "–" : h.meaning_search === "embeddings" ? "Gemini embeddings" : "Security vocabulary (set GEMINI_EMBED_MODEL for embeddings)"}</td></tr>
            <tr><td className="muted">Phone alerts</td><td>{!h ? "–" : h.phone_alerts ? "On: high and critical live alerts go to Telegram" : "Off. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID on the server to receive live alerts on your phone, free."}</td></tr>
            <tr><td className="muted">Property</td><td>{index?.property?.name}, after hours {index?.property?.after_hours?.join(" to ")}</td></tr>
          </tbody>
        </table>
        <p className="small muted">Free hosting sleeps after 15 idle minutes and takes about a minute to wake. The console keeps working from saved runs while it wakes.</p>
      </section>

      <section className="sheet" style={{ marginTop: 18 }}>
        <h2 className="d-3" style={{ margin: "0 0 4px" }}>Learned from your feedback</h2>
        <p className="small muted" style={{ margin: "0 0 12px", maxWidth: 680 }}>Applies to new live runs, streams and uploads. Saved runs and the evaluation are never changed by it.
          This demo server is shared, and feedback resets when the server restarts.</p>
        <FeedbackList zoneLabel={(z) => (z ? zoneLabel(index, z) : "any zone")} />
      </section>

      <section className="sheet" style={{ marginTop: 18 }}>
        <h2 className="d-3" style={{ margin: "0 0 10px" }}>Rules in force</h2>
        <table className="table">
          <thead><tr><th>Rule</th><th>Fires when</th><th>Severity</th></tr></thead>
          <tbody>
            {index?.rules?.map((r) => (
              <tr key={r.id}>
                <td style={{ fontWeight: 600, whiteSpace: "nowrap" }}>{r.id}</td>
                <td>{r.text.replace(/, \{hhmm\}\.?/, "").replace(/\{(\w+)\}/g, (_, k) => ({ zone: "a zone", subject: "the vehicle", Subject: "Hazard", visits: "n", battery: "x", gap_s: "n", alt_m: "x", since: "the start" }[k] || k))}
                  {r.window === "after_hours" ? " (after hours only)" : ""}{r.dwell_min ? ` after ${r.dwell_min} min` : ""}</td>
                <td><span className={`sev ${r.severity ?? ""}`}>{r.severity?.[0] + r.severity?.slice(1).toLowerCase()}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
