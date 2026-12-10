import { useTour } from "../../components/Tour";
import { useEffect } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import { isUploadRun, useData, useRecentRuns, useRun, useSelectedRun } from "../../lib/data";
import { isNightRun, spanLabel } from "../../lib/format";
import { IconAlert, IconAsk, IconChart, IconFilm, IconFlow, IconIndex, IconPlan, IconReplay, IconRules, IconSettings, IconVisitors, Mark } from "../../components/Icons";
import { ErrorNote } from "../../components/ui";
import { Topo } from "../../components/fx";

const NAV = [
  ["", "Overview", IconPlan],
  ["replay", "Replay", IconReplay],
  ["alerts", "Alerts", IconAlert],
  ["visitors", "Visitors", IconVisitors],
  ["index", "Frame index", IconIndex],
  ["ask", "Ask", IconAsk],
  ["video", "Live video", IconFilm],
  ["rules", "Rules", IconRules],
  ["evaluation", "Evaluation", IconChart],
  ["settings", "Settings", IconSettings],
];

export function StatusPill() {
  const { health, recheck } = useData();
  const s = health.state;
  const text = { online: "Agent online", waking: "Agent waking up", offline: "Agent offline, showing saved runs", checking: "Checking agent" }[s];
  return (
    <button className={`status ${s}`} onClick={recheck} style={{ background: "none", border: 0, cursor: "pointer", padding: 0 }}
      title={s === "online" ? `${health.data?.frames_indexed} frames indexed` : "Free hosting sleeps when idle. Click to check again."}>
      <i />{text}
    </button>
  );
}

export default function ConsoleLayout() {
  const { index, error, prefs } = useData();
  const [runId, setRun] = useSelectedRun();
  const { runs: recent } = useRecentRuns();
  const { start: startTour } = useTour();
  const { run } = useRun(runId);
  const loc = useLocation();
  const scenario = index?.scenarios.find((s) => s.id === runId)
    || (run && { id: runId, title: run.scenario?.title || "Uploaded video", start: run.stats.start, end: run.stats.end, uploaded: true });
  // footage with no known recording time has no clock: it is never "night", and is timed by video length
  const noClock = run?.scene && run.stats?.clock_known === false;
  const night = prefs.theme === "night" || (prefs.theme === "auto" && !noClock && isNightRun(scenario));
  const length = noClock ? Math.round(run.frames.at(-1)?.t_s || 0) : 0;
  const openAlerts = run?.alerts.filter((a) => a.status !== "RESOLVED").length || 0;
  const q = `?run=${runId}`;

  useEffect(() => {
    document.documentElement.dataset.time = night ? "night" : "day";
    document.documentElement.dataset.motion = prefs.motion;
  }, [night, prefs.motion]);
  useEffect(() => { document.title = `${scenario?.title || "Console"}: Vigil`; }, [scenario]);

  if (error) return <div className="page"><ErrorNote error={error} onRetry={() => location.reload()} /></div>;

  return (
    <div className="console grain">
      <Topo />
      <aside className="rail" aria-label="Console">
        <Link to="/" className="brand" style={{ color: "var(--ink)", "--mark-fill": "var(--paper)" }}><Mark size={24} /> Vigil</Link>
        {NAV.map(([to, label, Icon]) => (
          <NavLink key={to} end={to === ""} to={`/console${to ? "/" + to : ""}${q}`} className={({ isActive }) => `nav${isActive ? " active" : ""}`}>
            {({ isActive }) => (
              <>
                {isActive && <motion.span layoutId="nav-pill" className="nav-pill" transition={{ type: "spring", stiffness: 420, damping: 34 }} />}
                <Icon /> {label}
                {to === "alerts" && openAlerts > 0 && <span className="badge">{openAlerts}</span>}
              </>
            )}
          </NavLink>
        ))}
        <NavLink to="/how" className="nav"><IconFlow /> How it works</NavLink>
        <div className="rail-foot">
          {run?.scene ? (<>
            <p style={{ margin: "0 0 4px", fontWeight: 600, color: "var(--ink)" }}>Real footage</p>
            <p style={{ margin: 0 }}>Map, areas, logs and alerts built from this video alone.</p>
          </>) : (<>
          <p style={{ margin: "0 0 4px", fontWeight: 600, color: "var(--ink)" }}>{index?.property?.name || "Loading"}</p>
          <p style={{ margin: 0 }}>{night ? "Night watch. After-hours rules are active." : "Day watch. Deliveries and the gardener are expected."}</p>
          </>)}
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <div className="mission">
            <label htmlFor="mission" className="small muted">Run</label>
            <select id="mission" value={runId} onChange={(e) => setRun(e.target.value)}>
              {isUploadRun(runId) && !recent.some((r) => r.id === runId) && (
                <option value={runId}>{scenario?.uploaded ? `${scenario.title} (${runId.startsWith("live-") ? "live run" : "your footage"})` : "Footage no longer on the server"}</option>
              )}
              {recent.length > 0 && (
                <optgroup label="Analysed on this server">
                  {recent.map((r) => <option key={r.id} value={r.id}>{r.title}</option>)}
                </optgroup>
              )}
              <optgroup label="Saved runs">
                {index?.scenarios.map((s) => <option key={s.id} value={s.id}>{s.title}{s.split === "heldout" ? " (held-out test)" : ""}</option>)}
              </optgroup>
            </select>
          </div>
          {scenario && <span className="clock">{noClock ? `${Math.floor(length / 60)}:${String(length % 60).padStart(2, "0")} of video` : spanLabel(scenario.start, scenario.end)}</span>}
          <span style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 14 }}>
            <button className="btn small ghost tour-launch" onClick={startTour}>Take the tour</button>
            <StatusPill />
          </span>
        </header>
        <AnimatePresence mode="wait">
          <motion.main key={loc.pathname} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }}
            transition={{ duration: 0.22 }}>
            <Outlet />
          </motion.main>
        </AnimatePresence>
      </div>

      <nav className="mobile-tabs" aria-label="Console">
        {NAV.map(([to, label, Icon]) => (
          <NavLink key={to} end={to === ""} to={`/console${to ? "/" + to : ""}${q}`} className={({ isActive }) => (isActive ? "active" : "")}>
            <Icon /> {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
