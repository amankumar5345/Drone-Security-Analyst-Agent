"""API tests (no LLM keys needed: Q&A uses the deterministic fallback)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    if not (ROOT / "db" / "seed.sqlite").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    os.environ["DB_LIVE_PATH"] = str(tmp_path_factory.mktemp("db") / "live.sqlite")
    os.environ["MEDIA_DIR"] = str(tmp_path_factory.mktemp("media"))
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        os.environ[k] = ""
    from fastapi.testclient import TestClient

    from api.main import app
    return TestClient(app)


def test_health(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["frames_indexed"] > 50


def test_show_all_truck_events(client):
    r = client.get("/api/runs/02_repeat_visitor/frames", params={"object": "truck"}).json()
    assert r["total"] >= 4


def test_query_by_time(client):
    r = client.get("/api/runs/03_night_loiter/frames", params={"from": "00:00", "to": "00:03"}).json()
    assert r["total"] == 4


def test_unknown_run_is_404_with_hint(client):
    r = client.get("/api/runs/nope/frames")
    assert r.status_code == 404 and r.json()["error"]["hint"]


def test_ask_what_objects_with_citations(client):
    r = client.post("/api/ask", json={"run_id": "02_repeat_visitor", "question": "What objects were in the video?"}).json()
    assert "F150" in r["answer"] and r["citations"] and r["answered_by"] == "fallback"


def test_ask_when_did_truck_return(client):
    r = client.post("/api/ask", json={"run_id": "02_repeat_visitor", "question": "When did the blue truck come back?"}).json()
    assert "13:52" in r["answer"]


def test_ask_alerts(client):
    r = client.post("/api/ask", json={"run_id": "03_night_loiter", "question": "Any alerts?"}).json()
    assert "loitering" in r["answer"]


def test_sandbox_injection_raises_alert(client):
    s = client.post("/api/sandbox", json={"scenario_id": "03_night_loiter"}).json()
    r = client.post(f"/api/sandbox/{s['session_id']}/frames",
                    json={"description": "Person climbing the perimeter fence near the shed", "time": "01:30",
                          "zone": "perimeter_fence"}).json()
    rules = {a["rule_id"] for a in r["alerts"]}
    assert "SEC_CLIMB" in rules and r["frame"]["ts"][11:16] == "01:30"
    q = client.get(f"/api/runs/{s['run_id']}/frames", params={"q": "climbing"}).json()
    assert q["total"] == 1


def test_bad_zone_rejected(client):
    s = client.post("/api/sandbox", json={"scenario_id": "01_normal_day"}).json()
    r = client.post(f"/api/sandbox/{s['session_id']}/frames", json={"description": "person", "zone": "moon"})
    assert r.status_code == 422


def _jpeg():
    # smallest valid-looking JPEG header is enough for the server's checks
    import base64
    return "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + b"0" * 200 + b"\xff\xd9").decode()


def test_uploaded_video_becomes_a_searchable_run(client):
    import time as _t
    frames = []
    for i in range(8):
        dets = [{"class": "person", "score": 0.9, "bbox": [10, 10, 40, 90], "moving": i < 2}]
        if i >= 3:
            dets.append({"class": "car", "score": 0.8, "bbox": [100, 50, 200, 90], "color": "red", "moving": i == 3})
        frames.append({"t_s": i * 30, "image": _jpeg(), "detections": dets})
    r = client.post("/api/video/jobs", json={"name": "Test clip", "zone": "backyard", "start": "01:30", "frames": frames})
    assert r.status_code == 200, r.text
    job = r.json()
    for _ in range(50):
        s = client.get(f"/api/video/jobs/{job['job_id']}").json()
        if s["status"] in ("done", "error"):
            break
        _t.sleep(0.1)
    assert s["status"] == "done", s
    b = client.get(f"/api/runs/{job['run_id']}/bundle").json()
    assert len(b["frames"]) == 8 and b["frames"][0]["image_url"].startswith("/media/")
    rules = {a["rule_id"] for a in b["alerts"]}
    assert "SEC_RESTRICTED" in rules                      # person in the backyard at 01:30
    people = [e for e in b["entities"] if e["obj_class"] == "person"]
    assert len(people) == 1                               # one person tracked across all frames
    q = client.get(f"/api/runs/{job['run_id']}/frames", params={"object": "red car"}).json()
    assert q["total"] == 5
    img = client.get(b["frames"][0]["image_url"])
    assert img.status_code == 200


def test_video_upload_rejects_non_jpeg(client):
    import base64
    bad = "data:image/png;base64," + base64.b64encode(b"\x89PNG....").decode()
    r = client.post("/api/video/jobs", json={"zone": "driveway", "frames": [{"t_s": 0, "image": bad, "detections": []}]})
    assert r.status_code == 422


def test_meaning_search_finds_the_intruders(client):
    r = client.get("/api/runs/04_intrusion/search", params={"q": "anyone acting suspicious near the back"}).json()
    assert r["engine"] == "concepts" and r["results"]
    assert all(x["frame"]["ts"][11:16] >= "01:24" for x in r["results"][:4])


def test_saved_upload_imports_as_a_scenario(client, tmp_path):
    import base64, sys, time as _t
    sys.path.insert(0, "scripts")
    from import_upload import import_bundle
    frames = [{"t_s": i * 5, "image": _jpeg(), "detections": [{"class": "car", "score": 0.9, "bbox": [1, 2, 30, 20], "color": "red"}]}
              for i in range(3)]
    job = client.post("/api/video/jobs", json={"name": "Red car test", "zone": "driveway", "start": "10:00", "frames": frames}).json()
    for _ in range(50):
        if client.get(f"/api/video/jobs/{job['job_id']}").json()["status"] == "done":
            break
        _t.sleep(0.1)
    b = client.get(f"/api/runs/{job['run_id']}/bundle").json()
    for f in b["frames"]:
        f["image_data"] = _jpeg()
    (tmp_path / "scenarios").mkdir()
    out = import_bundle(b, root=tmp_path)
    from agent.pipeline import load_scenario, run_scenario
    sc = load_scenario(out)
    r = run_scenario(sc)
    assert sc["split"] == "video" and len(r["frames"]) == 3
    assert any(e["label"] == "Red car" for e in r["entities"])


def test_live_stream_pushes_each_frame_then_a_summary(client):
    import json as _json
    with client.stream("GET", "/api/stream/03_night_loiter?interval=0.15") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        events, cur = [], None
        for line in r.iter_lines():
            if line.startswith("event: "):
                cur = line[7:]
            elif line.startswith("data: "):
                events.append((cur, _json.loads(line[6:])))
    kinds = [k for k, _ in events]
    assert kinds[0] == "start" and kinds[-1] == "done"
    frames = [d for k, d in events if k == "frame"]
    assert len(frames) == events[0][1]["frames"]
    assert any(a["rule_id"] == "SEC_LOITER" for f in frames for a in f["alerts"])
    run_id = events[-1][1]["run_id"]
    # the streamed run is indexed like any other and can be queried afterwards
    assert client.get(f"/api/runs/{run_id}/alerts").status_code == 200
    b = client.get(f"/api/runs/{run_id}/bundle").json()
    assert len(b["frames"]) == len(frames) and b["one_sentence"]
    assert client.get("/api/runs/live-../bundle").status_code == 404


def test_unknown_stream_is_404(client):
    assert client.get("/api/stream/nope").status_code == 404
