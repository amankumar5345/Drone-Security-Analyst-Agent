/* Draw the areas that matter on the first frame of your video: drag to draw a box, name it, pick
   what it means. The agent applies its rules to these areas; without any, it splits the scene
   into a grid fixed to the ground. Rectangles are stored as fractions of the frame. */
import { useEffect, useRef, useState } from "react";
import { grabFrame, openVideo } from "../lib/videoAnalyze";

export const KINDS = { restricted: "Restricted", no_parking: "No parking", watch: "Watch" };
const KIND_COLOR = { restricted: "var(--heat-high)", no_parking: "var(--heat-medium)", watch: "var(--clear)" };

export default function AreaEditor({ file, image, areas, setAreas }) {
  const [img, setImg] = useState(image || null);
  const [draft, setDraft] = useState(null);
  const box = useRef(null);
  useEffect(() => { if (image) setImg(image); }, [image]);
  useEffect(() => {
    if (!file) return undefined;
    let alive = true, opened;
    setImg(null);
    (async () => {
      try {
        opened = await openVideo(file);
        const { thumb } = await grabFrame(opened.video, Math.min(0.5, opened.duration / 2));
        if (alive) setImg(thumb.toDataURL("image/jpeg", 0.8));
      } catch { /* the main form reports unreadable files */ } finally { if (opened) URL.revokeObjectURL(opened.url); }
    })();
    return () => { alive = false; };
  }, [file]);

  const at = (e) => {
    const r = box.current.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const down = (e) => { e.currentTarget.setPointerCapture(e.pointerId); const p = at(e); setDraft({ a: p, b: p }); };
  const move = (e) => draft && setDraft({ ...draft, b: at(e) });
  const up = () => {
    if (!draft) return;
    const [x1, y1] = draft.a, [x2, y2] = draft.b;
    const rect = [Math.min(x1, x2), Math.min(y1, y2), Math.abs(x2 - x1), Math.abs(y2 - y1)];
    setDraft(null);
    if (rect[2] < 0.03 || rect[3] < 0.03) return;          // a click, not a box
    setAreas([...areas, { name: `Area ${areas.length + 1}`, kind: "restricted", rect: rect.map((v) => +v.toFixed(4)) }]);
  };
  const r2s = ([x, y, w, h]) => ({ left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${h * 100}%` });

  return (
    <div className="area-editor">
      <div>
        <p className="label" style={{ margin: "0 0 6px" }}>Mark areas on the first frame (optional)</p>
        <div ref={box} className="area-canvas" onPointerDown={down} onPointerMove={move} onPointerUp={up}
          role="application" aria-label="Drag on the frame to draw an area">
          {img ? <img src={img} alt="First frame of your video" draggable={false} /> : <div className="skel" style={{ aspectRatio: "16 / 9" }} />}
          {areas.map((a, i) => (
            <span key={i} className="area-box" style={{ ...r2s(a.rect), "--c": KIND_COLOR[a.kind] }}><b>{a.name}</b></span>
          ))}
          {draft && <span className="area-box drawing" style={r2s([Math.min(draft.a[0], draft.b[0]), Math.min(draft.a[1], draft.b[1]),
            Math.abs(draft.b[0] - draft.a[0]), Math.abs(draft.b[1] - draft.a[1])])} />}
        </div>
      </div>
      <div className="area-list">
        {areas.length === 0 ? (
          <p className="small muted" style={{ margin: 0 }}>Drag on the frame to draw an area, for example a gate, a doorway or a no-parking strip.
            Without areas the agent splits the scene into a grid fixed to the ground, and still reports loitering, running, gatherings and after-hours movement.</p>
        ) : areas.map((a, i) => (
          <div key={i} className="area-row">
            <span className="swatch" style={{ background: KIND_COLOR[a.kind] }} />
            <input className="input" value={a.name} maxLength={40} aria-label="Area name"
              onChange={(e) => setAreas(areas.map((x, k) => (k === i ? { ...x, name: e.target.value } : x)))} />
            <select className="select" value={a.kind} aria-label="What this area means"
              onChange={(e) => setAreas(areas.map((x, k) => (k === i ? { ...x, kind: e.target.value } : x)))}>
              {Object.entries(KINDS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
            </select>
            <button type="button" className="link-btn" onClick={() => setAreas(areas.filter((_, k) => k !== i))}>Remove</button>
          </div>
        ))}
        {areas.length > 0 && (
          <p className="small muted" style={{ margin: "6px 0 0" }}>Restricted: alert when a person is inside. No parking: alert when a vehicle stops there.
            Watch: tell me when anything enters.</p>
        )}
      </div>
    </div>
  );
}
