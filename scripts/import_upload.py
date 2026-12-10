"""Turn a downloaded upload ("Save as a demo run" on the Real video page) into a permanent run.

    python scripts/import_upload.py ~/Downloads/vigil-run-driveway.json
    python scripts/build.py

Frames are written to web/public/data/video/<id>/ and a scenario YAML (split: video) is
created, so the footage is replayable, searchable and askable without uploading again.
"""
from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
KEEP = ("obj_class", "subtype", "color", "make", "model", "attributes", "zone", "action", "confidence", "bbox", "source")


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:40] or "footage"


def import_bundle(bundle: dict, root: Path = ROOT, slug: str | None = None) -> Path:
    slug = slug or slugify(bundle["scenario"].get("title") or bundle["run_id"])
    existing = sorted((root / "scenarios").glob("*.yaml"))
    n = max([int(p.name[:2]) for p in existing if p.name[:2].isdigit()] + [19]) + 1
    sid = f"{n:02d}_video_{slug}"
    img_dir = root / "web" / "public" / "data" / "video" / sid
    img_dir.mkdir(parents=True, exist_ok=True)
    frames = []
    for i, f in enumerate(bundle["frames"]):
        data = f.get("image_data")
        if not data:
            raise ValueError(f"frame {i + 1} has no image_data; download the run again from the Real video page")
        name = f"frame_{i + 1:04d}.jpg"
        (img_dir / name).write_bytes(base64.b64decode(data.split(",", 1)[1] if data.startswith("data:") else data))
        fr = {"t": f["ts"][11:19], "t_s": f.get("t_s", i), "description": f["description"], "image": f"/data/video/{sid}/{name}", "source": "video",
              "detections": [{k: d[k] for k in KEEP if d.get(k) not in (None, [], "")} for d in f.get("detections", [])]}
        if f.get("caption"):
            fr["caption"] = f["caption"]
        cam = f.get("camera")
        if cam:
            fr["camera"] = cam
        if i == 0 and f.get("telemetry"):
            t = f["telemetry"]
            fr["telemetry"] = {"zone": t.get("zone"), "alt_m": t.get("alt_m") or 40, "battery_pct": t.get("battery_pct") or 90,
                               "drone_state": "HOVER"}
        frames.append(fr)
    scene = bundle.get("scene") or {}
    W, H = scene.get("width", 512), scene.get("height", 288)
    areas = [{"name": a["name"], "kind": a["kind"], "rect": [round(a["rect"][0] / W, 4), round(a["rect"][1] / H, 4),
                                                             round(a["rect"][2] / W, 4), round(a["rect"][3] / H, 4)]}
             for a in scene.get("areas", [])]
    sc = {"id": sid, "split": "video", "title": bundle["scenario"].get("title") or "Saved footage",
          "areas": areas, "interval_s": scene.get("interval_s", 1.0), "frame_size": [W, H],
          "detector": bundle.get("stats", {}).get("detector", "coco-ssd"),
          "blurb": "Real footage uploaded through the dashboard, detected in the browser"
                   + (" plus vision-model captions." if bundle.get("stats", {}).get("captions") else "."),
          "start": bundle["frames"][0]["ts"], "frames": frames, "ground_truth": {"alerts": [], "entities": []}}
    out = root / "scenarios" / f"{sid}.yaml"
    out.write_text(yaml.safe_dump(sc, sort_keys=False, allow_unicode=True))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle")
    ap.add_argument("--id", help="short name for the run (default: from its title)")
    a = ap.parse_args()
    out = import_bundle(json.loads(Path(a.bundle).read_text()), slug=a.id)
    print(f"wrote {out.relative_to(ROOT)} — now run: python scripts/build.py")


if __name__ == "__main__":
    sys.exit(main())
