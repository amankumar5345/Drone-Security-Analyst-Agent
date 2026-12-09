import { SEV } from "./format";

/* Derive what the agent "knew" at frame i of a pre-built run: present entities,
   drone trail, events so far and alerts raised so far. Pure, so scrubbing is instant. */
export function buildReplayIndex(run) {
  const frameIdx = new Map(run.frames.map((f, i) => [f.frame_id, i]));
  const events = run.events.map((e) => ({ ...e, i: frameIdx.get(e.frame_id) ?? 0 }));
  const alerts = run.alerts.map((a) => ({ ...a, i: frameIdx.get(a.evidence_frame_ids?.[0]) ?? 0 }));
  return { frameIdx, events, alerts };
}

export function stateAt(run, rx, i) {
  const frames = run.frames.slice(0, i + 1);
  const trail = [];
  for (const f of frames) {
    const z = f.telemetry?.zone;
    if (z && trail[trail.length - 1] !== z) trail.push(z);
  }
  const events = rx.events.filter((e) => e.i <= i);
  const present = new Map();
  for (const e of events) {
    if (!e.entity_id) continue;
    if (e.kind === "EXITED") present.delete(e.entity_id);
    else if (["FIRST_SEEN", "RETURNED", "MOVED"].includes(e.kind)) {
      const ent = run.entities.find((x) => x.entity_id === e.entity_id);
      present.set(e.entity_id, { id: e.entity_id, zone: e.zone, label: e.label, obj_class: ent?.obj_class, lastI: e.i });
    }
  }
  // entities whose last sighting is long ago fade (they may simply be out of view)
  const alerts = rx.alerts.filter((a) => a.i <= i);
  const heatByZone = {};
  for (const a of alerts) {
    if (!a.zone) continue;
    const fresh = i - a.i < 8 || a.status === "ESCALATED" || a.severity === "CRITICAL";
    if (!fresh) continue;
    if (!heatByZone[a.zone] || SEV.indexOf(a.severity) > SEV.indexOf(heatByZone[a.zone])) heatByZone[a.zone] = a.severity;
  }
  const frame = run.frames[i];
  return { frame, trail, events, alerts, present: [...present.values()], heatByZone, droneZone: frame?.telemetry?.zone || trail[trail.length - 1] };
}

export function finalState(run) {
  const rx = buildReplayIndex(run);
  const s = stateAt(run, rx, run.frames.length - 1);
  const heatByZone = {};
  for (const a of run.alerts) {
    if (!a.zone) continue;
    if (!heatByZone[a.zone] || SEV.indexOf(a.severity) > SEV.indexOf(heatByZone[a.zone])) heatByZone[a.zone] = a.severity;
  }
  return { ...s, heatByZone };
}
