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


def _tracker():
    from datetime import datetime, timedelta

    from agent.config import load_property
    from agent.schemas import Detection
    from agent.tracker import Tracker
    t0 = datetime.fromisoformat("2026-12-10T16:00:00+05:30")
    return Tracker(load_property(), "test"), Detection, t0, timedelta


def test_camera_motion_keeps_identity_when_the_drone_drifts():
    tr, Det, t0, td = _tracker()
    car = dict(obj_class="vehicle", subtype="car", color="grey", zone="main_gate", source="yolo-visdrone")
    tr.observe("f1", t0, [Det(bbox=[100, 100, 30, 20], **car), Det(bbox=[300, 120, 30, 20], **car)])
    # the drone slid 150 px left: both cars appear 150 px to the right, one with a flickered colour
    moved = [Det(bbox=[250, 100, 30, 20], **car), Det(bbox=[450, 120, 30, 20], **{**car, "color": "silver"})]
    tr.observe("f2", t0 + td(seconds=8), moved, camera={"m": [1, 0, 150, 0, 1, 0]})
    assert len(tr.entities) == 2


def test_view_cut_does_not_reuse_identities_by_colour():
    tr, Det, t0, td = _tracker()
    car = dict(obj_class="vehicle", subtype="car", color="grey", zone="main_gate", source="yolo-visdrone")
    tr.observe("f1", t0, [Det(bbox=[100, 100, 30, 20], **car)])
    tr.observe("f2", t0 + td(seconds=8), [Det(bbox=[100, 100, 30, 20], **car)], camera={"cut": True})
    assert len(tr.entities) == 2  # a grey car in a new view is not assumed to be the same grey car


def test_colour_ignores_scene_tint():
    from PIL import Image
    # a neutral grey car in a frame with a strong blue cast
    img = Image.new("RGB", (200, 100), (90, 100, 140))
    img.paste((150, 160, 205), (80, 30, 120, 70))
    assert visdrone.colour_of(img, [80, 30, 40, 40], visdrone.frame_gains(img)) in ("grey", "silver", "white")
    red = Image.new("RGB", (200, 100), (90, 100, 140))
    red.paste((190, 30, 40), (80, 30, 120, 70))
    assert visdrone.colour_of(red, [80, 30, 40, 40], visdrone.frame_gains(red)) == "red"


def test_tracking_with_a_detector_and_camera_motion(dataset):
    pytest.importorskip("cv2")                                     # offline extra, not installed in CI
    root, seq = dataset
    ann = visdrone.read_annotations(root / "annotations" / f"{seq}.txt")

    def fake_detector(path):
        # the true boxes, minus the pedestrian, plus one false box: like a detector that misses small things
        fi = int(Path(path).stem)
        out = [(0.9, visdrone.CATS[b["cat"]][0], [b["bbox"][0] + 1, b["bbox"][1], b["bbox"][2], b["bbox"][3]])
               for b in ann[fi] if b["cat"] != 1]
        return out + [(0.4, "vehicle", [5, 240, 20, 12])]

    m = visdrone.track_sequence(root, seq, 1.0, 25.0, True, 20, detector=fake_detector, motion=True)
    assert m["detection_recall"] is not None and 0.6 < m["detection_recall"] < 1.0
    assert m["identity_f1"] >= 0.9 and m["real_objects"] == 3     # the pedestrian was never detected


def test_tiles_cover_the_frame_and_merge_duplicates():
    import train_visdrone as tv
    tiles = tv.tiles_for(1360, 765, (2, 2))
    assert len(tiles) == 4
    assert min(x for x, *_ in tiles) == 0 and max(x + w for x, _, w, _ in tiles) == 1360
    assert max(y + h for _, y, _, h in tiles) == 765
    assert tiles[1][0] < tiles[0][2]                              # neighbours overlap
    # the same car found by the full frame and by a tile is kept once, a different car stays
    merged = tv.nms([(0.8, "vehicle", [100, 100, 30, 18]), (0.6, "vehicle", [101, 100, 30, 18]),
                     (0.7, "vehicle", [400, 300, 30, 18]), (0.5, "person", [100, 100, 30, 18])])
    assert len(merged) == 3 and merged[0][0] == 0.8
