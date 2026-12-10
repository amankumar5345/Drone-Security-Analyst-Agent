"""Uploaded-video analysis.

The browser samples the clip and runs COCO-SSD object detection, so the free server only
does light work: optional captions for a few key frames (Gemini free tier, rate-limited),
fusing detections with captions, then the normal agent pipeline and frame index.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from datetime import datetime, timedelta
from pathlib import Path

from agent import watchlist
from agent.cache import JsonlCache
from agent.config import env, load_property
from agent.perception import regex
from agent.pipeline import AgentSession
from agent.providers import get_chain
from agent.schemas import Detection, FrameInput, Telemetry

log = logging.getLogger("vigil.video")

# COCO class -> (obj_class, subtype). Accessories become person attributes.
COCO_MAP = {"person": ("person", None), "car": ("vehicle", "car"), "truck": ("vehicle", "truck"),
            "bus": ("vehicle", "bus"), "motorcycle": ("vehicle", "motorbike"), "bicycle": ("vehicle", "bicycle"),
            # VisDrone classes (from the drone-trained detector)
            "pedestrian": ("person", None), "people": ("person", None), "van": ("vehicle", "van"),
            "tricycle": ("vehicle", "tricycle"), "awning-tricycle": ("vehicle", "tricycle"), "motor": ("vehicle", "motorbike"),
            "dog": ("animal", "dog"), "cat": ("animal", "cat"), "cow": ("animal", "cow"), "horse": ("animal", "horse"),
            "bird": ("animal", "bird"), "suitcase": ("package", None),
            "backpack": (None, "backpack"), "handbag": (None, "bag"), "umbrella": (None, "umbrella")}
# real footage (scene mode): every object type counts in its own right, not just people and vehicles
SCENE_EXTRA = {"backpack": ("package", "backpack"), "handbag": ("package", "bag"), "suitcase": ("package", "suitcase"),
               "airplane": ("vehicle", "aircraft"), "train": ("vehicle", "train"), "boat": ("vehicle", "boat"),
               "sheep": ("animal", "sheep"), "elephant": ("animal", "elephant"), "bear": ("animal", "bear"),
               "zebra": ("animal", "zebra"), "giraffe": ("animal", "giraffe")}
# knives and bats from the 80-class model, plus every name in the watch list's weapons group
WEAPONS = {"knife", "baseball bat", "scissors"} | {n for n, v in watchlist.items().items() if v["alert"] == "V_WEAPON"}
# fixtures and furniture: drawn live in the browser, but not tracked or logged by the agent
SCENE_IGNORE = {"bench", "chair", "potted plant", "traffic light", "fire hydrant", "stop sign", "parking meter",
                "tv", "dining table", "couch", "bed", "toilet", "sink", "refrigerator", "oven", "microwave", "clock",
                "vase", "book", "laptop", "keyboard", "mouse", "remote", "cell phone", "toaster", "hair drier",
                "toothbrush", "teddy bear", "kite", "frisbee", "sports ball", "wine glass", "cup", "fork", "spoon",
                "bowl", "banana", "apple", "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut",
                "cake", "bottle", "tie", "umbrella", "skis", "snowboard", "skateboard", "surfboard", "tennis racket",
                "baseball glove"}
CAPTION_PROMPT = ("You are a security drone camera. In ONE sentence (max 25 words) describe the people, vehicles "
                  "(colour, type, make if readable) and what they are doing. No speculation.")


def map_coco(raw: list[dict], zone: str, min_score: float = 0.5, objects: bool = False) -> list[Detection]:
    # boxes from the drone-trained detector carry source "yolo-visdrone" and a lower useful threshold
    """Browser detections {class, score, bbox, color?} -> Detections."""
    dets, extras = [], []
    for r in raw:
        name, score = r.get("class"), float(r.get("score", 0))
        if score < min_score:
            continue
        # a name on the watch list (and not one of the standard people/vehicle classes) is tracked the way
        # the list says, even if the 80-class model's noisy version of it is normally ignored
        w = watchlist.lookup(name) if objects and (name not in COCO_MAP or COCO_MAP[name][0] is None) else None
        if w and not w["report"]:
            continue
        if objects and name in SCENE_IGNORE and not w:
            continue
        if w:
            cls, sub = w["class"], name
        elif objects and (name in SCENE_EXTRA or name not in COCO_MAP):
            cls, sub = SCENE_EXTRA.get(name, ("other", name))
        elif name not in COCO_MAP:
            continue
        else:
            cls, sub = COCO_MAP[name]
        if cls is None:
            extras.append(sub)
            continue
        d = Detection(obj_class=cls, subtype=sub, zone=zone, confidence=round(score, 2), source=r.get("source", "coco-ssd"),
                      bbox=[round(float(v)) for v in (r.get("bbox") or [])][:4] or None)
        if cls == "vehicle" and r.get("color"):
            d.color = r["color"]
        if r.get("moving") is not None:
            if cls == "vehicle":
                d.action = "entering" if r["moving"] else "parked"
            elif cls == "person":
                d.action = "walking" if r["moving"] else "standing"
        dets.append(d)
    for d in dets:
        if d.obj_class == "person":
            d.attributes = sorted(set(extras))
    return dets


def fuse(dets: list[Detection], caption: str | None, zone: str) -> list[Detection]:
    """Detector decides WHAT is there; the caption adds colour, make, action and hazards."""
    if not caption:
        return dets
    parsed = regex.perceive(caption, zone)
    for d in dets:
        m = next((x for x in parsed if x.obj_class == d.obj_class and (not x.subtype or not d.subtype or x.subtype == d.subtype)), None)
        if m:
            for k in ("color", "make", "model", "action"):
                if getattr(m, k) and not getattr(d, k):
                    setattr(d, k, getattr(m, k))
            d.attributes = sorted(set(d.attributes) | set(m.attributes))
            d.source = "coco-ssd+vlm"
    for x in parsed:
        if x.obj_class in ("fire", "smoke") and not any(d.obj_class == x.obj_class for d in dets):
            x.source = "vlm"
            dets.append(x)
    return dets


def describe(dets: list[Detection]) -> str:
    """Plain description from detections, used when there is no caption (keeps the index searchable)."""
    if not dets:
        return "No people or vehicles in view"
    groups: dict[str, int] = {}
    for d in dets:
        label = " ".join(x for x in (d.color, d.make, d.subtype or d.obj_class) if x)
        groups[label] = groups.get(label, 0) + 1
    parts = []
    for lbl, n in sorted(groups.items(), key=lambda kv: -kv[1]):
        if n == 1:
            parts.append(f"{'an' if lbl[0] in 'aeiou' else 'a'} {lbl}")
        else:
            plural = lbl[:-6] + "people" if lbl.endswith("person") else lbl + ("es" if lbl.endswith("bus") else "s")
            parts.append(f"{n} {plural}")
    txt = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
    return txt[0].upper() + txt[1:] + " in view"


def caption_image(jpeg: bytes) -> str | None:
    """One caption from the free Gemini vision endpoint (or GROQ_VISION_MODEL). None if unavailable."""
    chain = get_chain()
    providers = [p for p in chain.providers if p.name == "gemini"]
    if env("GROQ_VISION_MODEL"):
        providers += [p for p in chain.providers if p.name == "groq"]
    if not providers:
        return None
    cache = JsonlCache("vlm")
    key = JsonlCache.key("vlm-upload", CAPTION_PROMPT, hashlib.sha256(jpeg).hexdigest())
    hit = cache.get(key)
    if hit is not None:
        return hit
    b64 = base64.b64encode(jpeg).decode()
    msg = [{"role": "user", "content": [{"type": "text", "text": CAPTION_PROMPT},
                                         {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]
    for p in providers:
        try:
            model = env("GROQ_VISION_MODEL") if p.name == "groq" else p.model
            resp = p.client.chat.completions.create(model=model, messages=msg, temperature=0.2, max_tokens=80)
            text = (resp.choices[0].message.content or "").strip()
            if text:
                cache.put(key, text)
                return text
        except Exception as e:  # noqa: BLE001 - captions are optional
            log.warning("caption via %s failed: %s", p.name, e)
    return None


def pick_keyframes(frames: list[dict], limit: int) -> set[int]:
    """Caption frames where the set of detected classes changes, then fill evenly up to the limit."""
    picks, prev = [], None
    for i, f in enumerate(frames):
        sig = tuple(sorted(d.get("class", "") for d in f.get("detections", []) if d.get("score", 0) >= 0.5))
        if sig != prev:
            picks.append(i)
        prev = sig
    if len(picks) > limit:
        step = len(picks) / limit
        picks = [picks[int(k * step)] for k in range(limit)]
    elif len(picks) < limit and frames:
        step = max(1, len(frames) // max(1, limit - len(picks)))
        picks += [i for i in range(0, len(frames), step) if i not in picks][: limit - len(picks)]
    return set(picks)


def analyze(job: dict, conn, media_dir: Path, progress, lock=None) -> dict:
    """Run one uploaded video through captioning + the agent. `progress(stage, done, total)` reports status."""
    frames = job["frames"]
    run_id = job["run_id"]
    start = job["start_dt"]
    captions: dict[int, str] = {}
    chain = get_chain()
    limit = int(env("VIDEO_CAPTION_MAX", "10"))
    spacing = float(env("VIDEO_CAPTION_SPACING_S", "6.5"))
    if chain.available and any(p.name == "gemini" for p in chain.providers) and limit > 0:
        keys = sorted(pick_keyframes(frames, limit))
        for n, i in enumerate(keys):
            progress("captioning", n, len(keys))
            jpeg = (media_dir / frames[i]["file"]).read_bytes()
            t0 = time.time()
            c = caption_image(jpeg)
            if c:
                captions[i] = c
            if n < len(keys) - 1:
                time.sleep(max(0.0, spacing - (time.time() - t0)))   # stay under the free requests-per-minute limit

    progress("analysing", 0, len(frames))
    from contextlib import nullcontext
    with lock or nullcontext():
        return _run_scene(job, conn, media_dir, progress, frames, captions, run_id, start)


def _run_scene(job, conn, media_dir, progress, frames, captions, run_id, start) -> dict:
    """Real footage: the agent builds its own map, areas, logs and alerts from the video (agent/scene.py)."""
    from PIL import Image

    from agent.scene import SceneSession
    try:
        with Image.open(media_dir / frames[0]["file"]) as im:
            w, h = im.size
    except OSError:
        w, h = 512, 288                    # the browser sends 512 px wide frames
    import statistics
    gaps = [b["t_s"] - a["t_s"] for a, b in zip(frames, frames[1:]) if b["t_s"] > a["t_s"]]
    interval = max(job.get("interval_s", 1.0), statistics.median(gaps) if gaps else 0)   # trust the frame times
    s = SceneSession(run_id, job["title"], w, h, start, conn=conn, areas=job.get("areas"),
                     interval_s=interval, detector=job.get("detector", "coco-ssd"))
    for i, f in enumerate(frames):
        s.process(i, float(f["t_s"]), [dict(d) for d in f.get("detections", [])], f.get("camera"),
                  f"/media/{job['id']}/{f['file']}", captions.get(i))
        if i % 5 == 0:
            progress("analysing", i + 1, len(frames))
    bundle = s.finish()
    bundle["scenario"]["blurb"] = job.get("blurb")
    bundle["stats"]["captions"] = len(captions)
    from agent import index
    bundle["summaries"] = index.get_summaries(conn, run_id)
    conn.commit()
    (media_dir / "run.json").write_text(json.dumps(bundle, default=str))
    return bundle


def _run_agent(job, conn, media_dir, progress, frames, captions, zone, z, run_id, start) -> dict:
    session = AgentSession(run_id, run_id, job["title"], conn=conn, use_llm=False, feedback=job.get("feedback"))
    battery = 88.0
    for i, f in enumerate(frames):
        ts = start + timedelta(seconds=float(f["t_s"]))
        dets = map_coco(f.get("detections", []), zone, min_score=0.3 if job.get("detector") == "yolo-visdrone" else 0.5)
        cap = captions.get(i)
        dets = fuse(dets, cap, zone)
        battery -= 0.02
        tel = Telemetry(zone=zone, lat=z["lat"], lon=z["lon"], alt_m=40, battery_pct=round(battery, 1), drone_state="HOVER")
        fi = FrameInput(seq=i + 1, ts=ts.isoformat(), description=cap or describe(dets), caption=cap,
                        image_path=f"/media/{job['id']}/{f['file']}", telemetry=tel, source="video", detections=dets)
        session.process(fi)
        if i % 5 == 0:
            progress("analysing", i + 1, len(frames))
    result = session.finish()
    bundle = {
        "run_id": run_id,
        "scenario": {"id": run_id, "title": job["title"], "blurb": job.get("blurb"), "start": session.first_ts},
        "frames": [], "events": session.event_log, "alerts": [a.model_dump() for a in session.alerts.alerts],
        "entities": result["entities"], "one_sentence": result["one_sentence"], "paragraph": result["paragraph"],
        "stats": {**result["stats"], "captions": len(captions), "uploaded": True, "detector": job.get("detector", "coco-ssd")},
    }
    from agent import index
    bundle["frames"] = _frames_for_bundle(conn, run_id)
    bundle["summaries"] = index.get_summaries(conn, run_id)
    conn.commit()
    (media_dir / "run.json").write_text(json.dumps(bundle, default=str))
    return bundle


def _frames_for_bundle(conn, run_id: str) -> list[dict]:
    from agent import index
    rows = index.query_frames(conn, run_id, limit=1000)["frames"]
    out = []
    for r in rows:
        out.append({"frame_id": r["frame_id"], "run_id": run_id, "seq": r["seq"], "ts": r["ts"], "description": r["description"],
                    "caption": r["caption"], "source": r["source"], "image_url": r["image_url"], "perception": r["perception"],
                    "telemetry": {"zone": r["zone"], "lat": r["lat"], "lon": r["lon"], "alt_m": r["alt_m"],
                                  "battery_pct": r["battery_pct"], "drone_state": r["drone_state"]} if r["telemetry_ok"] else None,
                    "detections": r["detections"]})
    return out


def parse_start(hhmm: str | None) -> datetime:
    """Clock time the clip starts at, on today's date in the property's timezone."""
    tz = datetime.fromisoformat("2026-01-01T00:00:00" + load_property().raw.get("timezone", "+00:00")).tzinfo
    now = datetime.now(tz)
    if hhmm:
        h, m = (int(x) for x in hhmm.split(":"))
        return now.replace(hour=h, minute=m, second=0, microsecond=0)
    return now.replace(microsecond=0)
