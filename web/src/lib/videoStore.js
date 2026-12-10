/* Your original video stays in this browser (IndexedDB), keyed by run, so Replay can play the real
   clip with the agent's boxes on top. It is never uploaded; only small frames go to the server.
   The newest few clips are kept. */
const DB = "vigil-videos", STORE = "clips", KEEP = 4;

function open() {
  return new Promise((resolve, reject) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE);
    r.onsuccess = () => resolve(r.result);
    r.onerror = () => reject(r.error);
  });
}

function tx(db, mode, fn) {
  return new Promise((resolve, reject) => {
    const t = db.transaction(STORE, mode);
    const out = fn(t.objectStore(STORE));
    t.oncomplete = () => resolve(out?.result);
    t.onerror = () => reject(t.error);
  });
}

export async function saveVideo(runId, file) {
  try {
    const db = await open();
    await tx(db, "readwrite", (s) => s.put({ blob: file, name: file.name, saved: Date.now() }, runId));
    const keys = await tx(db, "readonly", (s) => s.getAllKeys());
    const all = await Promise.all(keys.map(async (k) => [k, (await tx(db, "readonly", (s) => s.get(k)))?.saved || 0]));
    const old = all.sort((p, q) => q[1] - p[1]).slice(KEEP);
    if (old.length) await tx(db, "readwrite", (s) => old.forEach(([k]) => s.delete(k)));
    return true;
  } catch {
    return false;      // private browsing or no space: replay falls back to the uploaded frames
  }
}

export async function loadVideo(runId) {
  try {
    const db = await open();
    const rec = await tx(db, "readonly", (s) => s.get(runId));
    return rec?.blob || null;
  } catch {
    return null;
  }
}
