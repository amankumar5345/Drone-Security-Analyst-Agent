"""VisDrone: real drone footage with real ground truth.

VisDrone-VID layout (https://github.com/VisDrone/VisDrone-Dataset, Task 2):
    <root>/sequences/<seq>/0000001.jpg ...
    <root>/annotations/<seq>.txt   one row per box:
    frame_index,target_id,left,top,width,height,score,category,truncation,occlusion
    categories: 0 ignored region, 1 pedestrian, 2 people, 3 bicycle, 4 car, 5 van, 6 truck,
                7 tricycle, 8 awning-tricycle, 9 bus, 10 motor, 11 others

Three uses, all offline on a laptop (download VisDrone2019-VID-val, 1.49 GB, and unzip):

  1. Memory on real footage: feed ground-truth boxes to Vigil's tracker and measure whether each
     real object keeps one identity (identity switches, purity, coverage), with and without
     position-based tracking.
         python scripts/visdrone.py track-eval --root data/VisDrone2019-VID-val

  2. Detector on real aerial imagery: YOLOv8n vs the ground truth, by object size.
         python scripts/visdrone.py detect-eval --root data/VisDrone2019-VID-val      (needs ultralytics)

  3. Real footage as replayable runs (frames, boxes, colours, an index you can query):
         python scripts/visdrone.py convert --root data/VisDrone2019-VID-val --seq uav0000086_00000_v \\
             --zone parking --start 23:40 [--detector yolo]
     then: python scripts/build.py

Results go to web/public/data/visdrone_eval.json and appear on the Evaluation page.
VisDrone states no licence on its page; frames are research data. Thumbnails are only written by
`convert`, downscaled, and credited; check the dataset's terms before publishing them.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from agent.config import load_property  # noqa: E402
from agent.schemas import Detection  # noqa: E402
from agent.tracker import Tracker  # noqa: E402

CATS = {1: ("person", None), 2: ("person", None), 3: ("vehicle", "bicycle"), 4: ("vehicle", "car"), 5: ("vehicle", "van"),
        6: ("vehicle", "truck"), 7: ("vehicle", "tricycle"), 8: ("vehicle", "tricycle"), 9: ("vehicle", "bus"),
        10: ("vehicle", "motorbike")}
CAT_NAMES = {1: "pedestrian", 2: "people", 3: "bicycle", 4: "car", 5: "van", 6: "truck", 7: "tricycle",
             8: "awning-tricycle", 9: "bus", 10: "motor"}
OUT = ROOT / "web" / "public" / "data" / "visdrone_eval.json"
CREDIT = "VisDrone (Zhu et al., AISKYEYE, Tianjin University)"


# ---------------------------------------------------------------- reading
def read_annotations(path: Path) -> dict[int, list[dict]]:
    """frame_index -> boxes. Ignored regions (0) are kept separately under key -1; 'others' (11) dropped."""
    frames: dict[int, list[dict]] = defaultdict(list)
    for line in path.read_text().splitlines():
        p = [x for x in line.strip().split(",") if x != ""]
        if len(p) < 8:
            continue
        fi, tid, x, y, w, h, score, cat = (int(float(v)) for v in p[:8])
        occ = int(float(p[9])) if len(p) > 9 else 0
        box = {"frame": fi, "id": tid, "bbox": [x, y, w, h], "cat": cat, "score": score, "occlusion": occ}
        if cat == 0:
            frames[-1].append(box)
        elif cat in CATS and score != 0:
            frames[fi].append(box)
    return frames


def sequences(root: Path) -> list[str]:
    return sorted(p.stem for p in (root / "annotations").glob("*.txt"))


def in_ignored(b: list, ignored: list[dict]) -> bool:
    cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
    return any(r["bbox"][0] <= cx <= r["bbox"][0] + r["bbox"][2] and r["bbox"][1] <= cy <= r["bbox"][1] + r["bbox"][3] for r in ignored)


def to_detection(b: dict, zone: str, scale: float = 1.0, source: str = "visdrone-gt") -> Detection:
    cls, sub = CATS[b["cat"]]
    return Detection(obj_class=cls, subtype=sub, zone=zone, confidence=1.0, source=source,
                     bbox=[round(v * scale) for v in b["bbox"]])


# ---------------------------------------------------------------- 1. memory on real footage
def identity_metrics(pairs: list[tuple[int, str]], seq_order: list[tuple[int, int, str]]) -> dict:
    """pairs: (gt_id, entity_id) per box. seq_order: (gt_id, frame, entity_id) in time order."""
    by_gt: dict[int, Counter] = defaultdict(Counter)
    by_pred: dict[str, Counter] = defaultdict(Counter)
    for g, e in pairs:
        by_gt[g][e] += 1
        by_pred[e][g] += 1
    n = len(pairs)
    coverage = sum(c.most_common(1)[0][1] for c in by_gt.values()) / n if n else 0     # boxes keeping their track's main identity
    purity = sum(c.most_common(1)[0][1] for c in by_pred.values()) / n if n else 0    # boxes of an identity that are one real object
    switches = 0
    last: dict[int, str] = {}
    for g, _, e in seq_order:
        if g in last and last[g] != e:
            switches += 1
        last[g] = e
    f1 = 2 * coverage * purity / (coverage + purity) if coverage + purity else 0
    return {"boxes": n, "real_objects": len(by_gt), "identities": len(by_pred), "id_switches": switches,
            "coverage": round(coverage, 3), "purity": round(purity, 3), "identity_f1": round(f1, 3)}


def _gray(path: Path):
    import numpy as np
    from PIL import Image
    return np.asarray(Image.open(path).convert("L"))


def _match_ids(preds: list, gts: list[dict]) -> list:
    """Give each predicted box the ground-truth track id it covers (IoU >= 0.5, same coarse class), else None."""
    used, out = set(), []
    for sc, cls, pb in sorted(preds, key=lambda p: -p[0]):
        best, bi = 0.0, None
        for gi, g in enumerate(gts):
            if gi in used or CATS[g["cat"]][0] != cls:
                continue
            v = iou(pb, g["bbox"])
            if v > best:
                best, bi = v, gi
        if bi is not None and best >= 0.5:
            used.add(bi)
            out.append((sc, cls, pb, gts[bi]["id"]))
        else:
            out.append((sc, cls, pb, None))
    return out


def track_sequence(root: Path, seq: str, sample_fps: float, source_fps: float, spatial: bool, max_frames: int,
                   detector=None, motion: bool = False) -> dict:
    """Identity metrics for one sequence.

    detector=None feeds the ground-truth boxes (memory alone). A detector callable (image path ->
    [(score, class, bbox)]) measures the whole chain the app runs: detector, then tracker. motion=True
    estimates the drone's own movement between sampled frames and passes it to the tracker.
    """
    ann = read_annotations(root / "annotations" / f"{seq}.txt")
    ignored = ann.get(-1, [])
    stride = max(1, round(source_fps / sample_fps))
    frame_ids = sorted(k for k in ann if k > 0)[::stride][:max_frames]
    tr = Tracker(load_property(), f"vd-{seq}", spatial=spatial)
    t0 = datetime.fromisoformat("2026-12-10T12:00:00+05:30")
    pairs, order = [], []
    found = total_gt = 0
    prev = None
    for fi in frame_ids:
        img = root / "sequences" / seq / f"{fi:07d}.jpg"
        camera = None
        if motion:
            from train_visdrone import camera_motion
            cur = _gray(img)
            camera = camera_motion(prev, cur) if prev is not None else None
            prev = cur
        gts = [b for b in ann[fi] if not in_ignored(b["bbox"], ignored)]
        ts = t0 + timedelta(seconds=(fi - 1) / source_fps)
        tr.sweep(ts)
        if detector is None:
            items = [(b, b["id"]) for b in gts]
            dets = [to_detection(b, "parking") for b in gts]
        else:
            preds = [p for p in detector(img) if not in_ignored(p[2], ignored)]
            matched = _match_ids(preds, gts)
            items = [(None, gid) for *_, gid in matched]
            dets = [Detection(obj_class=cls, zone="parking", confidence=sc, source="detector", bbox=[round(v) for v in pb])
                    for sc, cls, pb, _ in matched]
            found += sum(1 for *_, gid in matched if gid is not None)
        total_gt += len(gts)
        obs, _ = tr.observe(f"{seq}/{fi}", ts, dets, camera=camera)
        for (_, gid), o in zip(items, obs):
            if gid is None:
                continue                      # a false detection has no real object to keep
            pairs.append((gid, o.entity.entity_id))
            order.append((gid, fi, o.entity.entity_id))
    m = identity_metrics(pairs, order)
    m.update(seq=seq, frames=len(frame_ids), detection_recall=round(found / total_gt, 3) if detector and total_gt else None)
    return m


def make_detector(model_path: str, imgsz: int, tiles: str | None, conf: float):
    """Image path -> [(score, coarse class, bbox)] with the same tiling the browser uses."""
    from PIL import Image
    from train_visdrone import predict
    from ultralytics import YOLO
    model = YOLO(model_path)
    grid = tuple(int(v) for v in tiles.split("x")) if tiles else None
    return lambda path: [p for p in predict(model, Image.open(path).convert("RGB"), imgsz, grid) if p[0] >= conf]


def cmd_track_eval(a) -> None:
    root = Path(a.root)
    seqs = a.seq or sequences(root)
    detector = make_detector(a.model, a.imgsz, a.tiles, a.conf) if a.detector == "yolo" else None
    rows = []
    for spatial in (True, False):
        for fps in a.sample_fps:
            per = [track_sequence(root, s, fps, a.source_fps, spatial, a.max_frames, detector, a.motion) for s in seqs]
            tot = {k: sum(p[k] for p in per) for k in ("boxes", "real_objects", "identities", "id_switches")}
            w = lambda k: round(sum(p[k] * p["boxes"] for p in per) / max(tot["boxes"], 1), 3)  # noqa: E731
            dr = [p["detection_recall"] for p in per if p["detection_recall"] is not None]
            rows.append({"tracker": "position + attributes" if spatial else "attributes only", "sample_fps": fps,
                         **tot, "coverage": w("coverage"), "purity": w("purity"), "identity_f1": w("identity_f1"),
                         "detection_recall": round(sum(dr) / len(dr), 3) if dr else None,
                         "sequences": len(per), "per_sequence": per})
            print(f"{rows[-1]['tracker']:>22} @ {fps} fps: identity F1 {rows[-1]['identity_f1']:.3f}  "
                  f"switches {tot['id_switches']}  identities {tot['identities']} for {tot['real_objects']} real objects")
    key = "tracking" if detector is None else "tracking_detector"
    perception = ("VisDrone ground-truth boxes (isolates the memory from the detector)" if detector is None else
                  f"{Path(a.model).name} at {a.imgsz} px{' with ' + a.tiles + ' tiles' if a.tiles else ''}, conf {a.conf}")
    _merge({key: {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "dataset": root.name, "source_fps": a.source_fps,
                  "perception": perception, "camera_motion": a.motion, "rows": rows}})


# ---------------------------------------------------------------- 2. detector on real imagery
COCO_TO = {"person": "person", "car": "vehicle", "truck": "vehicle", "bus": "vehicle", "motorcycle": "vehicle", "bicycle": "vehicle"}


def iou(a, b) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0, min(ax2, bx2) - max(a[0], b[0])), max(0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter) if inter else 0.0


def size_bucket(b) -> str:
    area = b[2] * b[3]
    return "small" if area < 32 ** 2 else "medium" if area < 96 ** 2 else "large"


def cmd_detect_eval(a) -> None:
    from ultralytics import YOLO
    model = YOLO(a.model)
    root = Path(a.root)
    stats = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for seq in (a.seq or sequences(root)):
        ann = read_annotations(root / "annotations" / f"{seq}.txt")
        ignored = ann.get(-1, [])
        frame_ids = sorted(k for k in ann if k > 0)[::max(1, round(a.source_fps / a.sample_fps))][:a.max_frames]
        for fi in frame_ids:
            img = root / "sequences" / seq / f"{fi:07d}.jpg"
            r = model(str(img), verbose=False, conf=a.conf, imgsz=a.imgsz)[0]
            preds = []
            for bx in r.boxes:
                name = r.names[int(bx.cls)]
                if name not in COCO_TO:
                    continue
                x1, y1, x2, y2 = (float(v) for v in bx.xyxy[0])
                b = [x1, y1, x2 - x1, y2 - y1]
                if not in_ignored(b, ignored):
                    preds.append((COCO_TO[name], b))
            gts = [(CATS[g["cat"]][0], g["bbox"]) for g in ann[fi] if not in_ignored(g["bbox"], ignored)]
            matched = set()
            for cls, pb in preds:
                best, bi = 0.0, None
                for gi, (gc, gb) in enumerate(gts):
                    if gi in matched or gc != cls:
                        continue
                    v = iou(pb, gb)
                    if v > best:
                        best, bi = v, gi
                if bi is not None and best >= 0.5:
                    matched.add(bi)
                    for k in (cls, f"{cls}/{size_bucket(gts[bi][1])}", "all"):
                        stats[k]["tp"] += 1
                else:
                    for k in (cls, "all"):
                        stats[k]["fp"] += 1
            for gi, (gc, gb) in enumerate(gts):
                if gi not in matched:
                    for k in (gc, f"{gc}/{size_bucket(gb)}", "all"):
                        stats[k]["fn"] += 1
        print("done", seq)
    rows = {}
    for k, s in sorted(stats.items()):
        p = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else None
        r = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else None
        rows[k] = {**s, "precision": round(p, 3) if p is not None else None, "recall": round(r, 3) if r is not None else None}
        print(f"{k:>18}  P={rows[k]['precision']}  R={rows[k]['recall']}  ({s})")
    _merge({"detection": {"generated_at": time.strftime("%Y-%m-%d %H:%M"), "model": a.model, "imgsz": a.imgsz,
                          "conf": a.conf, "iou": 0.5, "sample_fps": a.sample_fps, "rows": rows}})


# ---------------------------------------------------------------- 3. real footage as runs
def frame_gains(img) -> tuple[float, float, float]:
    """Grey-world white balance gains, same as the browser (removes dusk/haze tint)."""
    from PIL import ImageStat
    r, g, b = ImageStat.Stat(img.convert("RGB").resize((160, 90))).mean
    grey = (r + g + b) / 3
    return tuple(min(1.6, max(0.6, grey / max(c, 1))) for c in (r, g, b))


def colour_of(img, box, gains=None) -> str | None:
    """Same majority-vote colour estimate as the browser uses, on the box centre."""
    import colorsys
    gr, gg, gb = gains or (1.0, 1.0, 1.0)
    x, y, w, h = box
    crop = img.crop((int(x + w * 0.2), int(y + h * 0.25), int(x + w * 0.8), int(y + h * 0.75))).convert("RGB")
    votes = Counter()
    raw = crop.tobytes()
    for i in range(0, len(raw) - 2, 9):
        r, g, b = min(255, raw[i] * gr), min(255, raw[i + 1] * gg), min(255, raw[i + 2] * gb)
        hh, ll, ss = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
        hue = hh * 360
        chroma = (max(r, g, b) - min(r, g, b)) / 255
        if chroma < 0.16 or ll < 0.12 or ll > 0.9:
            name = "white" if ll > 0.75 else "silver" if ll > 0.5 else "grey" if ll > 0.22 else "black"
        elif ll < 0.3 and 15 < hue < 50:
            name = "brown"
        else:
            name = min([("red", 0), ("orange", 28), ("yellow", 55), ("green", 120), ("blue", 215), ("purple", 280), ("red", 345)],
                       key=lambda c: abs(c[1] - hue))[0]
        votes[name] += 1
    if not votes:
        return None
    total = sum(votes.values())
    coloured = next(((n, v) for n, v in votes.most_common() if n not in ("white", "silver", "grey", "black")), None)
    return coloured[0] if coloured and coloured[1] / total > 0.4 else max(
        ((n, v) for n, v in votes.items() if n in ("white", "silver", "grey", "black")), key=lambda t: t[1], default=votes.most_common(1)[0])[0]


def cmd_convert(a) -> None:
    import yaml
    from PIL import Image

    from agent.video import describe
    root = Path(a.root)
    seq = a.seq[0]
    ann = read_annotations(root / "annotations" / f"{seq}.txt")
    ignored = ann.get(-1, [])
    frame_ids = sorted(k for k in ann if k > 0)[::max(1, round(a.source_fps / a.sample_fps))][:a.max_frames]
    sid = a.id or f"{a.index:02d}_visdrone_{seq.split('_')[0]}"
    img_dir = ROOT / "web" / "public" / "data" / "visdrone" / sid
    img_dir.mkdir(parents=True, exist_ok=True)
    yolo = None
    if a.detector == "yolo":
        from ultralytics import YOLO
        yolo = YOLO(a.model)
    prop = load_property()
    start = datetime.fromisoformat(f"2026-12-10T{a.start}:00{prop.raw.get('timezone', '+05:30')}")
    frames = []
    for n, fi in enumerate(frame_ids):
        src = root / "sequences" / seq / f"{fi:07d}.jpg"
        img = Image.open(src)
        scale = 640 / img.width
        thumb = img.convert("RGB").resize((640, round(img.height * scale)))
        name = f"frame_{n + 1:04d}.jpg"
        thumb.save(img_dir / name, quality=74)
        if yolo is None:
            boxes = [b for b in ann[fi] if not in_ignored(b["bbox"], ignored) and b["bbox"][2] * b["bbox"][3] >= a.min_area]
            dets = []
            for b in boxes:
                d = to_detection(b, a.zone, scale)
                if d.obj_class == "vehicle" and d.subtype in ("car", "van", "truck", "bus"):
                    d.color = colour_of(img, b["bbox"], frame_gains(img))
                dets.append(d)
        else:
            from agent.video import map_coco
            r = yolo(str(src), verbose=False, conf=0.3)[0]
            raw = [{"class": r.names[int(bx.cls)], "score": float(bx.conf),
                    "bbox": [float(bx.xyxy[0][0]), float(bx.xyxy[0][1]), float(bx.xyxy[0][2] - bx.xyxy[0][0]), float(bx.xyxy[0][3] - bx.xyxy[0][1])]}
                   for bx in r.boxes]
            dets = map_coco(raw, a.zone, min_score=0.3)
            for d in dets:
                d.source = "yolov8n"
                if d.obj_class == "vehicle":
                    d.color = colour_of(img, d.bbox, frame_gains(img))
                d.bbox = [round(v * scale) for v in d.bbox]
        ts = start + timedelta(seconds=(fi - frame_ids[0]) / a.source_fps)
        fr = {"t": ts.strftime("%H:%M:%S"), "description": describe(dets), "image": f"/data/visdrone/{sid}/{name}",
              "source": "video", "detections": [d.model_dump(exclude={"entity_id"}, exclude_none=True) for d in dets]}
        if n == 0:
            fr["telemetry"] = {"zone": a.zone, "alt_m": 60, "battery_pct": 88, "drone_state": "HOVER"}
        frames.append(fr)
    sc = {"id": sid, "split": "video", "title": a.title or f"VisDrone {seq}",
          "blurb": f"Real drone footage from {CREDIT}, sequence {seq}. Perception: "
                   + ("YOLOv8n detections." if yolo else "VisDrone ground-truth boxes, colours estimated from pixels."),
          "start": start.isoformat(), "frames": frames, "ground_truth": {"alerts": [], "entities": []}}
    out = ROOT / "scenarios" / f"{sid}.yaml"
    out.write_text(yaml.safe_dump(sc, sort_keys=False, allow_unicode=True))
    print(f"wrote {out.relative_to(ROOT)} with {len(frames)} frames; now run: python scripts/build.py")


def _merge(part: dict) -> None:
    data = json.loads(OUT.read_text()) if OUT.exists() else {"dataset": "VisDrone2019-VID", "credit": CREDIT}
    data.update(part)
    OUT.write_text(json.dumps(data, indent=1))
    print("updated", OUT.relative_to(ROOT))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("track-eval", "detect-eval", "convert"):
        p = sub.add_parser(name)
        p.add_argument("--root", required=True, help="folder with sequences/ and annotations/")
        p.add_argument("--seq", nargs="*", help="sequence names (default: all)")
        p.add_argument("--source-fps", type=float, default=25.0, help="frame rate of the VisDrone videos")
        p.add_argument("--max-frames", type=int, default=150)
    t = sub.choices["track-eval"]
    t.add_argument("--sample-fps", type=float, nargs="*", default=[1.0, 5.0])
    t.add_argument("--detector", choices=["gt", "yolo"], default="gt", help="gt = memory alone; yolo = detector + memory")
    t.add_argument("--model", default="runs/vigil-visdrone/weights/best.pt")
    t.add_argument("--imgsz", type=int, default=640)
    t.add_argument("--tiles", default=None, help="e.g. 2x2, as in the browser")
    t.add_argument("--conf", type=float, default=0.25)
    t.add_argument("--motion", action="store_true", help="compensate the drone's own movement between frames")
    d = sub.choices["detect-eval"]
    d.add_argument("--sample-fps", type=float, default=1.0)
    d.add_argument("--model", default="yolov8n.pt")
    d.add_argument("--imgsz", type=int, default=960)
    d.add_argument("--conf", type=float, default=0.25)
    c = sub.choices["convert"]
    c.add_argument("--sample-fps", type=float, default=1.0)
    c.add_argument("--zone", default="parking")
    c.add_argument("--start", default="14:00", help="clock time the footage starts at (HH:MM); night times turn on after-hours rules")
    c.add_argument("--detector", choices=["gt", "yolo"], default="gt")
    c.add_argument("--model", default="yolov8n.pt")
    c.add_argument("--min-area", type=int, default=60, help="skip boxes smaller than this many pixels")
    c.add_argument("--index", type=int, default=30)
    c.add_argument("--id")
    c.add_argument("--title")
    a = ap.parse_args(argv)
    if a.cmd == "convert" and (not a.seq or len(a.seq) != 1):
        ap.error("convert needs exactly one --seq")
    {"track-eval": cmd_track_eval, "detect-eval": cmd_detect_eval, "convert": cmd_convert}[a.cmd](a)


if __name__ == "__main__":
    main()
