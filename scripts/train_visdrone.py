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
    model.train(data=str(Path(a.data) / "data.yaml"), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, device=a.device,
                workers=a.workers, project=str(ROOT / "runs"), name=a.name, exist_ok=True, patience=0, plots=False,
                cache=a.cache, fraction=a.fraction, seed=0, close_mosaic=max(1, a.epochs // 5), amp=a.device != "cpu")
    n_train = len(list((Path(a.data) / "train" / "images").glob("*.jpg")))
    _save("training", {"base_model": a.model, "epochs": a.epochs, "imgsz": a.imgsz, "batch": a.batch, "device": a.device,
                       "train_images": int(n_train * a.fraction), "hours": round((time.time() - t0) / 3600, 2),
                       "finished_at": time.strftime("%Y-%m-%d %H:%M")})


def cmd_export(a) -> None:
    from ultralytics import YOLO
    out = YOLO(a.model).export(format="onnx", imgsz=a.imgsz, opset=12, simplify=True, dynamic=False)
    dst = ROOT / "web" / "public" / "models" / "yolo-visdrone" / "model.onnx"
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(out, dst)
    (dst.parent / "meta.json").write_text(json.dumps({"imgsz": a.imgsz, "names": NAMES, "source": Path(a.model).name}, indent=1))
    print("exported", dst.relative_to(ROOT), f"{dst.stat().st_size / 1e6:.1f} MB")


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
    x = sub.add_parser("export")
    x.add_argument("--model", required=True)
    x.add_argument("--imgsz", type=int, default=640)
    a = ap.parse_args()
    {"prepare": cmd_prepare, "eval": cmd_eval, "train": cmd_train, "export": cmd_export}[a.cmd](a)


if __name__ == "__main__":
    main()
