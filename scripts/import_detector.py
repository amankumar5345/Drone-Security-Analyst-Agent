"""Install a detector trained in the GPU notebook (notebooks/train_visdrone_gpu.ipynb).

    python scripts/import_detector.py vigil-detector.zip
    python scripts/build.py && git add web/public && git commit -m "New detector" && git push

The zip holds files at their repository paths. Only the expected paths are extracted.
"""
from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED = {
    "web/public/models/yolo-visdrone/model.onnx",
    "web/public/models/yolo-visdrone/meta.json",
    "web/public/data/detector.json",
    "web/public/data/visdrone_eval.json",
}


def main(path: str) -> None:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        unknown = names - ALLOWED
        if unknown:
            print("skipping unexpected files:", ", ".join(sorted(unknown)))
        if "web/public/models/yolo-visdrone/model.onnx" in names:
            if not z.read("web/public/models/yolo-visdrone/model.onnx")[:64]:
                raise SystemExit("model.onnx is empty")
            meta = json.loads(z.read("web/public/models/yolo-visdrone/meta.json"))
            if len(meta.get("names", [])) != 10 or meta.get("imgsz") not in (480, 512, 640, 800, 960, 1024, 1280):
                raise SystemExit(f"meta.json does not look like a VisDrone detector: {meta}")
        for name in sorted(names & ALLOWED):
            if name.endswith(".json") and name != "web/public/models/yolo-visdrone/meta.json":
                old = ROOT / name
                merged = json.loads(old.read_text()) if old.exists() else {}
                merged.update(json.loads(z.read(name)))       # keep earlier results, overwrite what was re-measured
                old.write_text(json.dumps(merged, indent=1))
            else:
                (ROOT / name).parent.mkdir(parents=True, exist_ok=True)
                (ROOT / name).write_bytes(z.read(name))
            print("installed", name)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    main(sys.argv[1])
