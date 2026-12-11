/* Live tracing on a playing video, with boxes that stay on their objects.

   Detection takes a fraction of a second, so a box drawn on the frame you are watching would
   always belong to an older frame. Instead a hidden copy of the clip plays `lead` seconds ahead:
   the detector works on that copy, and every result is stored with the exact video time of the
   frame it came from. The visible video then draws, for the frame on screen, the detections just
   before and just after it, interpolated per object. A simple tracker links detections between
   passes (same class, nearest centre) so each object keeps an id and leaves a short trail. */

import { vehicleFloor } from "./yoloDetector";

const CAP_W = 1280;

export function makeTracker() {
  let next = 1;
  let last = [];
  return (boxes) => {
    const used = new Set();
    const out = boxes.map((b) => {
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2, size = Math.max(b.w, b.h);
      let best = null, bd = Infinity;
      for (const p of last) {
        if (used.has(p.id) || p.cls !== b.cls) continue;
        const d = Math.hypot(p.x + p.w / 2 - cx, p.y + p.h / 2 - cy) / Math.max(size, p.w, p.h, 0.004);
        if (d < bd) { bd = d; best = p; }
      }
      const id = best && bd < 1.2 ? best.id : next++;      // about one body length between passes
      used.add(id);
      return { ...b, id };
    });
    last = out;
    return out;
  };
}

export async function detectFrame(det, detectYolo, video, size) {
  const c = document.createElement("canvas");
  const s = Math.min(1, CAP_W / video.videoWidth);
  c.width = Math.round(video.videoWidth * s); c.height = Math.round(video.videoHeight * s);
  c.getContext("2d").drawImage(video, 0, 0, c.width, c.height);
  const raw = vehicleFloor(await detectYolo(det, c, { size, mode: "fast" }), det.meta.class_of);
  // positions as fractions of the frame, so drawing does not depend on the display size
  return raw.filter((d) => d.class === "person" || ["car", "truck", "bus", "motorcycle", "bicycle", "van"].includes(d.class) || d.raw_class)
    .map((d) => ({ cls: d.class === "person" ? "person" : "vehicle", score: d.score,
      x: d.bbox[0] / c.width, y: d.bbox[1] / c.height, w: d.bbox[2] / c.width, h: d.bbox[3] / c.height }));
}

// boxes for video time m from stored passes [{t, boxes}], interpolated per object id
export function boxesAt(passes, m, maxGap = 0.9) {
  let a = null, b = null;
  for (const p of passes) {
    if (p.t <= m && (!a || p.t > a.t)) a = p;
    if (p.t >= m && (!b || p.t < b.t)) b = p;
  }
  if (!a && !b) return [];
  if (!a) return b.t - m < 0.25 ? b.boxes : [];
  if (!b || b === a || b.t - a.t > maxGap * 2) return m - a.t < maxGap ? a.boxes : [];
  const f = (m - a.t) / (b.t - a.t);
  const after = new Map(b.boxes.map((x) => [x.id, x]));
  return a.boxes.map((x) => {
    const y = after.get(x.id);
    return y ? { ...x, x: x.x + (y.x - x.x) * f, y: x.y + (y.y - x.y) * f, w: x.w + (y.w - x.w) * f, h: x.h + (y.h - x.h) * f } : (f < 0.5 ? x : null);
  }).filter(Boolean);
}

export function trailsAt(passes, m, span = 2) {
  const tr = new Map();
  for (const p of passes) {
    if (p.t > m || p.t < m - span) continue;
    for (const x of p.boxes) {
      if (!tr.has(x.id)) tr.set(x.id, { cls: x.cls, pts: [] });
      tr.get(x.id).pts.push([p.t, x.x + x.w / 2, x.y + x.h / 2, Math.max(x.w, x.h)]);
    }
  }
  return [...tr.values()].filter((t) => t.pts.length > 1).map((t) => ({ ...t, pts: t.pts.sort((p, q) => p[0] - q[0]) }));
}
