/* How did the drone's view move between two frames? Pan and zoom, estimated in the browser.
   Coarse-to-fine search on small grayscale copies: try zooms and shifts at 64 px wide, refine at
   128 px, and score each guess by how well the shifted previous frame matches the current one.
   Returns {m: [s, 0, tx, 0, s, ty]} mapping old pixels to new ones (in the uploaded frame's pixels),
   {cut: true} when nothing lines up (the drone turned or flew elsewhere), or null when a frame has
   too little texture to tell (fog, night, a plain surface): then nothing is assumed to move. */

export function grayOf(canvas, w) {
  const h = Math.max(8, Math.round((canvas.height / canvas.width) * w));
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(canvas, 0, 0, w, h);
  const { data } = ctx.getImageData(0, 0, w, h);
  const g = new Float32Array(w * h);
  let sum = 0;
  for (let i = 0; i < w * h; i++) { g[i] = 0.299 * data[i * 4] + 0.587 * data[i * 4 + 1] + 0.114 * data[i * 4 + 2]; sum += g[i]; }
  const mean = sum / (w * h);
  let v = 0;
  for (let i = 0; i < g.length; i++) { g[i] -= mean; v += g[i] * g[i]; }
  const sd = Math.sqrt(v / g.length);
  for (let i = 0; i < g.length; i++) g[i] /= sd || 1;
  return { w, h, g, sd };
}

// mean |cur(p) - prev(q)| where p = s * (q - C) + C + t, sampled on a grid of cur pixels
function cost(prev, cur, s, tx, ty, stride) {
  const cx = cur.w / 2, cy = cur.h / 2;
  let tot = 0, n = 0;
  for (let y = 1; y < cur.h - 1; y += stride) {
    for (let x = 1; x < cur.w - 1; x += stride) {
      const qx = Math.round((x - cx - tx) / s + cx), qy = Math.round((y - cy - ty) / s + cy);
      if (qx < 0 || qy < 0 || qx >= prev.w || qy >= prev.h) continue;
      tot += Math.abs(cur.g[y * cur.w + x] - prev.g[qy * prev.w + qx]);
      n++;
    }
  }
  const total = Math.ceil((cur.w - 2) / stride) * Math.ceil((cur.h - 2) / stride);
  return n > total * 0.4 ? tot / n : Infinity;     // too little overlap is not a match
}

export function estimateMotion(prevCanvas, curCanvas, outWidth) {
  const a64 = grayOf(prevCanvas, 64), b64 = grayOf(curCanvas, 64);
  if (a64.sd < 6 || b64.sd < 6) return null;      // too flat to tell
  let best = { c: Infinity, s: 1, tx: 0, ty: 0 };
  for (const s of [0.88, 0.94, 1, 1.06, 1.13]) {
    for (let ty = -14; ty <= 14; ty++) {
      for (let tx = -22; tx <= 22; tx++) {
        const c = cost(a64, b64, s, tx, ty, 2);
        if (c < best.c) best = { c, s, tx, ty };
      }
    }
  }
  const a = grayOf(prevCanvas, 128), b = grayOf(curCanvas, 128);
  let fine = { c: Infinity, s: best.s, tx: best.tx * 2, ty: best.ty * 2 };
  for (const ds of [-0.03, 0, 0.03]) {
    for (let dy = -3; dy <= 3; dy++) {
      for (let dx = -3; dx <= 3; dx++) {
        const s = best.s + ds, tx = best.tx * 2 + dx, ty = best.ty * 2 + dy;
        const c = cost(a, b, s, tx, ty, 2);
        if (c < fine.c) fine = { c, s, tx, ty };
      }
    }
  }
  // unrelated views score about 1.1 (normalised intensities); a real match is well below that
  if (!isFinite(fine.c) || fine.c > 0.75) return { cut: true, score: isFinite(fine.c) ? +fine.c.toFixed(2) : null };
  const k = outWidth / 128, s = fine.s;
  const W = outWidth, H = outWidth * (b.h / b.w);
  // new = s * (old - C) + C + t  ->  new = s * old + (1 - s) * C + t
  const tx = (1 - s) * (W / 2) + fine.tx * k, ty = (1 - s) * (H / 2) + fine.ty * k;
  return { m: [+s.toFixed(3), 0, +tx.toFixed(1), 0, +s.toFixed(3), +ty.toFixed(1)], score: +fine.c.toFixed(2) };
}
