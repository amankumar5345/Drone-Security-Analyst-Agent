/* The live analysis loop, in the browser.

   Source: a video file, a camera, or a shared screen/window (e.g. the drone app's live view).
   Every pass: grab the frame, run the detector, link boxes to the previous pass (object ids), hand
   the boxes to the screen. About once a second (video time): send the boxes, a small JPEG, the
   drone's estimated motion and the picture quality to the agent, which answers with log lines and
   alerts. Every few seconds: send a keyframe to the vision model, which can name anything and
   report situations (fire, a fall, a fight...).

   Files play from a hidden copy running ahead of the visible video (see liveTrace.js), so boxes,
   log lines and alerts are ready when the visible video reaches their moment. Live streams cannot
   be read ahead: their boxes are drawn from the latest pass, a fraction of a second behind. */
import { api } from "./data";
import { detectYolo } from "./yoloDetector";
import { estimateMotion } from "./motion";
import { vehicleColour } from "./videoAnalyze";

const VEHICLES = new Set(["car", "truck", "bus", "motorcycle", "bicycle", "van", "train", "boat", "airplane", "tricycle"]);
const ANIMALS = new Set(["dog", "cat", "horse", "cow", "sheep", "bird", "elephant", "bear", "zebra", "giraffe"]);
export const groupOf = (c) => (c === "person" ? "person" : VEHICLES.has(c) ? "vehicle" : ANIMALS.has(c) ? "animal" : "object");
const CAP_W = 1280, THUMB_W = 512;

function linker() {
  let next = 1, last = [];
  return (boxes) => {
    const used = new Set();
    const out = boxes.map((b) => {
      const cx = b.x + b.w / 2, cy = b.y + b.h / 2, size = Math.max(b.w, b.h);
      let best = null, bd = Infinity;
      for (const p of last) {
        if (used.has(p.id) || p.label !== b.label) continue;
        const d = Math.hypot(p.x + p.w / 2 - cx, p.y + p.h / 2 - cy) / Math.max(size, p.w, p.h, 0.004);
        if (d < bd) { bd = d; best = p; }
      }
      const id = best && bd < 1.2 ? best.id : next++;
      used.add(id);
      return { ...b, id };
    });
    last = out;
    return out;
  };
}

function grab(src) {
  const w = src.videoWidth, h = src.videoHeight;
  const s = Math.min(1, CAP_W / w);
  const c = document.createElement("canvas");
  c.width = Math.round(w * s); c.height = Math.round(h * s);
  c.getContext("2d", { willReadFrequently: true }).drawImage(src, 0, 0, c.width, c.height);
  return c;
}

function scaled(canvas, width) {
  const c = document.createElement("canvas");
  c.width = width; c.height = Math.round(canvas.height * (width / canvas.width));
  c.getContext("2d").drawImage(canvas, 0, 0, c.width, c.height);
  return c;
}

function quality(canvas) {
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  let s = 0, s2 = 0, n = 0;
  for (let i = 0; i < data.length; i += 16) {
    const y = 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
    s += y; s2 += y * y; n++;
  }
  const mean = s / n;
  return { brightness: Math.round(mean), contrast: Math.round(Math.sqrt(Math.max(0, s2 / n - mean * mean))) };
}

/* opts: { session, det, source: "file"|"camera"|"screen", read (element to detect on), clock (() => seconds),
           visionOn (() => bool), visionEvery, onPass, onAgent, onVision, onStatus } */
export function runEngine(opts) {
  let alive = true;
  const link = linker();
  const looking = new Set();                     // vision requests still out: finishing waits for them
  let lastSent = -Infinity, lastLook = -Infinity, lookBlockedUntil = 0, prevThumb = null, inFlight = 0;
  const size = opts.det.meta.live_imgsz || 640;
  const times = [];

  (async () => {
    while (alive) {
      const src = opts.read();
      if (!src || src.readyState < 2 || !src.videoWidth) { await new Promise((r) => setTimeout(r, 100)); continue; }
      if (opts.paused?.()) { await new Promise((r) => setTimeout(r, 150)); continue; }
      const t = opts.clock();
      const t0 = performance.now();
      const canvas = grab(src);
      let raw;
      try {
        raw = await detectYolo(opts.det, canvas, { size, mode: "fast" });
        if (opts.extra) {
          // "both": the drone-trained model for people and vehicles, the everyday model for everything else
          const more = await detectYolo(opts.extra, canvas, { size: opts.extra.meta.live_imgsz || 640, mode: "fast" });
          raw = raw.concat(more.filter((d) => d.class !== "person" && !VEHICLES.has(d.class)));
        }
      } catch { await new Promise((r) => setTimeout(r, 300)); continue; }
      if (!alive) break;
      const boxes = link(raw.map((d) => ({
        label: d.class, group: groupOf(d.class), score: d.score,
        x: d.bbox[0] / canvas.width, y: d.bbox[1] / canvas.height, w: d.bbox[2] / canvas.width, h: d.bbox[3] / canvas.height,
        px: d.bbox,
      })));
      times.push(performance.now() - t0); if (times.length > 8) times.shift();
      opts.onPass({ t, boxes, rate: 1000 / (times.reduce((a, b) => a + b, 0) / times.length) });

      // about once a second of video: tell the agent what is in the frame
      if (t - lastSent >= 0.95 && inFlight < 3) {
        lastSent = t;
        const thumb = scaled(canvas, THUMB_W);
        const k = THUMB_W / canvas.width;
        const camera = prevThumb ? estimateMotion(prevThumb, thumb, THUMB_W) : null;
        prevThumb = thumb;
        const detections = boxes.map((b) => ({
          class: b.label, score: b.score, bbox: b.px.map((v) => Math.round(v * k)),
          ...(b.group === "vehicle" ? { color: vehicleColour(canvas, b.px) } : {}),
        }));
        inFlight++;
        api(`/api/live/${opts.session}/frames`, { method: "POST", body: {
          t_s: +t.toFixed(2), detections, camera, quality: quality(thumb), image: thumb.toDataURL("image/jpeg", 0.7) } })
          .then((r) => opts.onAgent({ t, ...r }))
          .catch((e) => opts.onStatus?.(e.message))
          .finally(() => { inFlight--; });
      }

      // every few seconds: let the vision model look (one request at a time, within the shared quota)
      if (opts.visionOn() && t - lastLook >= opts.visionEvery && Date.now() > lookBlockedUntil) {
        lastLook = t;
        lookBlockedUntil = Date.now() + 60000;       // until this request returns
        const key = scaled(canvas, Math.min(768, canvas.width)).toDataURL("image/jpeg", 0.8);
        const req = api(`/api/live/${opts.session}/look`, { method: "POST", timeout: 60000, body: { t_s: +t.toFixed(2), image: key } })
          .then((r) => { lookBlockedUntil = 0; opts.onVision({ t, ...r }); })
          .catch((e) => {
            const wait = e.retry_in || (e.status === 503 ? 3600 : 10);
            lookBlockedUntil = Date.now() + wait * 1000;
            opts.onVision({ t, error: e.message, retryIn: wait });
          })
          .finally(() => looking.delete(req));
        looking.add(req);
      }
      await new Promise((r) => setTimeout(r, 0));
    }
  })();
  const stop = () => { alive = false; };
  // after stopping: wait (up to `ms`) for vision answers still on their way, so they reach the run
  stop.settle = (ms = 45000) => Promise.race([Promise.allSettled([...looking]), new Promise((r) => setTimeout(r, ms))]);
  return stop;
}
