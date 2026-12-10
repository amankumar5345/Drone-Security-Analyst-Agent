/* Video helpers for the browser: open a clip, grab a frame, and estimate a vehicle's colour.
   (Detection itself is YOLOv8 in yoloDetector.js; the live loop is liveEngine.js.) */

const FRAME_W = 512;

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

const DETECT_MAX_W = 1920;   // detection sees the frame at (up to) full resolution

/* The detector looks at the full-resolution frame, because small objects seen from a drone are
   only a few pixels wide; the server only receives a small copy. Returns both canvases. */
export async function grabFrame(video, t) {
  await seek(video, t);
  const fs = Math.min(1, DETECT_MAX_W / video.videoWidth);
  const full = document.createElement("canvas");
  full.width = Math.round(video.videoWidth * fs); full.height = Math.round(video.videoHeight * fs);
  full.getContext("2d").drawImage(video, 0, 0, full.width, full.height);
  const thumb = document.createElement("canvas");
  thumb.width = FRAME_W; thumb.height = Math.round(full.height * (FRAME_W / full.width));
  thumb.getContext("2d").drawImage(full, 0, 0, thumb.width, thumb.height);
  return { full, thumb, scale: thumb.width / full.width };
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
// Grey-world white balance: footage at dusk or under haze has a tint that would make every
// grey car "blue". Average the whole frame once, then scale each channel so that average is neutral.
const gainsCache = new WeakMap();
export function frameGains(canvas) {
  if (gainsCache.has(canvas)) return gainsCache.get(canvas);
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  let r = 0, g = 0, b = 0;
  for (let i = 0; i < data.length; i += 64) { r += data[i]; g += data[i + 1]; b += data[i + 2]; }
  const grey = (r + g + b) / 3;
  const gains = [grey / Math.max(r, 1), grey / Math.max(g, 1), grey / Math.max(b, 1)].map((v) => Math.min(1.6, Math.max(0.6, v)));
  gainsCache.set(canvas, gains);
  return gains;
}
export function vehicleColour(canvas, [x, y, w, h]) {
  const [gr, gg, gb] = frameGains(canvas);
  const cx = Math.max(0, Math.round(x + w * 0.2)), cy = Math.max(0, Math.round(y + h * 0.25));
  const cw = Math.max(1, Math.round(w * 0.6)), ch = Math.max(1, Math.round(h * 0.5));
  const { data } = canvas.getContext("2d").getImageData(cx, cy, Math.min(cw, canvas.width - cx), Math.min(ch, canvas.height - cy));
  const votes = {};
  for (let i = 0; i < data.length; i += 16) {
    const r = Math.min(255, data[i] * gr), g = Math.min(255, data[i + 1] * gg), b = Math.min(255, data[i + 2] * gb);
    const [hue, , l] = rgbToHsl(r, g, b);
    // chroma, not HSL saturation: shade lit by blue sky is "saturated" in HSL but has little chroma
    const chroma = (Math.max(r, g, b) - Math.min(r, g, b)) / 255;
    let name;
    if (chroma < 0.16 || l < 0.12 || l > 0.9) name = l > 0.75 ? "white" : l > 0.5 ? "silver" : l > 0.22 ? "grey" : "black";
    else if (l < 0.3 && hue > 15 && hue < 50) name = "brown";
    else name = NAMED.reduce((b, c) => (Math.abs(c[1] - hue) < Math.abs(b[1] - hue) ? c : b))[0];
    votes[name] = (votes[name] || 0) + 1;
  }
  const ranked = Object.entries(votes).sort((a, b) => b[1] - a[1]);
  if (!ranked.length) return null;
  // a coloured paint job wins if it covers at least 40% of the pixels; otherwise the commonest neutral
  const NEUTRAL = ["white", "silver", "grey", "black"];
  const coloured = ranked.find(([n]) => !NEUTRAL.includes(n));
  const total = ranked.reduce((a, [, v]) => a + v, 0);
  if (coloured && coloured[1] / total > 0.4) return coloured[0];
  return (ranked.find(([n]) => NEUTRAL.includes(n)) || ranked[0])[0];
}

// --- motion: compare each box with the nearest same-class box in the previous frame
export const VEHICLES = new Set(["car", "truck", "bus", "van", "motorcycle", "bicycle", "tricycle"]);
