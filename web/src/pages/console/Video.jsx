import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Empty, Skeleton } from "../../components/ui";

export default function Video() {
  const [state, setState] = useState({ loading: true, data: null });
  useEffect(() => {
    fetch("/data/video_compare.json").then((r) => (r.ok ? r.json() : null)).catch(() => null)
      .then((data) => setState({ loading: false, data }));
  }, []);
  const d = state.data;
  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1 className="d-2">Real video</h1>
          <p className="lede">The same agent on real footage. YOLO finds the objects, a vision-language model writes each caption,
            and the two are merged into the same detections the text frames use.</p>
        </div>
      </div>
      {state.loading ? <Skeleton h={300} /> : !d ? (
        <Empty title="No real footage has been processed yet"
          action={<Link className="btn small ghost" to="/console/replay?run=07_noisy_inputs">Meanwhile, replay the noisy-input test</Link>}>
          <p style={{ margin: "0 0 12px" }}>Video runs offline on a laptop, so the deployed agent stays free and fast. Put a short aerial clip in
            data/video, then run these commands. The frames, the YOLO and caption comparison and a new replayable run appear here.</p>
          <pre className="code">{`pip install -r requirements-offline.txt
python scripts/video_ingest.py --video data/video/clip.mp4 --zone driveway --vlm ollama --clip
python scripts/build.py`}</pre>
        </Empty>
      ) : (
        <>
          <p className="muted" style={{ marginTop: 0 }}>{d.frames.length} frames. Captions by {d.vlm === "ollama" ? "a local model through Ollama" : d.vlm}. {d.credit}</p>
          <Link className="btn small" to="/console/replay?run=10_real_video" style={{ marginBottom: 22 }}>Replay this footage</Link>
          <div className="contact">
            {d.frames.map((f) => (
              <figure key={f.image}>
                <img src={f.image} alt={f.vlm || "Video frame"} loading="lazy" style={{ borderRadius: 4, aspectRatio: "16/9", objectFit: "cover", width: "100%" }} />
                <figcaption>
                  <span className="num" style={{ fontSize: 16 }}>{f.time}</span>
                  <span><strong style={{ fontWeight: 600 }}>Caption</strong> {f.vlm || "none"}</span>
                  <span className="muted"><strong style={{ fontWeight: 600 }}>YOLO</strong> {f.yolo.join(", ") || "nothing"}</span>
                  {f.clip && <span className="muted"><strong style={{ fontWeight: 600 }}>CLIP</strong> {f.clip}</span>}
                  <span><strong style={{ fontWeight: 600 }}>Merged</strong> {f.fused.join(", ") || "nothing"}</span>
                </figcaption>
              </figure>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
