export const SEV = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
export const sevColor = (s) => `var(--heat-${(s || "LOW").toLowerCase()})`;
export const sevName = { LOW: "Low", MEDIUM: "Medium", HIGH: "High", CRITICAL: "Critical" };

export const hhmm = (ts) => (ts ? ts.slice(11, 16) : "");
export const minutesOf = (ts) => { const d = new Date(ts); return d.getTime() / 60000; };

// areas of the real-footage run on screen (agent/scene.py), so every page can name them
let sceneZones = {};
export function registerSceneZones(zones) { sceneZones = zones || {}; }
export function zoneLabel(index, zone) {
  if (!zone) return "Unknown area";
  return sceneZones[zone]?.label || index?.property?.zones?.[zone]?.label || zone.replace(/_/g, " ");
}

// After-hours share decides whether a run is shown on the night ground.
export function isNightRun(scenario) {
  if (!scenario) return false;
  const h = (ts) => Number(ts.slice(11, 13));
  const a = h(scenario.start), b = h(scenario.end);
  const night = (x) => x >= 22 || x < 5;
  return night(a) || night(b);
}

export function plural(n, word, many) { return `${n} ${n === 1 ? word : many || word + "s"}`; }

export function detLabel(d) {
  const main = d.model || d.subtype || d.obj_class;
  const t = [d.color, d.make, main].filter(Boolean).join(" ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export function spanLabel(start, end) {
  return hhmm(start) === hhmm(end) ? `${start.slice(11, 19)} to ${end.slice(11, 19)}` : `${hhmm(start)} to ${hhmm(end)}`;
}

export const KIND_TEXT = {
  FIRST_SEEN: "Arrived", RETURNED: "Returned", MOVED: "Moved", DWELL: "Lingering", EXITED: "Left",
  BATTERY_LOW: "Battery low", BATTERY_CRITICAL: "Battery critical", TELEMETRY_GAP: "Telemetry lost",
  TELEMETRY_RESTORED: "Telemetry back", GEOFENCE_BREACH: "Outside geofence", ALTITUDE_OUT_OF_BAND: "Altitude out of band",
  HELD_BACK: "Held back", UNUSUAL: "Unusual for the hour",
};

// Local clock label at an offset from a run's first timestamp (keeps the run's own timezone).
export function clockAt(startTs, offsetMin) {
  const [h, m] = startTs.slice(11, 16).split(":").map(Number);
  const t = (((h * 60 + m + Math.round(offsetMin)) % 1440) + 1440) % 1440;
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}
