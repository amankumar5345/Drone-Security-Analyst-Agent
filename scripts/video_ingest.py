"""Real-video path (runs OFFLINE on your laptop; needs requirements-offline.txt).

  python scripts/video_ingest.py --video data/video/clip.mp4 --zone driveway --vlm ollama --clip

1. OpenCV samples the clip at --fps and saves thumbnails to web/public/data/video/
2. YOLO (Ultralytics, nano) detects objects  -> structured Detections (counts, boxes)
3. A VLM writes a one-line caption per frame -> rich description (colour, action, context)
   --vlm ollama : local model via Ollama (free, private)   [OLLAMA_VLM_MODEL]
   --vlm gemini : Gemini free tier via its OpenAI-compatible endpoint (rate-limited)
4. Fusion: YOLO decides WHAT is there; the caption adds colour/make/action via the text parser
5. Optional --clip: CLIP zero-shot labels, for the perception comparison in the report
6. Writes scenarios/10_real_video.yaml (same schema as text scenarios) and
   web/public/data/video_compare.json, then run `python scripts/build.py`.
All model outputs are cached in cache/*.jsonl, so re-runs cost nothing.
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")

import yaml  # noqa: E402

from agent.cache import JsonlCache  # noqa: E402
from agent.config import env  # noqa: E402
from agent.perception import regex  # noqa: E402

OUT_IMG = ROOT / "web" / "public" / "data" / "video"
COCO_MAP = {"person": ("person", None), "car": ("vehicle", "car"), "truck": ("vehicle", "truck"),
            "bus": ("vehicle", "van"), "motorcycle": ("vehicle", "motorbike"), "bicycle": ("vehicle", "bicycle"),
            "dog": ("animal", "dog"), "cat": ("animal", "cat"), "cow": ("animal", "cow"),
            "suitcase": ("package", None), "backpack": (None, "backpack"), "handbag": (None, "bag")}
CAPTION_PROMPT = ("You are a security drone camera. In ONE sentence (max 25 words) describe the people, vehicles "
                  "(colour, type, make if readable) and what they are doing. No speculation.")
CLIP_LABELS = ["a person walking", "a person standing still", "a car parked", "a car driving", "a truck",
               "an empty driveway", "a delivery van", "a motorbike", "a dog", "smoke or fire"]


def sample(video: Path, fps: float, max_frames: int) -> list[Path]:
    import cv2
    cap = cv2.VideoCapture(str(video))
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step = max(int(round(src_fps / fps)), 1)
    OUT_IMG.mkdir(parents=True, exist_ok=True)
    paths, i = [], 0
    while len(paths) < max_frames:
        ok, frame = cap.read()
        if not ok:
            break
        if i % step == 0:
            h, w = frame.shape[:2]
            scale = 640 / max(w, 1)
            frame = cv2.resize(frame, (640, int(h * scale)))
            p = OUT_IMG / f"frame_{len(paths) + 1:04d}.jpg"
            cv2.imwrite(str(p), frame, [cv2.IMWRITE_JPEG_QUALITY, 82])
            paths.append(p)
        i += 1
    cap.release()
    return paths


def yolo_detect(paths: list[Path]) -> list[list[dict]]:
    from ultralytics import YOLO
    model = YOLO("yolov8n.pt")
    out = []
    for p in paths:
        r = model(str(p), verbose=False)[0]
        dets, extras = [], []
        for b in r.boxes:
            name = r.names[int(b.cls)]
            conf = float(b.conf)
            if conf < 0.35 or name not in COCO_MAP:
                continue
            cls, sub = COCO_MAP[name]
            if cls is None:
                extras.append(sub)
                continue
            x1, y1, x2, y2 = (float(v) for v in b.xyxy[0])
            dets.append({"obj_class": cls, "subtype": sub, "confidence": round(conf, 2), "source": "yolo",
                         "bbox": [round(x1), round(y1), round(x2 - x1), round(y2 - y1)], "attributes": []})
        for d in dets:
            if d["obj_class"] == "person":
                d["attributes"] = sorted(set(extras))
        out.append(dets)
    return out


def caption(paths: list[Path], backend: str) -> list[str]:
    cache = JsonlCache("vlm")
    caps = []
    for p in paths:
        key = JsonlCache.key("vlm", backend, CAPTION_PROMPT, p.name, str(p.stat().st_size))
        c = cache.get(key)
        if c is None:
            if backend == "ollama":
                import ollama
                r = ollama.chat(model=env("OLLAMA_VLM_MODEL", "moondream"),
                                messages=[{"role": "user", "content": CAPTION_PROMPT, "images": [str(p)]}])
                c = r["message"]["content"].strip()
            elif backend == "gemini":
                from openai import OpenAI
                client = OpenAI(base_url=env("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                                api_key=env("GEMINI_API_KEY"))
                b64 = base64.b64encode(p.read_bytes()).decode()
                r = client.chat.completions.create(model=env("GEMINI_MODEL"), messages=[{"role": "user", "content": [
                    {"type": "text", "text": CAPTION_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}])
                c = r.choices[0].message.content.strip()
                time.sleep(7)  # stay under the free-tier requests-per-minute limit
            else:
                c = ""
            cache.put(key, c)
        caps.append(c)
        print(f"  {p.name}: {c[:90]}")
    return caps


def clip_labels(paths: list[Path]) -> list[str]:
    import torch
    from PIL import Image
    from transformers import CLIPModel, CLIPProcessor
    model = CLIPModel.from_pretrained("openai/clip-vit-base-patch32")
    proc = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32")
    out = []
    for p in paths:
        inputs = proc(text=CLIP_LABELS, images=Image.open(p), return_tensors="pt", padding=True)
        with torch.no_grad():
            probs = model(**inputs).logits_per_image.softmax(dim=1)[0]
        i = int(probs.argmax())
        out.append(f"{CLIP_LABELS[i]} ({float(probs[i]):.2f})")
    return out


def fuse(dets: list[dict], cap: str, zone: str) -> list[dict]:
    """YOLO says what is there; the caption adds colour, make and action."""
    parsed = regex.perceive(cap, zone) if cap else []
    for d in dets:
        d["zone"] = zone
        match = next((x for x in parsed if x.obj_class == d["obj_class"]), None)
        if match:
            for k in ("color", "make", "model", "action"):
                if getattr(match, k) and not d.get(k):
                    d[k] = getattr(match, k)
            if match.subtype and not d.get("subtype"):
                d["subtype"] = match.subtype
            d["attributes"] = sorted(set(d["attributes"]) | set(match.attributes))
    for x in parsed:   # things the VLM saw but YOLO did not (e.g. smoke)
        if x.obj_class in ("fire", "smoke") and not any(d["obj_class"] == x.obj_class for d in dets):
            dets.append({**x.model_dump(exclude={"entity_id"}), "source": "vlm"})
    return dets


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--fps", type=float, default=1.0)
    ap.add_argument("--max", type=int, default=60)
    ap.add_argument("--zone", default="driveway")
    ap.add_argument("--start", default="2026-12-09T18:30:00+05:30")
    ap.add_argument("--vlm", choices=["ollama", "gemini", "none"], default="ollama")
    ap.add_argument("--clip", action="store_true")
    ap.add_argument("--title", default="Real footage")
    ap.add_argument("--source-credit", default="")
    a = ap.parse_args()

    paths = sample(Path(a.video), a.fps, a.max)
    print(f"sampled {len(paths)} frames")
    dets = yolo_detect(paths)
    caps = caption(paths, a.vlm)
    clips = clip_labels(paths) if a.clip else [None] * len(paths)
    start = datetime.fromisoformat(a.start)
    frames, compare = [], []
    for i, (p, d, c, cl) in enumerate(zip(paths, dets, caps, clips)):
        ts = start + timedelta(seconds=i / a.fps)
        fused = fuse([dict(x) for x in d], c, a.zone)
        frames.append({"t": ts.strftime("%H:%M:%S"), "description": c or ", ".join(x["obj_class"] for x in d) or "no objects",
                       "caption": c, "image": f"/data/video/{p.name}", "source": "video", "detections": fused,
                       **({"telemetry": {"zone": a.zone, "alt_m": 40, "battery_pct": 90, "drone_state": "HOVER"}} if i == 0 else {})})
        compare.append({"image": f"/data/video/{p.name}", "time": ts.strftime("%H:%M:%S"),
                        "yolo": [f"{x.get('subtype') or x['obj_class']} {x['confidence']}" for x in d],
                        "vlm": c, "clip": cl, "fused": [" ".join(str(v) for v in (x.get('color'), x.get('make'), x.get('subtype') or x['obj_class']) if v) for x in fused]})
    sc = {"id": "10_real_video", "split": "video", "title": a.title,
          "blurb": f"Real aerial footage through YOLO + {a.vlm.upper()} captions. {a.source_credit}".strip(),
          "start": start.isoformat(), "frames": frames, "ground_truth": {"alerts": [], "entities": []}}
    (ROOT / "scenarios" / "10_real_video.yaml").write_text(yaml.safe_dump(sc, sort_keys=False, allow_unicode=True))
    (ROOT / "web" / "public" / "data" / "video_compare.json").write_text(json.dumps(
        {"vlm": a.vlm, "clip": a.clip, "credit": a.source_credit, "frames": compare}, indent=1))
    print("wrote scenarios/10_real_video.yaml — now run: python scripts/build.py")


if __name__ == "__main__":
    main()
