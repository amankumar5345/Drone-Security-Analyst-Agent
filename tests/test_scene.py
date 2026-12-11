"""Scene mode: the agent on real footage, with no predefined property (agent/scene.py)."""
from datetime import datetime

from agent.scene import SceneSession

T0 = datetime.fromisoformat("2026-12-10T14:00:00+05:30")


def car(x, y, color="grey"):
    return {"class": "car", "score": 0.8, "bbox": [x, y, 24, 12], "color": color}


def person(x, y):
    return {"class": "person", "score": 0.8, "bbox": [x, y, 8, 18]}


def test_parked_cars_keep_their_identity_while_the_drone_pans():
    s = SceneSession("t1", "pan", 512, 288, T0)
    for i in range(15):
        # the drone slides right by 12 px a frame: everything on the ground slides left
        dets = [car(300 - 12 * i, 100), car(340 - 12 * i, 140, "red"), car(380 - 12 * i, 100, "white")]
        s.process(i, float(i), dets, {"m": [1, 0, -12, 0, 1, 0]} if i else None, None)
    b = s.finish()
    assert sum(1 for e in b["entities"] if e["obj_class"] == "vehicle") == 3
    xs = [p["footprint"][0] for p in b["scene"]["frames"]]
    assert xs[-1] > xs[0] + 150                       # the map shows the drone moving right
    assert any(e["kind"] == "DRONE" and "right" in e["log_text"] for e in b["events"])


def test_a_cut_starts_new_ground_and_new_identities():
    s = SceneSession("t2", "cut", 512, 288, T0)
    s.process(0, 0.0, [car(100, 100)], None, None)
    s.process(1, 1.0, [car(100, 100)], {"cut": True}, None)
    b = s.finish()
    assert b["scene"]["frames"][1]["segment"] == 1 and b["scene"]["frames"][1]["footprint"][0] > 512
    assert sum(1 for e in b["entities"] if e["obj_class"] == "vehicle") == 2


def test_behaviour_rules_use_drawn_areas_and_video_time():
    areas = [{"name": "Loading bay", "kind": "no_parking", "rect": [0.5, 0.5, 0.5, 0.5]}]
    s = SceneSession("t3", "bay", 512, 288, T0, areas=areas)
    for i in range(26):
        s.process(i, float(i), [car(400, 220), person(20 + 50 * (i % 9), 60)], None, None)   # parked car, runner
    b = s.finish()
    by_rule = {a["rule_id"]: a for a in b["alerts"]}
    assert "V_NO_PARKING" in by_rule and "'Loading bay'" in by_rule["V_NO_PARKING"]["text"]
    assert by_rule["V_NO_PARKING"]["text"].endswith("0:20.")          # minutes:seconds into the video
    assert "V_RUNNING" in by_rule
    assert "V_LOITER" not in by_rule


def test_people_revealed_by_panning_are_not_a_gathering():
    s = SceneSession("t4", "reveal", 512, 288, T0)
    for i in range(12):
        # each frame the drone pans right and new people come into view on the right edge
        dets = [person(480 - 30 * k, 200 + (k % 3) * 20) for k in range(min(i + 1, 12))]
        s.process(i, float(i), dets, {"m": [1, 0, -30, 0, 1, 0]} if i else None, None)
    assert not [a for a in s.finish()["alerts"] if a["rule_id"] == "V_GATHERING"]


def test_people_converging_in_view_are_a_gathering():
    s = SceneSession("t5", "crowd", 512, 288, T0)
    for i in range(10):
        n = 1 if i < 5 else 8
        s.process(i, float(i), [person(200 + 12 * k, 120 + (k % 2) * 22) for k in range(n)], None, None)
    assert [a for a in s.finish()["alerts"] if a["rule_id"] == "V_GATHERING"]


def test_no_alerts_on_quiet_traffic_in_daytime():
    s = SceneSession("t6", "road", 512, 288, T0)
    for i in range(20):
        s.process(i, float(i), [car(20 + 20 * i, 100), car(480 - 18 * i, 160, "red")], None, None)
    b = s.finish()
    assert b["alerts"] == [] and "nothing needed an alert" in b["one_sentence"]


def test_general_logic_covers_falls_bags_animals_and_vision_events():
    s = SceneSession("g", "general", 512, 288, T0)
    for i in range(30):
        raw = [person(20 + 12 * k, 40) for k in range(3)]                                   # people look upright here
        raw += [{"class": "person", "score": .8, "bbox": [200, 150, 20, 9]}] if i >= 5 else []   # someone lying still
        raw += [{"class": "suitcase", "score": .7, "bbox": [400, 60, 10, 10]}]               # left alone
        raw += [{"class": "dog", "score": .8, "bbox": [300 + 4 * i, 220, 12, 8]}]
        raw += [{"class": "bench", "score": .9, "bbox": [10, 200, 30, 10]}]                  # furniture is ignored
        s.process(i, float(i), raw, None, None, quality={"brightness": 120, "contrast": 40})
    s.look(20.0, {"scene": "A car park.", "objects": [{"label": "ladder", "box": None}],
                  "events": [{"type": "smoke", "description": "grey smoke rising", "confidence": 0.8, "box": None},
                             {"type": "fight", "description": "two people pushing", "confidence": 0.3, "box": None}]})
    b = s.finish()
    rules = {a["rule_id"]: a for a in b["alerts"]}
    assert {"V_PERSON_DOWN", "V_UNATTENDED", "V_ANIMAL", "V_VISION"} <= set(rules)
    assert rules["V_VISION"]["severity"] == "HIGH" and "smoke" in rules["V_VISION"]["text"].lower()
    assert "Suitcase" in rules["V_UNATTENDED"]["text"]
    assert not any("fight" in a["text"].lower() for a in b["alerts"])           # 30% sure: logged, not alerted
    assert any(e["kind"] == "VISION" and "fight" in e["log_text"] for e in b["events"])
    assert not any("Bench" in e["label"] for e in b["entities"])


def test_poor_visibility_is_flagged():
    s = SceneSession("v", "night", 512, 288, T0)
    for i in range(6):
        s.process(i, float(i), [], None, None, quality={"brightness": 12, "contrast": 4})
    assert any(a["rule_id"] == "V_LOW_VISIBILITY" for a in s.finish()["alerts"])


def test_vision_output_is_cleaned_to_the_contract():
    from agent.vision import clean
    out = clean({"scene": "x" * 500, "objects": [{"label": "ladder", "box": [100, 200, 400, 300]}, {"nolabel": 1}],
                 "events": [{"type": "Fire", "description": "flames", "confidence": "0.9", "box": [0, 0, 1000, 1000]},
                            {"type": "alien invasion", "confidence": 2}]})
    assert len(out["scene"]) == 240 and len(out["objects"]) == 1
    assert out["objects"][0]["box"] == [0.2, 0.1, 0.1, 0.3]                         # x, y, w, h fractions
    assert out["events"][0]["type"] == "fire" and out["events"][0]["confidence"] == 0.9
    assert out["events"][1]["type"] == "other" and out["events"][1]["confidence"] == 1.0


NIGHT = datetime.fromisoformat("2026-12-10T23:30:00+05:30")


def test_unknown_recording_time_raises_no_after_hours_alert():
    for known, expect in ((True, True), (False, False)):
        s = SceneSession(f"t-clock-{known}", "clip", 512, 288, NIGHT, clock_known=known)
        for i in range(4):
            s.process(i, float(i), [person(100 + 4 * i, 100)], None, None)
        b = s.finish()
        assert any(a["rule_id"] == "V_AFTER_HOURS" for a in b["alerts"]) is expect
        assert b["stats"]["clock_known"] is known


def test_many_exits_are_one_line_and_the_log_says_what_is_in_view():
    s = SceneSession("t-sum", "road", 512, 288, T0)
    for i in range(16):
        # five cars driving right, two people standing; everything vanishes at t = 8
        dets = [car(40 + 12 * i, 40 + 30 * k) for k in range(5)] + [person(300, 200), person(330, 200)] if i < 8 else []
        s.process(i, float(i), dets, None, None)
    b = s.finish()
    exits = [e for e in b["events"] if e["kind"] == "EXITED"]
    assert len(exits) == 1 and exits[0]["log_text"].startswith("5 vehicles and 2 people left the view")
    summary = [e["log_text"] for e in b["events"] if e["kind"] == "SUMMARY"]
    assert summary and "5 vehicles (all moving)" in summary[0] and "2 people (all standing still)" in summary[0]


def test_vision_retries_a_busy_model_then_falls_back(monkeypatch):
    from agent import vision

    class Busy(Exception):
        status_code = 503

    calls = []

    class Fake:
        def __init__(self, model):
            self.name, self.model = "gemini", model

        def chat(self, msgs, **kw):
            calls.append(self.model)
            if self.model == "new-flash":
                raise Busy()
            return type("R", (), {"choices": [type("C", (), {"message": type("M", (), {"content": '{"scene": "A road.", "objects": [], "events": []}'})()})()]})()

    monkeypatch.setattr(vision, "providers", lambda: [Fake("new-flash"), Fake("old-flash")])
    monkeypatch.setattr(vision.time, "sleep", lambda s: None)
    out = vision.look("data:image/jpeg;base64,xx")
    assert calls == ["new-flash", "new-flash", "old-flash"] and out["model"] == "gemini:old-flash" and out["scene"] == "A road."


def obj(name, x, y, w=14, h=14, score=0.5):
    return {"class": name, "score": score, "bbox": [x, y, w, h]}


def test_watch_list_finds_are_tracked_and_alert_on_what_matters():
    s = SceneSession("t-watch", "yard", 512, 288, T0, clock_known=False)
    for i in range(4):
        s.process(i, float(i), [car(300, 200), obj("ladder", 100, 60, 10, 40), obj("gun", 200, 100, 8, 4),
                                obj("ambulance", 400, 60, 30, 16), obj("umbrella", 40, 200), obj("tree", 10, 10, 60, 60)], None, None)
    b = s.finish()
    rules = {a["rule_id"]: a["text"] for a in b["alerts"]}
    assert rules["V_INTRUSION_SIGN"].startswith("Ladder seen at")
    assert "gun" in rules["V_WEAPON"] and rules["V_EMERGENCY"].startswith("Ambulance at")
    labels = {e["label"] for e in b["entities"]}
    assert any(lb.startswith("Umbrella") for lb in labels) and not any("ree" in lb for lb in labels)   # "tree" only absorbs boxes
    assert sum(1 for e in b["entities"] if e["obj_class"] == "vehicle") == 2                            # the car and the ambulance


def test_watch_list_config_matches_the_model():
    import json
    from pathlib import Path
    from agent import watchlist
    meta = Path(__file__).resolve().parent.parent / "web" / "public" / "models" / "yolo-world" / "meta.json"
    if not meta.exists():
        return
    m = json.loads(meta.read_text())
    assert m["names"] == watchlist.names(), "config/watchlist.yaml changed: run python scripts/export_watchlist.py"
    assert set(m["ignore"]) == {n for n, v in watchlist.items().items() if not v["report"]}
    assert "fire" not in m["names"]          # fire and smoke come from the vision model (YOLO-World cannot see them)


def test_vision_rests_a_model_whose_quota_is_used_up(monkeypatch):
    import pytest
    from agent import vision

    class Quota(Exception):
        status_code = 429
        def __init__(self, body):
            super().__init__("rate limited")
            self.body = body

    calls = []

    class Fake:
        def __init__(self, model, body):
            self.name, self.model, self.body, self.last_status, self.last_latency_ms = "gemini", model, body, "unused", None
        def chat(self, msgs, **kw):
            calls.append(self.model)
            raise Quota(self.body)

    fakes = [Fake("big-flash", {"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}),
             Fake("lite-flash", {"error": {"details": [{"retryDelay": "30s"}]}})]
    monkeypatch.setattr(vision, "providers", lambda: fakes)
    monkeypatch.setattr(vision.time, "sleep", lambda s: None)
    vision._cool.clear()
    with pytest.raises(vision.VisionWait) as w:
        vision.look("data:image/jpeg;base64,xx")
    assert calls == ["big-flash", "lite-flash"]               # no retry on a quota error, one try per model
    assert 25 <= w.value.seconds <= 35                         # back when the per-minute one is free again
    with pytest.raises(vision.VisionWait):
        vision.look("data:image/jpeg;base64,xx")
    assert calls == ["big-flash", "lite-flash"]               # resting models are not called again
    st = {s["model"]: s["status"] for s in vision.status()}
    assert "daily" in st["big-flash"] and "per-minute" in st["lite-flash"]
    vision._cool.clear()


def test_openrouter_vision_comes_first_and_falls_back(monkeypatch):
    from agent import vision
    for k, v in {"OPENROUTER_API_KEY": "k", "OPENROUTER_VISION_MODEL": "nvidia/nemotron-3.5-super-vl:free",
                 "GEMINI_API_KEY": "g", "GEMINI_MODEL": "gemini-3.8-flash"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("VISION_ORDER", raising=False)
    ps = vision.providers()
    assert [p.name for p in ps][:2] == ["openrouter", "gemini"]
    assert ps[0].extra_body == {"reasoning": {"enabled": False}}        # no slow reasoning on every look

    class Bad(Exception):
        status_code = 400
    sent = []

    def chat(self, msgs, **kw):
        sent.append(self.extra_body)
        if self.extra_body:
            raise Bad()                                                    # a provider that refuses the extra field
        from types import SimpleNamespace as NS
        return NS(choices=[NS(message=NS(content='{"scene": "A car park.", "objects": [], "events": []}'))])

    monkeypatch.setattr(type(ps[0]), "chat", chat)
    vision._plain.clear()
    out = vision.look("data:image/jpeg;base64,xx")
    assert out["model"] == "openrouter:nvidia/nemotron-3.5-super-vl:free" and sent == [{"reasoning": {"enabled": False}}, None]
    sent.clear()
    vision.look("data:image/jpeg;base64,xx")
    assert sent == [None]                                                  # remembered: asked plainly from then on
    vision._plain.clear()


def test_vehicles_need_half_confidence():
    """Cars and trucks below 50% were often not there: dropped. People keep their own, lower threshold."""
    from agent.video import map_coco
    raw = [{"class": "car", "score": 0.45, "bbox": [0, 0, 10, 10]},
           {"class": "truck", "score": 0.49, "bbox": [20, 0, 10, 10]},
           {"class": "car", "score": 0.55, "bbox": [40, 0, 10, 10]},
           {"class": "person", "score": 0.3, "bbox": [60, 0, 4, 8]},
           {"class": "boat", "score": 0.45, "bbox": [80, 0, 10, 10]}]
    dets = map_coco(raw, "scene", min_score=0.15, objects=True)
    assert sorted((d.obj_class, d.subtype) for d in dets) == [("person", None), ("vehicle", "car")]


def test_vehicle_floor_can_be_set(monkeypatch):
    from agent.video import map_coco
    monkeypatch.setenv("VEHICLE_MIN_SCORE", "0.4")
    dets = map_coco([{"class": "car", "score": 0.45, "bbox": [0, 0, 10, 10]}], "scene", min_score=0.15, objects=True)
    assert len(dets) == 1
