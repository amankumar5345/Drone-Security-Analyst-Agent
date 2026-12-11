"""Uploaded-video analysis (the "Video file" option on Live video).

The browser samples the whole clip at about one frame a second and runs the detectors on each frame
(drone-trained YOLOv8n in its accurate mode, plus the watch list), so the free server needs no GPU.
Here the footage engine (agent/scene.py) tracks objects and applies the footage rules frame by frame,
and the vision model is called only on events (a new object, an object changing area, or every 10 s),
at most VISION_MAX_PER_VIDEO times per video, with answers cached by image. Frames it does not see keep
a description built from the detections. Also: the mapping from detector classes to tracked objects.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import time
from datetime import datetime
from pathlib import Path

from agent import watchlist
from agent.config import env, load_property
from agent.schemas import Detection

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



# Vehicles count only when the detector is at least this sure (50% by default). Lower, empty roads, roofs and
# shadows became cars and trucks that were not there. The browser applies the same floor before drawing boxes.
def vehicle_min_score() -> float:
    try:
        return float(env("VEHICLE_MIN_SCORE", "0.5") or 0.5)
    except ValueError:
        return 0.5


def map_coco(raw: list[dict], zone: str, min_score: float = 0.5, objects: bool = False) -> list[Detection]:
    # boxes from the drone-trained detector carry source "yolo-visdrone" and a lower useful threshold
    """Browser detections {class, score, bbox, color?} -> Detections."""
    dets, extras = [], []
    vmin = vehicle_min_score()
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
        if cls == "vehicle" and score < vmin:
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


def analyze(job: dict, conn, media_dir: Path, progress, lock=None) -> dict:
    """An uploaded clip, processed as a whole (not as it plays): the browser sampled it at about one
    frame a second and detected objects; here the footage engine tracks them frame by frame, and the
    vision model is called only when something changes (see VisionPlan). `progress(stage, done, total)`."""
    from contextlib import nullcontext
    return _run_scene(job, conn, media_dir, progress, job["frames"], job["run_id"], job["start_dt"], lock or nullcontext())


class VisionPlan:
    """When to ask the vision model about a frame of an uploaded clip. Event-triggered, never per frame: the
    first frame, a new kind of object, the drone cutting to a new view, an object that changed area, or
    `every_s` seconds since the last look. The decision is made before the frame is processed, so what the
    model says (its vehicle count, above all) already applies to that frame. At most `cap` looks per video;
    answers are cached by image, so a re-run costs nothing."""

    def __init__(self, cap: int, every_s: float, min_gap_s: float = 3.0):
        # min_gap_s: in a busy scene something new appears almost every frame; looks stay this far apart
        self.cap, self.every_s, self.min_gap_s = cap, every_s, min_gap_s
        self.kinds: set[str] = set()
        self.zone: dict[str, str | None] = {}
        self.moved = False                         # an object changed area in the frame just processed
        self.last_t: float | None = None
        self.calls = self.cached = self.failed = self.skipped = 0
        self.reasons: dict[str, int] = {}
        self.resting: str | None = None           # set when every vision model's quota is used up

    def due(self, t_s: float, raw: list[dict], camera: dict | None = None) -> str | None:
        """raw: the browser's boxes for the frame about to be processed."""
        vmin = vehicle_min_score()
        kinds = {r.get("class") for r in raw
                 if float(r.get("score", 0)) >= (vmin if COCO_MAP.get(r.get("class"), (None,))[0] == "vehicle" else 0.3)}
        new = bool(kinds - self.kinds)
        self.kinds |= kinds
        moved, self.moved = self.moved, False
        if self.resting or self.calls + self.cached >= self.cap:
            return None
        if self.last_t is None:
            return "first frame"
        if t_s - self.last_t < self.min_gap_s:
            return None
        if camera and camera.get("cut"):
            return "new view"
        if new:
            return "new object"
        if moved:
            return "object changed area"
        if t_s - self.last_t >= self.every_s:
            return f"{int(self.every_s)} s since the last look"
        return None

    def track(self, detections: list[dict]) -> None:
        """After a frame is processed: note objects that moved to another area, for the next decision."""
        for d in detections:
            eid = d.get("entity_id")
            if not eid:
                continue
            if eid in self.zone and self.zone[eid] != d.get("zone"):
                self.moved = True
            self.zone[eid] = d.get("zone")

    def report(self) -> dict:
        return {"vision_calls": self.calls, "vision_cached": self.cached, "vision_failed": self.failed,
                "vision_skipped": self.skipped, "vision_cap": self.cap, "vision_reasons": self.reasons,
                "vision_resting": self.resting}


def _vision_cache_dir() -> Path:
    d = Path(env("VISION_CACHE_DIR", "/tmp/vigil-vision-cache"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _look_cached(jpeg: bytes, context: str) -> tuple[dict | None, bool]:
    """The vision model's answer for this image: from the cache, or asked now. (answer, from_cache)."""
    from agent import vision
    key = hashlib.sha1(jpeg + vision.PROMPT.encode()).hexdigest()
    f = _vision_cache_dir() / f"{key}.json"
    if f.exists():
        try:
            return json.loads(f.read_text()), True
        except ValueError:
            pass
    seen = vision.look("data:image/jpeg;base64," + base64.b64encode(jpeg).decode(), context)
    f.write_text(json.dumps(seen))
    return seen, False


def _run_scene(job, conn, media_dir, progress, frames, run_id, start, lock) -> dict:
    """Real footage: the agent builds its own map, areas, logs and alerts from the video (agent/scene.py)."""
    from PIL import Image

    from agent import index, vision
    from agent.scene import SceneSession
    t_begin = time.time()
    try:
        with Image.open(media_dir / frames[0]["file"]) as im:
            w, h = im.size
    except OSError:
        w, h = 640, 360
    import statistics
    gaps = [b["t_s"] - a["t_s"] for a, b in zip(frames, frames[1:]) if b["t_s"] > a["t_s"]]
    interval = max(job.get("interval_s", 1.0), statistics.median(gaps) if gaps else 0)   # trust the frame times
    s = SceneSession(run_id, job["title"], w, h, start, conn=conn, areas=job.get("areas"), interval_s=interval,
                     detector=job.get("detector", "yolo-visdrone"), clock_known=job.get("clock_known", True))
    use_vision = job.get("vision", True) and vision.available()
    plan = VisionPlan(cap=int(job.get("vision_max") or env("VISION_MAX_PER_VIDEO", "40") or 40),
                      every_s=float(env("VISION_EVERY_S", "10") or 10), min_gap_s=float(env("VISION_MIN_GAP_S", "3") or 3))
    detections = 0
    for i, f in enumerate(frames):
        t_s = float(f["t_s"])
        raw = [dict(d) for d in f.get("detections", [])]
        # 1. should the vision model look at this frame? Asked before the frame is processed, so its
        #    answer (no vehicles here, say) already applies to this frame's detections
        why = plan.due(t_s, raw, f.get("camera")) if use_vision else None
        seen = None
        if why:
            progress("vision", plan.calls + plan.cached, plan.cap)
            wait = vision.take_slot()
            if wait and wait <= 15:                       # the shared per-minute cap: wait a little, or skip this one
                time.sleep(wait)
                wait = vision.take_slot()
            if wait:
                plan.skipped += 1
            else:
                try:
                    seen, cached = _look_cached((media_dir / f["file"]).read_bytes(),
                                                f"Frame at {int(t_s // 60)}:{int(t_s % 60):02d} of an uploaded drone video.")
                    plan.cached += cached
                    plan.calls += not cached
                except vision.VisionWait as e:
                    plan.resting = f"{e.why}; no more looks for this video"
                except Exception as e:  # noqa: BLE001 - the video goes on without this look
                    plan.failed += 1
                    plan.calls += 1
                    log.warning("vision look failed at %.1f s: %s", t_s, e)
            if seen:
                plan.last_t = t_s
                plan.reasons[why] = plan.reasons.get(why, 0) + 1
            elif plan.last_t is None:
                plan.last_t = t_s                         # failed first look: still wait the interval before the next
        # 2. the frame itself, then what the vision model saw on it
        with lock:
            if seen:
                s.check_vehicles(t_s, seen)
            out = s.process(i, t_s, raw, f.get("camera"), f"/media/{job['id']}/{f['file']}", quality=f.get("quality"))
            if seen:
                s.look(t_s, seen)
                if seen.get("scene"):                     # the vision model's words enrich the frame's description
                    fr = s.frames_out[i]
                    index.update_frame_text(conn, fr["frame_id"], seen["scene"], seen["scene"])
                    fr["description"] = fr["caption"] = seen["scene"]
            conn.commit()
        detections += len(out["frame"]["detections"])
        plan.track(out["frame"]["detections"])
        job["looks"] = plan.calls + plan.cached
        progress("analysing", i + 1, len(frames))
    with lock:
        bundle = s.finish()
        bundle["scenario"]["blurb"] = job.get("blurb")
        report = {"frames": len(frames), "detections": detections, "objects": len(bundle["entities"]),
                  "vehicles_held": s.vehicles_held,
                  "alerts": len(bundle["alerts"]), "seconds": round(time.time() - t_begin, 1),
                  "sample_fps": round(1 / interval, 2) if interval else None, **plan.report()}
        bundle["stats"].update(report)
        bundle["stats"]["captions"] = plan.calls + plan.cached
        bundle["summaries"] = index.get_summaries(conn, run_id)
        conn.commit()
    (media_dir / "run.json").write_text(json.dumps(bundle, default=str))
    job["report"] = report
    return bundle


def parse_start(hhmm: str | None) -> datetime:
    """Clock time the clip starts at, on today's date in the property's timezone."""
    tz = datetime.fromisoformat("2026-01-01T00:00:00" + load_property().raw.get("timezone", "+00:00")).tzinfo
    now = datetime.now(tz)
    if hhmm:
        h, m = (int(x) for x in hhmm.split(":"))
        return now.replace(hour=h, minute=m, second=0, microsecond=0)
    return now.replace(microsecond=0)
