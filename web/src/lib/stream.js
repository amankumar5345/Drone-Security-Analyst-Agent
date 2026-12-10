/* Live stream from the agent server: each frame is processed on the server the moment it
   "arrives" and pushed here as a server-sent event. The hook grows a run object with the same
   shape as a saved run, so the Replay view renders it with no special cases. */
import { useEffect, useRef, useState } from "react";
import { API } from "./data";

const empty = (meta) => ({
  run_id: meta?.run_id, scenario: { id: meta?.scenario_id, title: meta?.title },
  frames: [], events: [], alerts: [], entities: [], summaries: [], one_sentence: "", paragraph: "",
  stats: { start: meta?.start, end: meta?.end }, expected: meta?.frames || 0,
});

export function useLiveStream(scenarioId, enabled, interval, onAlert) {
  const [state, setState] = useState({ status: "idle", run: null, ms: [], error: null });
  const alertCb = useRef(onAlert);
  alertCb.current = onAlert;

  useEffect(() => {
    if (!enabled || !scenarioId) { setState({ status: "idle", run: null, ms: [], error: null }); return; }
    setState({ status: "connecting", run: null, ms: [], error: null });
    const es = new EventSource(`${API}/api/stream/${encodeURIComponent(scenarioId)}?interval=${interval.toFixed(2)}`);
    let run = null, ms = [], finished = false;
    es.addEventListener("start", (e) => {
      run = empty(JSON.parse(e.data));
      setState({ status: "streaming", run, ms, error: null });
    });
    es.addEventListener("frame", (e) => {
      const d = JSON.parse(e.data);
      const alerts = new Map(run.alerts.map((a) => [a.alert_id, a]));
      for (const a of d.alerts) {
        const { change, ...rest } = a;
        alerts.set(a.alert_id, rest);
        if (change === "new" || change === "escalated") alertCb.current?.(rest, change);
      }
      run = {
        ...run,
        frames: [...run.frames, d.frame],
        events: [...run.events, ...d.events],
        alerts: [...alerts.values()],
        entities: d.entities,
        summaries: d.summary ? [...run.summaries, d.summary] : run.summaries,
      };
      ms = [...ms, d.processing_ms];
      setState({ status: "streaming", run, ms, error: null });
    });
    es.addEventListener("done", (e) => {
      const d = JSON.parse(e.data);
      finished = true;
      run = { ...run, one_sentence: d.one_sentence, paragraph: d.paragraph, stats: { ...run.stats, ...d.stats }, alerts: d.alerts, entities: d.entities };
      setState({ status: "done", run, ms, error: null });
      es.close();
    });
    es.onerror = () => {
      if (finished) return;
      es.close();
      setState((s) => ({ ...s, status: "error", error: s.run ? "The stream was interrupted." : "Could not reach the agent server." }));
    };
    return () => es.close();
  }, [scenarioId, enabled, interval]);

  return state;
}
