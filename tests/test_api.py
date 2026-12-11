"""API tests (no LLM keys needed: Q&A uses the deterministic fallback)."""
from __future__ import annotations

import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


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
    assert "V_AFTER_HOURS" in rules                       # a person moving through the scene at 01:30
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
    import time as _t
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
    from agent.pipeline import load_scenario
    from agent.scene import run_video_scenario
    sc = load_scenario(out)
    r = run_video_scenario(sc)
    assert sc["split"] == "video" and len(r["frames"]) == 3 and r["scene"]
    assert any(e["label"].startswith("Red car") for e in r["entities"])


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


def _stream_alerts(client, scenario):
    import json as _json
    out, cur = {"alerts": [], "events": []}, None
    with client.stream("GET", f"/api/stream/{scenario}?interval=0.15") as r:
        for line in r.iter_lines():
            if line.startswith("event: "):
                cur = line[7:]
            elif line.startswith("data: ") and cur == "frame":
                d = _json.loads(line[6:])
                out["alerts"] += d["alerts"]
                out["events"] += d["events"]
    return out


def test_owner_feedback_changes_the_next_live_run(client):
    alerts = client.get("/api/runs/02_repeat_visitor/alerts").json()["alerts"]
    repeat = next(a for a in alerts if a["rule_id"] == "SEC_REPEAT_VEHICLE")
    # before: streaming the scenario raises the repeat-vehicle alert
    assert any(a["rule_id"] == "SEC_REPEAT_VEHICLE" for a in _stream_alerts(client, "02_repeat_visitor")["alerts"])
    fb = client.post("/api/feedback", json={"alert_id": repeat["alert_id"], "verdict": "expected"}).json()
    assert fb["verdict"] == "expected" and fb["signature"].get("make")
    after = _stream_alerts(client, "02_repeat_visitor")
    assert not any(a["rule_id"] == "SEC_REPEAT_VEHICLE" for a in after["alerts"])
    assert any(e["kind"] == "HELD_BACK" for e in after["events"])
    # undo restores the old behaviour
    assert client.delete(f"/api/feedback/{fb['feedback_id']}").status_code == 200
    assert any(a["rule_id"] == "SEC_REPEAT_VEHICLE" for a in _stream_alerts(client, "02_repeat_visitor")["alerts"])


def test_false_alarm_feedback_for_a_person(client):
    alerts = client.get("/api/runs/03_night_loiter/alerts").json()["alerts"]
    loiter = next(a for a in alerts if a["rule_id"] == "SEC_LOITER")
    assert client.post("/api/feedback", json={"alert_id": loiter["alert_id"], "verdict": "expected"}).status_code == 422
    fb = client.post("/api/feedback", json={"alert_id": loiter["alert_id"], "verdict": "false_alarm"}).json()
    assert not any(a["rule_id"] == "SEC_LOITER" for a in _stream_alerts(client, "03_night_loiter")["alerts"])
    assert [x["feedback_id"] for x in client.get("/api/feedback").json()["items"]] == [fb["feedback_id"]]
    client.delete(f"/api/feedback/{fb['feedback_id']}")


def test_busy_drone_frames_are_accepted(client):
    # full-resolution detection on a crowded junction finds 100+ objects in one frame
    dets = [{"class": "car", "score": 0.6, "bbox": [(i % 20) * 25, (i // 20) * 20, 14, 9], "color": "grey"} for i in range(150)]
    r = client.post("/api/video/jobs", json={"name": "Junction", "zone": "main_gate", "start": "16:00", "detector": "yolo-visdrone",
                                             "frames": [{"t_s": 0, "image": _jpeg(), "detections": dets}]})
    assert r.status_code == 200, r.text


def test_upload_builds_its_own_scene(client):
    import time as _t
    frames = []
    for i in range(25):
        dets = [{"class": "person", "score": 0.8, "bbox": [40, 40, 8, 18]},                       # stands in the gate area
                {"class": "car", "score": 0.8, "bbox": [100 + 10 * i, 200, 24, 12], "color": "red"}]   # drives across
        frames.append({"t_s": i, "image": _jpeg(), "detections": dets, "camera": {"m": [1, 0, 0, 0, 1, 0]} if i else None})
    body = {"name": "Gate cam", "start": "14:00", "interval_s": 1, "frames": frames,
            "areas": [{"name": "Gate", "kind": "restricted", "rect": [0, 0, 0.3, 0.5]}]}
    job = client.post("/api/video/jobs", json=body).json()
    for _ in range(80):
        if client.get(f"/api/video/jobs/{job['job_id']}").json()["status"] == "done":
            break
        _t.sleep(0.1)
    b = client.get(f"/api/runs/{job['run_id']}/bundle").json()
    assert b["scene"]["areas"][0]["name"] == "Gate"
    rules = {a["rule_id"] for a in b["alerts"]}
    assert {"V_RESTRICTED", "V_LOITER"} <= rules and "SEC_LOITER" not in rules     # video rules, not the house's
    assert any("Gate" in e["log_text"] for e in b["events"])
    bad = client.post("/api/video/jobs", json={**body, "areas": [{"name": "X", "kind": "watch", "rect": [0, 0, 2, 1]}]})
    assert bad.status_code == 422


def test_live_session_logs_and_alerts_as_frames_arrive(client, monkeypatch):
    from agent import vision
    s = client.post("/api/live/sessions", json={"name": "Gate", "source": "camera", "start": "14:00",
                                                "areas": [{"name": "Gate", "kind": "restricted", "rect": [0, 0, 0.3, 0.5]}]}).json()
    sid = s["session_id"]
    got = []
    for i in range(4):
        r = client.post(f"/api/live/{sid}/frames", json={"t_s": i, "detections": [{"class": "person", "score": 0.8, "bbox": [40, 40, 8, 18]}],
                                                         "image": _jpeg()}).json()
        got += r["alerts"]
    assert any(a["rule_id"] == "V_RESTRICTED" for a in got)                       # raised while the video plays
    # the vision model, stubbed: its events become alerts in the same session
    monkeypatch.setattr(vision, "available", lambda: True)
    monkeypatch.setattr(vision, "look", lambda img, ctx="": {"scene": "A gate.", "objects": [], "model": "stub",
                                                                 "events": [{"type": "fire", "description": "flames by the gate", "confidence": 0.9, "box": None}]})
    r = client.post(f"/api/live/{sid}/look", json={"t_s": 3, "image": _jpeg()})
    assert r.status_code == 200 and r.json()["alerts"][0]["severity"] == "CRITICAL"
    done = client.post(f"/api/live/{sid}/finish").json()
    b = client.get(f"/api/runs/{done['run_id']}/bundle").json()
    assert b["scene"] and len(b["frames"]) == 4 and any(a["rule_id"] == "V_VISION" for a in b["alerts"])
    assert client.post(f"/api/live/{sid}/frames", json={"t_s": 9}).status_code == 404


def test_saved_live_runs_are_listed_newest_first(client):
    sid = client.post("/api/live/sessions", json={"name": "Listed clip", "source": "file"}).json()["session_id"]
    client.post(f"/api/live/{sid}/frames", json={"t_s": 0, "detections": [{"class": "car", "score": 0.7, "bbox": [60, 60, 30, 18]}],
                                                 "image": _jpeg()})
    run_id = client.post(f"/api/live/{sid}/finish").json()["run_id"]
    r = client.get("/api/runs/recent").json()
    top = r["runs"][0]
    assert top["id"] == run_id and top["title"] == "Listed clip" and top["frames"] == 1 and top["thumb"].startswith("/media/")
    assert r["keep_hours"] >= 1


def test_a_saved_run_is_indexed_again_after_a_restart(client):
    from api import main
    from agent import index
    sid = client.post("/api/live/sessions", json={"name": "Restart clip", "source": "file"}).json()["session_id"]
    for i in range(3):
        client.post(f"/api/live/{sid}/frames", json={"t_s": i, "detections": [{"class": "car", "score": 0.7, "bbox": [60 + 5 * i, 60, 30, 18]}]})
    run_id = client.post(f"/api/live/{sid}/finish").json()["run_id"]
    with main.LOCK:
        index.delete_run(main.DB, run_id)                    # what a restart does: the index starts from the seed
        main.DB.commit()
    r = client.post("/api/ask", json={"run_id": run_id, "question": "How many vehicles were seen?"})
    assert r.status_code == 200 and r.json()["answer"]
    assert len(client.get(f"/api/runs/{run_id}/frames").json()["frames"]) == 3


def test_live_session_watched_from_replay_can_be_discarded(client):
    s = client.post("/api/live/sessions", json={"name": "Replayed clip", "source": "file"}).json()
    sid, run_id = s["session_id"], s["run_id"]
    for i in range(3):
        client.post(f"/api/live/{sid}/frames", json={"t_s": i, "detections": [{"class": "car", "score": 0.7, "bbox": [60, 60, 30, 18]}],
                                                     "image": _jpeg()})
    r = client.post(f"/api/live/{sid}/finish?save=false").json()
    assert r["run_id"] is None and r["saved"] is False and r["frames"] == 3
    assert client.get(f"/api/runs/{run_id}/bundle").status_code == 404            # nothing kept: no run, no frames
    assert client.post(f"/api/live/{sid}/frames", json={"t_s": 9}).status_code == 404


def test_live_look_without_a_vision_model_says_so(client):
    sid = client.post("/api/live/sessions", json={"source": "file"}).json()["session_id"]
    r = client.post(f"/api/live/{sid}/look", json={"t_s": 0, "image": _jpeg()})
    assert r.status_code == 503 and "Gemini" in r.json()["error"]["message"]
    client.post(f"/api/live/{sid}/finish")


def _jpeg_n(n):
    import base64
    return "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0" + str(n).encode() * 50 + b"\xff\xd9").decode()


def _wait_job(client, jid):
    import time as _t
    for _ in range(100):
        s = client.get(f"/api/video/jobs/{jid}").json()
        if s["status"] in ("done", "error"):
            return s
        _t.sleep(0.1)
    return s


def test_uploaded_clip_asks_the_vision_model_only_on_events(client, monkeypatch, tmp_path):
    """Event-triggered vision on an uploaded clip: first frame, a new object, then the cap; cached on re-run."""
    from agent import vision
    monkeypatch.setenv("VISION_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(vision, "available", lambda: True)
    monkeypatch.setattr(vision, "take_slot", lambda: 0.0)
    asked = []

    def look(img, ctx=""):
        asked.append(ctx)
        return {"scene": "A soldier with a rifle stands in rubble.", "model": "stub",
                "objects": [{"label": "soldier", "box": None}, {"label": "rifle", "box": None}], "events": []}
    monkeypatch.setattr(vision, "look", look)
    frames = []
    for i in range(25):                                   # one frame a second for 25 s
        dets = [{"class": "person", "score": 0.9, "bbox": [100, 100, 12, 30]}]
        if i >= 5:
            dets.append({"class": "car", "score": 0.8, "bbox": [400, 200, 60, 30], "color": "red"})
        frames.append({"t_s": i, "image": _jpeg_n(i), "detections": dets})
    body = {"name": "Event clip", "frames": frames, "vision": True, "vision_max": 3}
    j = client.post("/api/video/jobs", json=body).json()
    s = _wait_job(client, j["job_id"])
    assert s["status"] == "done", s
    r = s["report"]
    assert r["vision_calls"] == 3 and r["vision_cached"] == 0 and r["frames"] == 25          # capped at 3
    assert r["vision_reasons"] == {"first frame": 1, "new object": 1, "10 s since the last look": 1}
    assert len(asked) == 3                                # never per frame
    b = client.get(f"/api/runs/{j['run_id']}/bundle").json()
    assert any(a["rule_id"] == "V_VISION" and "eapon" in a["text"] for a in b["alerts"])   # rifle listed -> weapon alert
    hits = client.get(f"/api/runs/{j['run_id']}/frames", params={"q": "soldier"}).json()
    assert hits["total"] == 3                             # the vision model's words enrich those frames, and are searchable
    assert b["stats"]["clock_known"] is False             # no start time given

    j2 = client.post("/api/video/jobs", json=body).json()     # the same clip again: answers come from the cache
    r2 = _wait_job(client, j2["job_id"])["report"]
    assert r2["vision_calls"] == 0 and r2["vision_cached"] == 3 and len(asked) == 3


def test_uploaded_clip_stops_looking_when_quotas_are_used_up(client, monkeypatch, tmp_path):
    from agent import vision
    monkeypatch.setenv("VISION_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(vision, "available", lambda: True)
    monkeypatch.setattr(vision, "take_slot", lambda: 0.0)
    n = []

    def look(img, ctx=""):
        n.append(1)
        raise vision.VisionWait(3600, "daily free quota used up")
    monkeypatch.setattr(vision, "look", look)
    frames = [{"t_s": i, "image": _jpeg_n(100 + i), "detections": [{"class": "car", "score": 0.8, "bbox": [10 * i, 50, 40, 20]}]}
              for i in range(15)]
    j = client.post("/api/video/jobs", json={"name": "Quota clip", "frames": frames}).json()
    s = _wait_job(client, j["job_id"])
    assert s["status"] == "done" and len(n) == 1 and "daily free quota" in s["report"]["vision_resting"]


def _vehicle_clip(client, monkeypatch, tmp_path, scene, vehicles):
    from agent import vision
    monkeypatch.setenv("VISION_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(vision, "available", lambda: True)
    monkeypatch.setattr(vision, "take_slot", lambda: 0.0)
    monkeypatch.setattr(vision, "look", lambda img, ctx="": {"scene": scene, "vehicles": vehicles, "model": "stub",
                                                             "objects": [{"label": "crowd", "box": None}], "events": []})
    frames = [{"t_s": i, "image": _jpeg_n(100 + i), "detections": [
        {"class": "person", "score": 0.6, "bbox": [300, 180, 10, 22]},
        {"class": "car", "score": 0.66, "bbox": [117, 272, 54, 71], "color": "black"},     # confidently wrong
        {"class": "car", "score": 0.6, "bbox": [190, 259, 19, 26], "color": "black"}]} for i in range(6)]
    j = client.post("/api/video/jobs", json={"name": scene, "frames": frames, "vision": True}).json()
    s = _wait_job(client, j["job_id"])
    assert s["status"] == "done", s
    return s, client.get(f"/api/runs/{j['run_id']}/bundle").json()


def test_vision_model_vetoes_cars_it_does_not_see(client, monkeypatch, tmp_path):
    """A night fire show: the detector reports cars at 60-66%, the vision model counts none. No car is tracked,
    from the very first frame, and the log says why."""
    s, b = _vehicle_clip(client, monkeypatch, tmp_path, "Performers doing a fire dance show in front of a crowd at night.", 0)
    assert not [e for e in b["entities"] if e["obj_class"] == "vehicle"]
    assert [e for e in b["entities"] if e["obj_class"] == "person"]
    assert s["report"]["vehicles_held"] == 12
    assert any(e["kind"] == "HELD_BACK" and "no vehicles" in e["log_text"] for e in b["events"])
    assert all(f.get("no_vehicles") for f in b["frames"])


def test_cars_stay_when_the_scene_is_a_road(client, monkeypatch, tmp_path):
    """A count of 0 on a street is more likely a miss of small cars than proof there are none."""
    _, b = _vehicle_clip(client, monkeypatch, tmp_path, "A busy street seen from above.", 0)
    assert [e for e in b["entities"] if e["obj_class"] == "vehicle"]


def test_cars_stay_when_the_vision_model_sees_them(client, monkeypatch, tmp_path):
    s, b = _vehicle_clip(client, monkeypatch, tmp_path, "A courtyard with a crowd.", 2)
    assert [e for e in b["entities"] if e["obj_class"] == "vehicle"] and s["report"]["vehicles_held"] == 0


def test_vision_contract_keeps_the_vehicle_count():
    from agent.vision import clean
    assert clean({"scene": "x", "vehicles": 3})["vehicles"] == 3
    assert clean({"scene": "x", "vehicles": "none"})["vehicles"] is None
    assert clean({"scene": "x"})["vehicles"] is None


def test_live_session_tells_the_browser_to_drop_cars_the_vision_model_does_not_see(client, monkeypatch):
    from agent import vision
    monkeypatch.setattr(vision, "available", lambda: True)
    monkeypatch.setattr(vision, "take_slot", lambda: 0.0)
    sid = client.post("/api/live/sessions", json={"name": "Show", "source": "camera"}).json()["session_id"]
    car = [{"class": "car", "score": 0.7, "bbox": [40, 40, 30, 20]}]
    assert client.post(f"/api/live/{sid}/frames", json={"t_s": 0, "detections": car, "image": _jpeg()}).json()["no_vehicles"] is False
    monkeypatch.setattr(vision, "look", lambda img, ctx="": {"scene": "A fire show at night.", "vehicles": 0, "objects": [],
                                                             "events": [], "model": "stub"})
    assert client.post(f"/api/live/{sid}/look", json={"t_s": 0.5, "image": _jpeg()}).json()["no_vehicles"] is True
    r = client.post(f"/api/live/{sid}/frames", json={"t_s": 1, "detections": car, "image": _jpeg()}).json()
    assert r["no_vehicles"] is True and any(e["kind"] == "HELD_BACK" for e in r["events"])
    b = client.get(f"/api/runs/{client.post(f'/api/live/{sid}/finish').json()['run_id']}/bundle").json()
    assert b["frames"][1]["detections"] == [] and b["frames"][1]["vehicles_held"] == 1
