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
