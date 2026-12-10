"""VisDrone tooling on a tiny synthetic dataset in the real VisDrone-VID format."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import visdrone  # noqa: E402


@pytest.fixture()
def dataset(tmp_path):
    from PIL import Image, ImageDraw
    root = tmp_path / "VisDrone2019-VID-val"
    seq = "uav0000001_00000_v"
    (root / "sequences" / seq).mkdir(parents=True)
    (root / "annotations").mkdir()
    rows = []
    for f in range(1, 251):                                   # 10 s at 25 fps
        img = Image.new("RGB", (480, 270), (90, 100, 95))
        d = ImageDraw.Draw(img)
        objs = [(1, 4, 20 + f, 40, 40, 22, (200, 30, 30)),       # red car driving right
                (2, 4, 400 - f, 160, 40, 22, (30, 60, 200)),     # blue car driving left, other lane
                (3, 1, 200, 220 - f // 10, 10, 20, (240, 240, 240))]  # pedestrian walking slowly
        if f > 150:
            objs.append((4, 4, 300, 100, 40, 22, (200, 30, 30)))  # a second red car appears later
        for tid, cat, x, y, w, h, col in objs:
            d.rectangle([x, y, x + w, y + h], fill=col)
            rows.append(f"{f},{tid},{x},{y},{w},{h},1,{cat},0,0")
        rows.append(f"{f},-1,0,0,30,30,0,0,0,0")              # ignored region in the corner
        rows.append(f"{f},9,440,240,10,10,1,11,0,0")          # 'others' is dropped
        img.save(root / "sequences" / seq / f"{f:07d}.jpg")
    (root / "annotations" / f"{seq}.txt").write_text("\n".join(rows))
    return root, seq


def test_reads_visdrone_annotations(dataset):
    root, seq = dataset
    ann = visdrone.read_annotations(root / "annotations" / f"{seq}.txt")
    assert len(ann[1]) == 3 and len(ann[200]) == 4 and ann[-1]       # 'others' dropped, ignored regions kept apart


def test_position_tracking_keeps_every_identity(dataset):
    root, seq = dataset
    m = visdrone.track_sequence(root, seq, sample_fps=5, source_fps=25, spatial=True, max_frames=200)
    assert m["id_switches"] == 0 and m["identities"] == m["real_objects"] == 4
    assert m["identity_f1"] == 1.0


def test_identity_metrics_count_switches():
    pairs = [(1, "a"), (1, "a"), (1, "b"), (2, "b")]
    order = [(1, 1, "a"), (1, 2, "a"), (1, 3, "b"), (2, 3, "b")]
    m = visdrone.identity_metrics(pairs, order)
    assert m["id_switches"] == 1 and m["coverage"] == 0.75 and m["purity"] == 0.75


def test_convert_writes_a_replayable_run(dataset, tmp_path, monkeypatch):
    root, seq = dataset
    out_root = tmp_path / "proj"
    (out_root / "scenarios").mkdir(parents=True)
    monkeypatch.setattr(visdrone, "ROOT", out_root)
    visdrone.main(["convert", "--root", str(root), "--seq", seq, "--zone", "parking", "--start", "23:40",
                   "--sample-fps", "2", "--id", "30_visdrone_test"])
    from agent.pipeline import load_scenario, run_scenario
    sc = load_scenario(out_root / "scenarios" / "30_visdrone_test.yaml")
    r = run_scenario(sc)
    assert len(r["frames"]) == 21 and (out_root / "web/public/data/visdrone/30_visdrone_test/frame_0001.jpg").exists()
    labels = {e["label"] for e in r["entities"]}
    assert "Red car" in labels and "Blue car" in labels
    assert any(a["rule_id"] == "SEC_AFTERHOURS_VEHICLE" for a in r["alerts"])     # cars at the parking at 23:40
