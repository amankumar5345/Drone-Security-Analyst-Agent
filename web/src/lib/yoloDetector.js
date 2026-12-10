/* YOLOv8n fine-tuned on VisDrone, running in the browser with ONNX Runtime Web (WebAssembly).
   Letterbox to the model size, run once, decode [1, 4 + classes, anchors], then per-class NMS.
   Output uses the same shape as COCO-SSD: { class, score, bbox: [x, y, w, h] } in canvas pixels. */

const MAP = { pedestrian: "person", people: "person", bicycle: "bicycle", car: "car", van: "van", truck: "truck",
  tricycle: "tricycle", "awning-tricycle": "tricycle", bus: "bus", motor: "motorcycle" };

let loading = null;

export function loadYolo(onStatus) {
  if (!loading) {
    loading = (async () => {
      onStatus?.("Loading the drone-trained detector (about 12 MB, cached after the first time)");
      const ort = await import("onnxruntime-web/wasm");
      ort.env.wasm.wasmPaths = "/ort/";
      ort.env.wasm.numThreads = self.crossOriginIsolated ? Math.min(4, navigator.hardwareConcurrency || 2) : 1;
      const meta = await (await fetch("/models/yolo-visdrone/meta.json")).json();
      const session = await ort.InferenceSession.create("/models/yolo-visdrone/model.onnx", { executionProviders: ["wasm"] });
      return { ort, session, meta, backend: "WebAssembly" };
    })().catch((e) => { loading = null; throw e; });
  }
  return loading;
}

function iou(a, b) {
  const x1 = Math.max(a[0], b[0]), y1 = Math.max(a[1], b[1]);
  const x2 = Math.min(a[0] + a[2], b[0] + b[2]), y2 = Math.min(a[1] + a[3], b[1] + b[3]);
  const inter = Math.max(0, x2 - x1) * Math.max(0, y2 - y1);
  return inter ? inter / (a[2] * a[3] + b[2] * b[3] - inter) : 0;
}

export async function detectYolo(det, canvas, { conf = 0.3, iouThr = 0.5, maxDet = 200 } = {}) {
  const { ort, session, meta } = det;
  const S = meta.imgsz;
  const scale = Math.min(S / canvas.width, S / canvas.height);
  const nw = Math.round(canvas.width * scale), nh = Math.round(canvas.height * scale);
  const px = Math.floor((S - nw) / 2), py = Math.floor((S - nh) / 2);
  const lb = document.createElement("canvas");
  lb.width = S; lb.height = S;
  const ctx = lb.getContext("2d");
  ctx.fillStyle = "rgb(114,114,114)"; ctx.fillRect(0, 0, S, S);
  ctx.drawImage(canvas, px, py, nw, nh);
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
    for (let c = 0; c < nc; c++) { const s = v[(4 + c) * n + a]; if (s > best) { best = s; k = c; } }
    if (best < conf) continue;
    const cx = v[a], cy = v[n + a], w = v[2 * n + a], h = v[3 * n + a];
    cand.push({ k, score: best, box: [(cx - w / 2 - px) / scale, (cy - h / 2 - py) / scale, w / scale, h / scale] });
  }
  cand.sort((p, q) => q.score - p.score);
  const keep = [];
  for (const c of cand) {
    if (keep.length >= maxDet) break;
    if (keep.some((x) => x.k === c.k && iou(x.box, c.box) > iouThr)) continue;
    keep.push(c);
  }
  return keep.map((c) => {
    const [x, y, w, h] = c.box.map((z) => Math.round(z));
    return { class: MAP[meta.names[c.k]] || meta.names[c.k], raw_class: meta.names[c.k], score: Math.round(c.score * 100) / 100,
      bbox: [Math.max(0, x), Math.max(0, y), w, h] };
  });
}
