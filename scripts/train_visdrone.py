"""Fine-tune YOLOv8n on VisDrone-DET so the detector sees like a drone.

Works on a laptop CPU (short fine-tune) or a free Kaggle/Colab GPU (full training):

    python scripts/train_visdrone.py prepare --zips data/zips --out data/VisDrone-yolo [--train-limit 1500]
    python scripts/train_visdrone.py eval    --model yolov8n.pt --classes coco      --data data/VisDrone-yolo
    python scripts/train_visdrone.py train   --data data/VisDrone-yolo --epochs 50 --imgsz 640 --device 0
    python scripts/train_visdrone.py eval    --model runs/detect/vigil-visdrone/weights/best.pt --classes visdrone --data data/VisDrone-yolo
    python scripts/train_visdrone.py export  --model runs/detect/vigil-visdrone/weights/best.pt

Data: VisDrone2019-DET train/val, mirrored by Ultralytics at
https://github.com/ultralytics/assets/releases/download/v0.0.0/VisDrone2019-DET-{train,val}.zip
Annotation row: left,top,width,height,score,category,truncation,occlusion
(category 0 = ignored region, 1..10 = pedestrian, people, bicycle, car, van, truck, tricycle,
awning-tricycle, bus, motor, 11 = others). Results are written to web/public/data/detector.json.
"""
from __future__ import annotations

import argparse
import json
import random
import shutil
import time
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_JSON = ROOT / "web" / "public" / "data" / "detector.json"
NAMES = ["pedestrian", "people", "bicycle", "car", "van", "truck", "tricycle", "awning-tricycle", "bus", "motor"]
# coarse classes used to compare models trained on different label sets
COARSE_VISDRONE = {0: "person", 1: "person", 2: "vehicle", 3: "vehicle", 4: "vehicle", 5: "vehicle", 6: "vehicle",
                   7: "vehicle", 8: "vehicle", 9: "vehicle"}
COARSE_COCO = {"person": "person", "bicycle": "vehicle", "car": "vehicle", "motorcycle": "vehicle", "bus": "vehicle", "truck": "vehicle"}


# ------------------------------------------------------------------ prepare
def convert_split(src: Path, dst: Path, limit: int | None, seed: int = 0) -> int:
    from PIL import Image
    imgs = sorted((src / "images").glob("*.jpg"))
    if limit and limit < len(imgs):
        imgs = sorted(random.Random(seed).sample(imgs, limit))
    (dst / "images").mkdir(parents=True, exist_ok=True)
    (dst / "labels").mkdir(parents=True, exist_ok=True)
    (dst / "ignored").mkdir(parents=True, exist_ok=True)
    for img in imgs:
        w, h = Image.open(img).size
        rows, ignored = [], []
        ann = src / "annotations" / f"{img.stem}.txt"
        for line in (ann.read_text().splitlines() if ann.exists() else []):
            p = [x for x in line.strip().split(",") if x != ""]
            if len(p) < 6:
                continue
            x, y, bw, bh, score, cat = (int(float(v)) for v in p[:6])
            if cat == 0 or score == 0:
                ignored.append([x, y, bw, bh])
                continue
            if not 1 <= cat <= 10 or bw <= 0 or bh <= 0:
                continue
            rows.append(f"{cat - 1} {(x + bw / 2) / w:.6f} {(y + bh / 2) / h:.6f} {bw / w:.6f} {bh / h:.6f}")
        shutil.copyfile(img, dst / "images" / img.name)
        (dst / "labels" / f"{img.stem}.txt").write_text("\n".join(rows))
        (dst / "ignored" / f"{img.stem}.json").write_text(json.dumps(ignored))
    return len(imgs)


def cmd_prepare(a) -> None:
    zips, out = Path(a.zips), Path(a.out)
    raw = out / "_raw"
    for split in ("train", "val"):
        z = zips / f"VisDrone2019-DET-{split}.zip"
        if not (raw / f"VisDrone2019-DET-{split}").exists():
            print("extracting", z.name)
            zipfile.ZipFile(z).extractall(raw)
    n_train = convert_split(raw / "VisDrone2019-DET-train", out / "train", a.train_limit)
    n_val = convert_split(raw / "VisDrone2019-DET-val", out / "val", a.val_limit)
    (out / "data.yaml").write_text(f"path: {out.resolve()}\ntrain: train/images\nval: val/images\nnames:\n"
                                   + "".join(f"  {i}: {n}\n" for i, n in enumerate(NAMES)))
    shutil.rmtree(raw, ignore_errors=True)
    print(f"prepared {n_train} train and {n_val} val images in {out}")


# ------------------------------------------------------------------ eval
def _iou(a, b) -> float:
    ax2, ay2, bx2, by2 = a[0] + a[2], a[1] + a[3], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax2, bx2) - max(a[0], b[0])), max(0.0, min(ay2, by2) - max(a[1], b[1]))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter) if inter else 0.0


def _in_any(b, regions) -> bool:
    cx, cy = b[0] + b[2] / 2, b[1] + b[3] / 2
    return any(r[0] <= cx <= r[0] + r[2] and r[1] <= cy <= r[1] + r[3] for r in regions)


def _bucket(b) -> str:
    a = b[2] * b[3]
    return "small" if a < 32 ** 2 else "medium" if a < 96 ** 2 else "large"


def evaluate(model_path: str, classes: str, data: Path, imgsz: int, conf: float, limit: int | None) -> dict:
    """Precision and recall at IoU 0.5 on coarse classes (person, vehicle), by object size."""
    from PIL import Image
    from ultralytics import YOLO
    model = YOLO(model_path)
    imgs = sorted((data / "val" / "images").glob("*.jpg"))[:limit]
    st = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    t0 = time.time()
    for img in imgs:
        w, h = Image.open(img).size
        gts = []
        for line in (data / "val" / "labels" / f"{img.stem}.txt").read_text().splitlines():
            c, xc, yc, bw, bh = line.split()
            bw, bh = float(bw) * w, float(bh) * h
            gts.append((COARSE_VISDRONE[int(c)], [float(xc) * w - bw / 2, float(yc) * h - bh / 2, bw, bh]))
        ignored = json.loads((data / "val" / "ignored" / f"{img.stem}.json").read_text())
        r = model(str(img), imgsz=imgsz, conf=conf, verbose=False, max_det=500)[0]
        preds = []
        for bx in r.boxes:
            k = int(bx.cls)
            cls = COARSE_VISDRONE.get(k) if classes == "visdrone" else COARSE_COCO.get(r.names[k])
            if cls is None:
                continue
            x1, y1, x2, y2 = (float(v) for v in bx.xyxy[0])
            b = [x1, y1, x2 - x1, y2 - y1]
            if not _in_any(b, ignored):
                preds.append((float(bx.conf), cls, b))
        preds.sort(key=lambda p: -p[0])
        used = set()
        for _, cls, pb in preds:
            best, bi = 0.0, None
            for gi, (gc, gb) in enumerate(gts):
                if gi in used or gc != cls:
                    continue
                v = _iou(pb, gb)
                if v > best:
                    best, bi = v, gi
            if bi is not None and best >= 0.5:
                used.add(bi)
                for k in ("all", cls, f"{cls}/{_bucket(gts[bi][1])}", f"all/{_bucket(gts[bi][1])}"):
                    st[k]["tp"] += 1
            else:
                for k in ("all", cls):
                    st[k]["fp"] += 1
        for gi, (gc, gb) in enumerate(gts):
            if gi not in used:
                for k in ("all", gc, f"{gc}/{_bucket(gb)}", f"all/{_bucket(gb)}"):
                    st[k]["fn"] += 1
    rows = {}
    for k, s in sorted(st.items()):
        p = s["tp"] / (s["tp"] + s["fp"]) if s["tp"] + s["fp"] else None
        rc = s["tp"] / (s["tp"] + s["fn"]) if s["tp"] + s["fn"] else None
        f1 = 2 * p * rc / (p + rc) if p and rc else None
        rows[k] = {**s, "precision": round(p, 3) if p is not None else None, "recall": round(rc, 3) if rc is not None else None,
                   "f1": round(f1, 3) if f1 is not None else None}
    return {"model": Path(model_path).name, "classes": classes, "images": len(imgs), "imgsz": imgsz, "conf": conf,
            "seconds": round(time.time() - t0, 1), "rows": rows}


# ------------------------------------------------------------------ sweep: resolution, tiling, threshold
def tiles_for(w: int, h: int, grid: tuple[int, int], overlap: float = 0.2) -> list[tuple[int, int, int, int]]:
    """Overlapping tiles (x, y, w, h) covering the image, as SAHI does for small objects."""
    cols, rows = grid
    tw, th = int(w / (cols - (cols - 1) * overlap)), int(h / (rows - (rows - 1) * overlap))
    xs = [round(i * (w - tw) / max(cols - 1, 1)) for i in range(cols)]
    ys = [round(j * (h - th) / max(rows - 1, 1)) for j in range(rows)]
    return [(x, y, tw, th) for y in ys for x in xs]


def nms(boxes: list, iou: float = 0.5) -> list:
    """Class-aware greedy NMS over (score, cls, [x, y, w, h]); keeps the higher score."""
    out = []
    for b in sorted(boxes, key=lambda t: -t[0]):
        if all(o[1] != b[1] or _iou(o[2], b[2]) < iou for o in out):
            out.append(b)
    return out


def predict(model, img, imgsz: int, tiles: tuple[int, int] | None, conf: float = 0.05) -> list:
    """All boxes as (score, coarse class, [x, y, w, h]) in full-image pixels."""
    import numpy as np
    arr = np.asarray(img)[:, :, ::-1]     # RGB -> BGR for ultralytics
    h, w = arr.shape[:2]
    views = [(0, 0, w, h)] + (tiles_for(w, h, tiles) if tiles else [])
    boxes = []
    for x0, y0, tw, th in views:
        r = model(arr[y0:y0 + th, x0:x0 + tw], imgsz=imgsz, conf=conf, verbose=False, max_det=500)[0]
        for bx in r.boxes:
            cls = COARSE_VISDRONE.get(int(bx.cls))
            if cls is None:
                continue
            x1, y1, x2, y2 = (float(v) for v in bx.xyxy[0])
            boxes.append((float(bx.conf), cls, [x1 + x0, y1 + y0, x2 - x1, y2 - y1]))
    return nms(boxes) if tiles else boxes


def score(preds_by_img: dict, gts_by_img: dict, ign_by_img: dict, conf: float) -> dict:
    st = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    for k, preds in preds_by_img.items():
        gts = gts_by_img[k]
        used = set()
        for sc, cls, pb in sorted(preds, key=lambda p: -p[0]):
            if sc < conf or _in_any(pb, ign_by_img[k]):
                continue
            best, bi = 0.0, None
            for gi, (gc, gb) in enumerate(gts):
                if gi not in used and gc == cls:
                    v = _iou(pb, gb)
                    if v > best:
                        best, bi = v, gi
            if bi is not None and best >= 0.5:
                used.add(bi)
                for kk in ("all", cls, f"all/{_bucket(gts[bi][1])}"):
                    st[kk]["tp"] += 1
            else:
                for kk in ("all", cls):
                    st[kk]["fp"] += 1
        for gi, (gc, gb) in enumerate(gts):
            if gi not in used:
                for kk in ("all", gc, f"all/{_bucket(gb)}"):
                    st[kk]["fn"] += 1
    rows = {}
    for kk, x in st.items():
        p = x["tp"] / (x["tp"] + x["fp"]) if x["tp"] + x["fp"] else 0
        r = x["tp"] / (x["tp"] + x["fn"]) if x["tp"] + x["fn"] else 0
        rows[kk] = {**x, "precision": round(p, 3), "recall": round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p + r else 0}
    return rows


def _empty_patches(img, gts, ign, per_image: int = 2) -> list:
    """Windows (40% of the image) that touch no labelled object and no ignored region."""
    W, H = img.size
    cw, ch = int(W * 0.4), int(H * 0.4)
    def touches(win, b):
        return min(win[0] + win[2], b[0] + b[2]) > max(win[0], b[0]) and min(win[1] + win[3], b[1] + b[3]) > max(win[1], b[1])
    out = []
    for y in range(0, H - ch + 1, int(H * 0.15)):
        for x in range(0, W - cw + 1, int(W * 0.15)):
            win = [x - 8, y - 8, cw + 16, ch + 16]
            if not any(touches(win, b) for _, b in gts) and not any(touches(win, b) for b in ign):
                out.append((x, y, cw, ch))
                if len(out) >= per_image:
                    return out
    return out


def cmd_fpbench(a) -> None:
    """How many people and vehicles a setting invents where there are none: VisDrone validation patches that
    touch no labelled object, against recall and precision on the full images. This is what showed that
    2x2 tiles make the drone model invent vehicles (1.6 per empty patch at conf 0.25, 0.2 without tiles)."""
    from PIL import Image
    from ultralytics import YOLO
    model = YOLO(a.model, task="detect")
    data = Path(a.data)
    imgs = sorted((data / "val" / "images").glob("*.jpg"))[::a.every][: a.limit]
    configs = [c.strip() for c in a.configs.split(",")]
    neg = {c: [] for c in configs}
    pos = {c: {} for c in configs}
    gts, ign = {}, {}
    for k, p in enumerate(imgs):
        img = Image.open(p).convert("RGB")
        W, H = img.size
        g = []
        for ln in (data / "val" / "labels" / f"{p.stem}.txt").read_text().splitlines():
            c, x, y, w, h = map(float, ln.split())
            g.append((COARSE_VISDRONE[int(c)], [(x - w / 2) * W, (y - h / 2) * H, w * W, h * H]))
        igf = data / "val" / "ignored" / f"{p.stem}.json"
        gts[k], ign[k] = g, (json.loads(igf.read_text()) if igf.exists() else [])
        patches = _empty_patches(img, g, ign[k])
        for c in configs:
            size, _, grid = c.partition("+")
            tiles = tuple(int(v) for v in grid.split("x")) if grid else None
            pos[c][k] = predict(model, img, int(size), tiles)
            for x, y, cw, ch in patches:
                neg[c].append(predict(model, img.crop((x, y, x + cw, y + ch)), int(size), tiles))
        print(f"{k + 1}/{len(imgs)}", flush=True)
    print(f"\n{len(neg[configs[0]])} empty patches, {len(imgs)} images")
    print(f"{'setting':14s} {'class':8s} {'conf':>5s} {'invented per empty patch':>25s} {'recall':>7s} {'precision':>10s}")
    for c in configs:
        for cls in ("vehicle", "person"):
            g = {k: [x for x in v if x[0] == cls] for k, v in gts.items()}
            for t in (0.2, 0.25, 0.3, 0.35, 0.4, 0.5):
                fp = sum(1 for n in neg[c] for s_, k_, _ in n if k_ == cls and s_ >= t) / max(1, len(neg[c]))
                r = score({k: [q for q in v if q[1] == cls] for k, v in pos[c].items()}, g, ign, t)[cls]
                print(f"{c:14s} {cls:8s} {t:5.2f} {fp:25.2f} {r['recall']:7.3f} {r['precision']:10.3f}")


def cmd_sweep(a) -> None:
    """Compare input sizes and tiling on the validation images, at every threshold, and save the table."""
    from PIL import Image
    from ultralytics import YOLO
    model = YOLO(a.model)
    data = Path(a.data)
    imgs = sorted((data / "val" / "images").glob("*.jpg"))[:a.limit]
    gts, ign, images = {}, {}, {}
    for img in imgs:
        im = Image.open(img).convert("RGB")
        w, h = im.size
        g = []
        for line in (data / "val" / "labels" / f"{img.stem}.txt").read_text().splitlines():
            c, xc, yc, bw, bh = line.split()
            bw, bh = float(bw) * w, float(bh) * h
            g.append((COARSE_VISDRONE[int(c)], [float(xc) * w - bw / 2, float(yc) * h - bh / 2, bw, bh]))
        gts[img.stem], ign[img.stem], images[img.stem] = g, json.loads((data / "val" / "ignored" / f"{img.stem}.json").read_text()), im
    results = []
    for cfg in a.configs.split(","):
        size, _, grid = cfg.partition("+")
        tiles = tuple(int(v) for v in grid.split("x")) if grid else None
        t0 = time.time()
        preds = {k: predict(model, im, int(size), tiles) for k, im in images.items()}
        sec = (time.time() - t0) / len(images)
        sweep = {c: score(preds, gts, ign, c) for c in (0.15, 0.2, 0.25, 0.3, 0.35, 0.4, 0.5)}
        best_c = max(sweep, key=lambda c: sweep[c]["all"]["f1"])
        row = {"config": cfg, "imgsz": int(size), "tiles": list(tiles) if tiles else None, "ms_per_image": round(sec * 1000),
               "best_conf": best_c, "rows": sweep[best_c], "at_conf_0_3": sweep[0.3]["all"]}
        results.append(row)
        x = row["rows"]
        print(f"{cfg:>12}  {row['ms_per_image']:>5} ms  conf {best_c}  P={x['all']['precision']} R={x['all']['recall']} "
              f"F1={x['all']['f1']}  small R={x.get('all/small', {}).get('recall')}  people R={x.get('person', {}).get('recall')}", flush=True)
    _save(a.label, {"model": Path(a.model).name, "images": len(images), "results": results})


def _save(key: str, value) -> None:
    data = json.loads(OUT_JSON.read_text()) if OUT_JSON.exists() else {}
    data[key] = value
    OUT_JSON.write_text(json.dumps(data, indent=1))


def cmd_eval(a) -> None:
    r = evaluate(a.model, a.classes, Path(a.data), a.imgsz, a.conf, a.limit)
    for k in ("all", "person", "vehicle", "all/small", "all/medium", "all/large"):
        if k in r["rows"]:
            x = r["rows"][k]
            print(f"{k:>12}: P={x['precision']} R={x['recall']} F1={x['f1']}  {x['tp']}/{x['fn']}/{x['fp']}")
    _save(a.label or ("baseline" if a.classes == "coco" else "finetuned"), r)


# ------------------------------------------------------------------ train / export
def cmd_train(a) -> None:
    from ultralytics import YOLO
    model = YOLO(a.model)
    t0 = time.time()
    extra = {"time": a.hours} if a.hours else {}       # a time budget in hours overrides epochs
    if a.lr0:
        extra["lr0"] = a.lr0                            # lower for fine-tuning an already trained model
    model.train(data=str(Path(a.data) / "data.yaml"), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=a.device,
                workers=a.workers, project=str(ROOT / "runs"), name=a.name, exist_ok=True, patience=0, plots=False,
                cache=a.cache, fraction=a.fraction, seed=0, close_mosaic=max(1, a.epochs // 5), amp=a.device != "cpu", **extra)
    n_train = len(list((Path(a.data) / "train" / "images").glob("*.jpg")))
    _save(a.label, {"base_model": a.model, "epochs": a.epochs, "time_budget_h": a.hours, "imgsz": a.imgsz, "batch": a.batch, "device": a.device,
                       "train_images": int(n_train * a.fraction), "hours": round((time.time() - t0) / 3600, 2),
                       "finished_at": time.strftime("%Y-%m-%d %H:%M")})


def cmd_export(a) -> None:
    from ultralytics import YOLO
    out = YOLO(a.model).export(format="onnx", imgsz=a.imgsz, opset=12, simplify=True, dynamic=False)
    dst = ROOT / "web" / "public" / "models" / "yolo-visdrone" / "model.onnx"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out, dst)
    meta = {"imgsz": a.imgsz, "names": NAMES, "source": a.source or Path(a.model).name,
            "tiles": [int(v) for v in a.tiles.split("x")] if a.tiles else None, "conf": a.conf}
    if a.from_sweep:
        # two ways the browser can run it, each with the threshold that scored best on the validation images
        res = {r["config"]: r for r in json.loads(OUT_JSON.read_text())[a.from_sweep]["results"]}
        modes = {}
        for mode, cfg in (("fast", f"{a.imgsz}"), ("thorough", f"{a.imgsz}+2x2")):
            if cfg in res:
                r = res[cfg]
                modes[mode] = {"tiles": r["tiles"], "conf": r["best_conf"], "f1": r["rows"]["all"]["f1"],
                               "recall": r["rows"]["all"]["recall"], "small_recall": r["rows"].get("all/small", {}).get("recall")}
        if not modes:
            raise SystemExit(f"sweep '{a.from_sweep}' has no result at {a.imgsz} px")
        meta["modes"] = modes
        meta["tiles"], meta["conf"] = modes.get("fast", next(iter(modes.values())))["tiles"], modes.get("fast", next(iter(modes.values())))["conf"]
    (dst.parent / "meta.json").write_text(json.dumps(meta, indent=1))
    print("exported", dst.relative_to(ROOT), f"{dst.stat().st_size / 1e6:.1f} MB")


# ------------------------------------------------------------------ demo run from real footage
def camera_motion(prev, cur) -> dict:
    """Estimate how the drone's view moved between two frames (ORB features + RANSAC similarity).

    Returns {"m": 2x3 matrix row-major} in image pixels, {"cut": True} when both frames are
    textured but share too little (the drone turned or flew to a new area), or None when a frame
    has too little texture to tell (fog, night, a plain surface): then nothing is assumed to move.
    """
    import cv2
    import numpy as np
    orb = cv2.ORB_create(2000)
    k1, d1 = orb.detectAndCompute(prev, None)
    k2, d2 = orb.detectAndCompute(cur, None)
    if d1 is None or d2 is None or len(k1) < 60 or len(k2) < 60:
        return None
    m = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=True).match(d1, d2)
    if len(m) < 30:
        return {"cut": True}
    p1 = np.float32([k1[x.queryIdx].pt for x in m])
    p2 = np.float32([k2[x.trainIdx].pt for x in m])
    H, inl = cv2.estimateAffinePartial2D(p1, p2, ransacReprojThreshold=3)
    if H is None or int(inl.sum()) < 25 or abs(H[0, 2]) > 0.6 * cur.shape[1] or abs(H[1, 2]) > 0.6 * cur.shape[0]:
        return {"cut": True}
    return {"m": [round(float(v), 4) for v in H.reshape(-1)], "inliers": int(inl.sum())}


def cmd_demo(a) -> None:
    """Run the trained detector on one VisDrone-DET sequence and save it as a replayable run."""
    import sys
    from datetime import datetime, timedelta

    import yaml
    from PIL import Image
    from ultralytics import YOLO
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "scripts"))
    from agent.config import load_property
    import numpy as np

    from agent.video import describe, map_coco
    from visdrone import colour_of, frame_gains
    model = YOLO(a.model)
    imgs = sorted(Path(a.images).glob(f"{a.seq}_*.jpg"))[a.skip: a.skip + a.max_frames]
    if not imgs:
        raise SystemExit(f"no images for sequence {a.seq}")
    sid = a.id or f"40_visdrone_{a.seq}"
    out_dir = ROOT / "web" / "public" / "data" / "visdrone" / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    tz = load_property().raw.get("timezone", "+05:30")
    start = datetime.fromisoformat(f"2026-12-10T{a.start}:00{tz}")
    first = int(imgs[0].stem.split("_")[1])
    frames = []
    prev_gray = None
    for n, img_path in enumerate(imgs):
        img = Image.open(img_path).convert("RGB")
        thumb = img.resize((640, round(img.height * 640 / img.width)))
        gray = np.asarray(thumb.convert("L"))
        camera = camera_motion(prev_gray, gray) if prev_gray is not None else None
        prev_gray = gray
        r = model(str(img_path), imgsz=a.imgsz, conf=a.conf, verbose=False, max_det=300)[0]
        raw = []
        for bx in r.boxes:
            x1, y1, x2, y2 = (float(v) for v in bx.xyxy[0])
            raw.append({"class": r.names[int(bx.cls)], "score": float(bx.conf), "bbox": [x1, y1, x2 - x1, y2 - y1],
                        "source": "yolo-visdrone"})
        dets = map_coco(raw, a.zone, min_score=a.conf)
        scale = 640 / img.width
        gains = frame_gains(img)
        for d in dets:
            if d.obj_class == "vehicle" and d.subtype in ("car", "van", "truck", "bus"):
                d.color = colour_of(img, d.bbox, gains)
            d.bbox = [round(v * scale) for v in d.bbox]
        name = f"frame_{n + 1:04d}.jpg"
        thumb.save(out_dir / name, quality=74)
        ts = start + timedelta(seconds=(int(img_path.stem.split("_")[1]) - first) / a.source_fps)
        fr = {"t": ts.strftime("%H:%M:%S"), "description": describe(dets), "image": f"/data/visdrone/{sid}/{name}",
              "source": "video", "detections": [d.model_dump(exclude={"entity_id"}, exclude_none=True) for d in dets]}
        if camera:
            fr["camera"] = camera
        if n == 0:
            fr["telemetry"] = {"zone": a.zone, "alt_m": 70, "battery_pct": 86, "drone_state": "HOVER"}
        frames.append(fr)
        print(f"frame {n + 1}/{len(imgs)}: {len(dets)} objects")
    sc = {"id": sid, "split": "video", "title": a.title or f"VisDrone sequence {a.seq}",
          "blurb": f"Real drone footage (VisDrone validation sequence {a.seq}, never used in training), "
                   f"seen by the drone-trained YOLOv8n. Vehicle colours estimated from pixels.",
          "start": start.isoformat(), "frames": frames, "ground_truth": {"alerts": [], "entities": []}}
    (ROOT / "scenarios" / f"{sid}.yaml").write_text(yaml.safe_dump(sc, sort_keys=False, allow_unicode=True))
    print(f"wrote scenarios/{sid}.yaml; now run: python scripts/build.py")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--zips", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--train-limit", type=int)
    p.add_argument("--val-limit", type=int)
    e = sub.add_parser("eval")
    e.add_argument("--model", required=True)
    e.add_argument("--classes", choices=["coco", "visdrone"], required=True)
    e.add_argument("--data", required=True)
    e.add_argument("--imgsz", type=int, default=640)
    e.add_argument("--conf", type=float, default=0.25)
    e.add_argument("--limit", type=int)
    e.add_argument("--label")
    t = sub.add_parser("train")
    t.add_argument("--data", required=True)
    t.add_argument("--model", default="yolov8n.pt")
    t.add_argument("--epochs", type=int, default=50)
    t.add_argument("--imgsz", type=int, default=640)
    t.add_argument("--batch", type=int, default=16)
    t.add_argument("--device", default="cpu")
    t.add_argument("--workers", type=int, default=2)
    t.add_argument("--fraction", type=float, default=1.0)
    t.add_argument("--cache", default=False)
    t.add_argument("--name", default="vigil-visdrone")
    t.add_argument("--hours", type=float, default=None, help="stop after this many hours (ultralytics 'time')")
    t.add_argument("--lr0", type=float, default=None)
    t.add_argument("--label", default="training", help="key in detector.json for this run's record")
    x = sub.add_parser("export")
    x.add_argument("--model", required=True)
    x.add_argument("--imgsz", type=int, default=640)
    x.add_argument("--tiles", default=None, help="e.g. 2x2: the browser also runs the model on overlapping tiles")
    x.add_argument("--conf", type=float, default=0.3)
    x.add_argument("--source", default=None, help="description shown in the app, e.g. '50 epochs, 6,471 images'")
    x.add_argument("--from-sweep", default=None, help="detector.json key of a sweep: writes 'fast' and 'thorough' browser modes")
    sw = sub.add_parser("sweep")
    sw.add_argument("--model", required=True)
    sw.add_argument("--data", default="/tmp/VisDrone-yolo")
    sw.add_argument("--configs", default="640,960,1280,640+2x2")
    sw.add_argument("--limit", type=int)
    sw.add_argument("--label", default="sweep")
    fb = sub.add_parser("fp-bench", help="what a setting invents on patches with no labelled object")
    fb.add_argument("--model", default="web/public/models/yolo-visdrone/model.onnx")
    fb.add_argument("--data", default="/tmp/VisDrone-yolo")
    fb.add_argument("--configs", default="960+2x2,960,640")
    fb.add_argument("--every", type=int, default=5)
    fb.add_argument("--limit", type=int, default=110)
    dm = sub.add_parser("demo")
    dm.add_argument("--images", required=True, help="VisDrone-DET images folder")
    dm.add_argument("--seq", required=True, help="sequence prefix, e.g. 0000291")
    dm.add_argument("--model", required=True)
    dm.add_argument("--zone", default="main_gate")
    dm.add_argument("--start", default="16:10")
    dm.add_argument("--title")
    dm.add_argument("--id")
    dm.add_argument("--imgsz", type=int, default=640)
    dm.add_argument("--conf", type=float, default=0.3)
    dm.add_argument("--source-fps", type=float, default=25.0)
    dm.add_argument("--max-frames", type=int, default=40)
    dm.add_argument("--skip", type=int, default=0)
    a = ap.parse_args()
    {"prepare": cmd_prepare, "eval": cmd_eval, "train": cmd_train, "export": cmd_export, "demo": cmd_demo, "sweep": cmd_sweep,
     "fp-bench": cmd_fpbench}[a.cmd](a)


if __name__ == "__main__":
    main()
