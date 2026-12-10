/* Browser side of the video pipeline: sample frames, run COCO-SSD locally, estimate vehicle
   colour and motion. Only small JPEG frames and detections are sent to the server. */

const FRAME_W = 512;
let detectorPromise = null;

export function loadDetector(onStatus) {
  if (!detectorPromise) {
    detectorPromise = (async () => {
      onStatus?.("Loading the detection model (about 18 MB, cached after the first time)");
      const tf = await import("@tensorflow/tfjs");
      try { await tf.setBackend("webgl"); } catch { await tf.setBackend("cpu"); }
      await tf.ready();
      const coco = await import("@tensorflow-models/coco-ssd");
      const model = await coco.load({ base: "mobilenet_v2", modelUrl: "/models/coco-ssd/model.json" });
      return { model, backend: tf.getBackend() === "webgl" ? "webgl" : "cpu" };
    })().catch((e) => { detectorPromise = null; throw e; });
  }
  return detectorPromise;
}

function seek(video, t) {
  return new Promise((resolve, reject) => {
    const done = () => { video.removeEventListener("seeked", done); resolve(); };
    video.addEventListener("seeked", done);
    video.addEventListener("error", () => reject(new Error("The video stopped decoding.")), { once: true });
    video.currentTime = Math.min(t, Math.max(0, video.duration - 0.05));
  });
}

export async function openVideo(file) {
  const url = URL.createObjectURL(file);
  const video = document.createElement("video");
  video.src = url; video.muted = true; video.playsInline = true; video.preload = "auto"; video.crossOrigin = "anonymous";
  await new Promise((resolve, reject) => {
    video.onloadedmetadata = resolve;
    video.onerror = () => reject(new Error("This browser can't read that file. Try an MP4 (H.264) or WebM video."));
  });
  if (!isFinite(video.duration) || video.duration <= 0) throw new Error("The video has no readable length.");
  return { video, url, duration: video.duration, width: video.videoWidth, height: video.videoHeight };
}

export function planTimes(duration, interval, maxFrames) {
  const times = [];
  for (let t = 0; t < duration && times.length < maxFrames; t += interval) times.push(Math.round(t * 100) / 100);
  return times;
}

export async function grabFrame(video, t) {
  await seek(video, t);
  const scale = FRAME_W / video.videoWidth;
  const canvas = document.createElement("canvas");
  canvas.width = FRAME_W; canvas.height = Math.round(video.videoHeight * scale);
  canvas.getContext("2d").drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas;
}

// --- colour of a vehicle: majority vote over the pixels in the middle of its box
const NAMED = [["red", 0], ["orange", 28], ["yellow", 55], ["green", 120], ["blue", 215], ["purple", 280], ["red", 345]];
function rgbToHsl(r, g, b) {
  r /= 255; g /= 255; b /= 255;
  const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
  if (max === min) return [0, 0, l];
  const d = max - min, s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
  let h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return [h * 60, s, l];
}
export function vehicleColour(canvas, [x, y, w, h]) {
  const cx = Math.max(0, Math.round(x + w * 0.2)), cy = Math.max(0, Math.round(y + h * 0.25));
  const cw = Math.max(1, Math.round(w * 0.6)), ch = Math.max(1, Math.round(h * 0.5));
  const { data } = canvas.getContext("2d").getImageData(cx, cy, Math.min(cw, canvas.width - cx), Math.min(ch, canvas.height - cy));
  const votes = {};
  for (let i = 0; i < data.length; i += 16) {
    const [hue, s, l] = rgbToHsl(data[i], data[i + 1], data[i + 2]);
    let name;
    if (s < 0.18 || l < 0.12 || l > 0.9) name = l > 0.75 ? "white" : l > 0.5 ? "silver" : l > 0.22 ? "grey" : "black";
    else if (l < 0.3 && hue > 15 && hue < 50) name = "brown";
    else name = NAMED.reduce((b, c) => (Math.abs(c[1] - hue) < Math.abs(b[1] - hue) ? c : b))[0];
    votes[name] = (votes[name] || 0) + 1;
  }
  const ranked = Object.entries(votes).sort((a, b) => b[1] - a[1]);
  if (!ranked.length) return null;
  // a coloured paint job wins if it is at least a quarter of the pixels
  const coloured = ranked.find(([n]) => !["white", "silver", "grey", "black"].includes(n));
  const total = ranked.reduce((a, [, v]) => a + v, 0);
  return coloured && coloured[1] / total > 0.25 ? coloured[0] : ranked[0][0];
}

// --- motion: compare each box with the nearest same-class box in the previous frame
export function markMotion(prev, dets, width) {
  return dets.map((d) => {
    const c = [d.bbox[0] + d.bbox[2] / 2, d.bbox[1] + d.bbox[3] / 2];
    let best = Infinity;
    for (const p of prev || []) {
      if (p.class !== d.class) continue;
      const pc = [p.bbox[0] + p.bbox[2] / 2, p.bbox[1] + p.bbox[3] / 2];
      best = Math.min(best, Math.hypot(c[0] - pc[0], c[1] - pc[1]));
    }
    return { ...d, moving: best === Infinity ? null : best > width * 0.04 };
  });
}

export const VEHICLES = new Set(["car", "truck", "bus", "van", "motorcycle", "bicycle", "tricycle"]);
