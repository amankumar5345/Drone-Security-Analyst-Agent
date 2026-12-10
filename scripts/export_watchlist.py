"""Build the watch-list detector for the browser.

YOLO-World (YOLOv8s-worldv2, Ultralytics, AGPL-3.0) is an open-vocabulary detector: it finds things by
name. This script gives it the names in config/watchlist.yaml (their CLIP text embeddings are baked
into the model, so the browser needs no text model), exports it to ONNX and writes it where the
console loads it:

    web/public/models/yolo-world/model.onnx   (~49 MB, fp32, any input size)
    web/public/models/yolo-world/meta.json    (names, per-name thresholds)

    pip install ultralytics            # pulls the CLIP package the first time names are set
    python scripts/export_watchlist.py [--weights yolov8s-worldv2.pt] [--check path/to/image.jpg]

Run it again after editing the watch list, then commit the two files.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent import watchlist  # noqa: E402

OUT = ROOT / "web" / "public" / "models" / "yolo-world"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--weights", default="yolov8s-worldv2.pt", help="YOLO-World weights (downloaded if missing)")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--check", help="an image to run the exported model on, as a sanity check")
    a = ap.parse_args()

    from ultralytics import YOLO
    names = watchlist.names()
    model = YOLO(a.weights)
    model.set_classes(names)                     # CLIP text embeddings for each name, stored in the model
    work = Path(a.weights).resolve().parent
    tmp = work / "watchlist-custom.pt"
    model.save(str(tmp))
    onnx = YOLO(str(tmp)).export(format="onnx", imgsz=a.imgsz, dynamic=True, simplify=False, opset=12)

    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(onnx, OUT / "model.onnx")
    items = watchlist.items()
    lowest = min(v["conf"] for v in items.values())
    meta = {
        "imgsz": a.imgsz, "dynamic": True, "live_imgsz": a.imgsz, "names": names,
        "conf": lowest, "class_conf": {n: v["conf"] for n, v in items.items()},
        "ignore": [n for n, v in items.items() if not v["report"]],     # absorbing everyday words: dropped
        "class_of": {n: v["class"] for n, v in items.items() if v["report"]},   # how the agent tracks each name
        "modes": {"fast": {"conf": lowest}},
        "source": "YOLOv8s-worldv2 (Ultralytics, AGPL-3.0) with the names in config/watchlist.yaml",
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=1))
    print(f"{len(names)} names -> {OUT / 'model.onnx'} ({(OUT / 'model.onnx').stat().st_size / 1e6:.1f} MB)")

    if a.check:
        res = YOLO(str(OUT / "model.onnx"), task="detect").predict(a.check, imgsz=a.imgsz, conf=lowest, verbose=False)[0]
        found = [(names[int(c)], round(float(s), 2)) for c, s in zip(res.boxes.cls, res.boxes.conf)
                 if float(s) >= items[names[int(c)]]["conf"] and items[names[int(c)]]["report"]]
        print("check:", found or "nothing above the thresholds")


if __name__ == "__main__":
    main()
