/* YOLOv8n fine-tuned on VisDrone, running in the browser with ONNX Runtime Web (WebAssembly).
   Letterbox to the model size, run once, decode [1, 4 + classes, anchors], then per-class NMS.
   Output: { class, score, bbox: [x, y, w, h] } in canvas pixels, the shape the agent API expects. */

const MAP = { pedestrian: "person", people: "person", bicycle: "bicycle", car: "car", van: "van", truck: "truck",
  tricycle: "tricycle", "awning-tricycle": "tricycle", bus: "bus", motor: "motorcycle" };


/* Vehicles are shown, tracked and logged only when the detector is at least 50% sure. Below that, empty
   roads, roofs and shadows were turning into cars and trucks that were not there. People and other objects
   keep their own thresholds (meta.json). Applied after "Both" is merged, so a weaker car box still stops the
   watch list from calling that car a "boat". The server applies the same floor (VEHICLE_MIN_SCORE). */
export const VEHICLE_MIN = 0.5;
const VEHICLE_NAMES = new Set(["car", "truck", "bus", "motorcycle", "bicycle", "van", "tricycle", "train", "boat", "airplane"]);
export const isVehicle = (cls, classOf) => VEHICLE_NAMES.has(cls) || classOf?.[cls] === "vehicle";
export const vehicleFloor = (dets, classOf) => dets.filter((d) => !isVehicle(d.class, classOf) || d.score >= VEHICLE_MIN);

export async function yoloModes() {
  try { return (await (await fetch("/models/yolo-visdrone/meta.json")).json()).modes || null; } catch { return null; }
}

const MODELS = {
  "yolo-visdrone": { path: "/models/yolo-visdrone", label: "the drone-trained detector (about 12 MB" },
  "yolo-coco": { path: "/models/yolo-coco", label: "the everyday-objects detector (about 13 MB" },
  "yolo-world": { path: "/models/yolo-world", label: "the watch-list detector (about 51 MB" },
};

// Is the watch-list detector installed? (scripts/export_watchlist.py writes it)
let worldMeta;
export async function watchList() {
  if (worldMeta === undefined) {
    try { const r = await fetch("/models/yolo-world/meta.json"); worldMeta = r.ok ? await r.json() : null; } catch { worldMeta = null; }
  }
  return worldMeta;
}
const loadingByKey = {};

// key: "yolo-visdrone" (people and vehicles seen from above), "yolo-coco" (80 everyday object types)
// or "yolo-world" (the watch list in config/watchlist.yaml, found by name)
export function loadYolo(onStatus, key = "yolo-visdrone") {
  const m = MODELS[key] || MODELS["yolo-visdrone"];
  if (!loadingByKey[key]) {
    loadingByKey[key] = (async () => {
      onStatus?.(`Loading ${m.label}, kept by your browser after the first time)`);
      const ort = await import("onnxruntime-web/wasm");
      ort.env.wasm.wasmPaths = "/ort/";
      ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1;
      const meta = await (await fetch(`${m.path}/meta.json`)).json();
      const session = await ort.InferenceSession.create(`${m.path}/model.onnx`, { executionProviders: ["wasm"] });
      return { ort, session, meta, key, backend: "WebAssembly" };
    })().catch((e) => { delete loadingByKey[key]; throw e; });
  }
  return loadingByKey[key];
}

function iou(a, b) {
  const x1 = Math.max(a[0], b[0]), y1 = Math.max(a[1], b[1]);
  const x2 = Math.min(a[0] + a[2], b[0] + b[2]), y2 = Math.min(a[1] + a[3], b[1] + b[3]);
  const inter = Math.max(0, x2 - x1) * Math.max(0, y2 - y1);
  return inter ? inter / (a[2] * a[3] + b[2] * b[3] - inter) : 0;
}

// Overlapping tiles (x, y, w, h), the same layout as tiles_for() in scripts/train_visdrone.py
export function tilesFor(w, h, [cols, rows], overlap = 0.2) {
  const tw = Math.floor(w / (cols - (cols - 1) * overlap)), th = Math.floor(h / (rows - (rows - 1) * overlap));
  const out = [];
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
    out.push([Math.round((i * (w - tw)) / Math.max(cols - 1, 1)), Math.round((j * (h - th)) / Math.max(rows - 1, 1)), tw, th]);
  }
  return out;
}

// One pass of the model over a region of the canvas; boxes come back in canvas pixels.
async function runRegion(det, canvas, [rx, ry, rw, rh], conf, size) {
  const { ort, session, meta } = det;
  const S = size || meta.imgsz;          // the exported model accepts any size (meta.dynamic)
  const scale = Math.min(S / rw, S / rh);
  const nw = Math.round(rw * scale), nh = Math.round(rh * scale);
  const px = Math.floor((S - nw) / 2), py = Math.floor((S - nh) / 2);
  const lb = document.createElement("canvas");
  lb.width = S; lb.height = S;
  const ctx = lb.getContext("2d");
  ctx.fillStyle = "rgb(114,114,114)"; ctx.fillRect(0, 0, S, S);
  ctx.drawImage(canvas, rx, ry, rw, rh, px, py, nw, nh);
  const { data } = ctx.getImageData(0, 0, S, S);
  const plane = S * S, input = new Float32Array(3 * plane);
  for (let i = 0; i < plane; i++) {
    input[i] = data[i * 4] / 255; input[plane + i] = data[i * 4 + 1] / 255; input[2 * plane + i] = data[i * 4 + 2] / 255;
  }
  const out = await session.run({ [session.inputNames[0]]: new ort.Tensor("float32", input, [1, 3, S, S]) });
  const t = out[session.outputNames[0]];
  const [, ch, n] = t.dims, v = t.data, nc = ch - 4;
  const cand = [];
  for (let a = 0; a < n; a++) {
    let best = 0, k = -1;
    for (let c = 0; c < nc; c++) { const sc = v[(4 + c) * n + a]; if (sc > best) { best = sc; k = c; } }
    if (best < conf) continue;
    const cx = v[a], cy = v[n + a], w = v[2 * n + a], h = v[3 * n + a];
    cand.push({ k, score: best, box: [rx + (cx - w / 2 - px) / scale, ry + (cy - h / 2 - py) / scale, w / scale, h / scale] });
  }
  return cand;
}

/* Detect on the whole frame, plus overlapping tiles when the model's meta.json asks for them
   (tiles let a 640 px model see small objects at closer to their real size). Size, tiles and
   threshold come from the sweep on the VisDrone validation images. */
export async function detectYolo(det, canvas, { mode = "fast", iouThr = 0.5, maxDet = 300, size = null, conf: confOverride = null } = {}) {
  const { meta } = det;
  const m = meta.modes?.[mode] || meta.modes?.fast || { tiles: meta.tiles, conf: meta.conf };
  const conf = confOverride ?? m.conf ?? 0.3;
  const sz = size && meta.dynamic ? size : null;
  const cand = await runRegion(det, canvas, [0, 0, canvas.width, canvas.height], conf, sz);
  if (m.tiles) {
    // Tiles enlarge small textures. Measured on VisDrone patches with no labelled object (scripts/train_visdrone.py
    // fp-bench): with tiles the drone model invented 1.6 vehicles per patch, without them 0.2, while tiles
    // still roughly double what it finds of tiny people. So a mode may keep tile boxes only for some classes.
    const only = m.tile_classes ? new Set(m.tile_classes) : null;
    for (const r of tilesFor(canvas.width, canvas.height, m.tiles)) {
      const got = await runRegion(det, canvas, r, conf, sz);
      cand.push(...(only ? got.filter((c) => only.has(meta.names[c.k])) : got));
    }
  }
  cand.sort((p, q) => q.score - p.score);
  const keep = [];
  for (const c of cand) {
    if (keep.length >= maxDet) break;
    if (keep.some((x) => x.k === c.k && iou(x.box, c.box) > iouThr)) continue;
    keep.push(c);
  }
  // open-vocabulary models: a threshold per name, and everyday words that are only there to absorb boxes
  const ignore = new Set(meta.ignore || []);
  return keep.filter((c) => !ignore.has(meta.names[c.k]) && c.score >= (meta.class_conf?.[meta.names[c.k]] ?? conf)).map((c) => {
    const [x, y, w, h] = c.box.map((z) => Math.round(z));
    return { class: MAP[meta.names[c.k]] || meta.names[c.k], raw_class: meta.names[c.k], score: Math.round(c.score * 100) / 100,
      bbox: [Math.max(0, x), Math.max(0, y), w, h] };
  });
}
