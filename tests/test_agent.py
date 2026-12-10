"""Behaviour tests for the agent. Run: pytest -q"""
from __future__ import annotations

from pathlib import Path

import pytest

from agent import index
from agent.config import load_property
from agent.perception.regex import perceive
from agent.pipeline import AgentSession, load_scenario, run_scenario, scenario_frames
from agent.schemas import FrameInput, Telemetry

ROOT = Path(__file__).resolve().parent.parent
SC = ROOT / "scenarios"


def run(name, **kw):
    return run_scenario(load_scenario(SC / f"{name}.yaml"), **kw)


# ---------- perception ----------

def test_brief_example_frame_is_parsed():
    d = perceive("Frame 1: blue truck at gate")[0]
    assert (d.obj_class, d.subtype, d.color, d.zone) == ("vehicle", "truck", "blue", "main_gate")


def test_make_and_model_are_extracted():
    d = perceive("Blue Ford F150 pickup entering through main gate")[0]
    assert (d.make, d.model, d.action) == ("Ford", "F150", "entering")


def test_typos_are_corrected_with_lower_confidence():
    d = perceive("prson near gat")[0]
    assert d.obj_class == "person" and d.zone == "main_gate" and d.confidence < 0.7


def test_empty_scene_has_no_detections():
    assert perceive("No activity on the driveway") == []


def test_main_is_not_misread_as_man():
    assert [d.obj_class for d in perceive("Delivery van at main gate")] == ["vehicle"]


# ---------- logging + memory ----------

def test_truck_logged_correctly():
    s = AgentSession("t1", "adhoc")
    s.process(FrameInput(seq=1, ts="2026-12-08T12:00:00+05:30", description="Blue Ford F150 parked at garage",
                         telemetry=Telemetry(zone="garage", alt_m=40, battery_pct=90)))
    assert s.event_log[0]["log_text"] == "Blue Ford F150 spotted at garage, 12:00."


def test_blue_f150_entered_twice_is_one_entity_two_visits():
    r = run("02_repeat_visitor")
    f150 = [e for e in r["entities"] if "F150" in e["label"]]
    assert len(f150) == 1 and f150[0]["visit_count"] == 2


def test_parked_car_out_of_view_is_not_a_new_visit():
    r = run("01_normal_day")
    innova = next(e for e in r["entities"] if "Innova" in e["label"])
    assert innova["visit_count"] == 2 and innova["known"]


def test_leaving_a_shed_is_a_move_not_an_exit():
    r = run("04_intrusion")
    assert sum(1 for e in r["entities"] if e["obj_class"] == "person") == 2


# ---------- alerts ----------

def test_alert_raised_at_midnight():
    r = run("03_night_loiter")
    a = r["alerts"][0]
    assert a["rule_id"] == "SEC_LOITER" and a["zone"] == "main_gate"
    assert a["text"].startswith("Person loitering at main gate") and "00:01" in a["text"]


def test_loitering_is_deduplicated_and_escalated():
    r = run("03_night_loiter")
    assert len(r["alerts"]) == 1
    assert r["alerts"][0]["count"] >= 4 and r["alerts"][0]["status"] == "ESCALATED"


def test_same_person_at_noon_raises_no_alert():
    s = AgentSession("t2", "adhoc")
    for i in range(6):
        s.process(FrameInput(seq=i + 1, ts=f"2026-12-08T12:0{i}:00+05:30",
                             description="Person in dark hoodie standing near main gate",
                             telemetry=Telemetry(zone="main_gate", alt_m=40, battery_pct=90)))
    assert s.alerts.alerts == []


def test_normal_day_is_quiet_and_registered_cars_are_suppressed():
    r = run("01_normal_day")
    assert r["alerts"] == []
    assert any("registered" in x["reason"] for x in r["stats"]["suppressed"])


def test_fire_is_critical_and_one_alert():
    r = run("06_fire")
    assert [(a["rule_id"], a["severity"]) for a in r["alerts"]] == [("SAF_FIRE", "CRITICAL")]


def test_drone_safety_alerts():
    r = run("05_drone_safety")
    rules = [a["rule_id"] for a in r["alerts"]]
    assert rules == ["SAF_BATTERY_LOW", "SAF_TELEMETRY_GAP", "SAF_BATTERY_CRITICAL", "SAF_GEOFENCE", "SAF_ALTITUDE"]


def test_every_alert_has_evidence_rationale_and_recommendation():
    for name in ("03_night_loiter", "04_intrusion", "05_drone_safety"):
        for a in run(name)["alerts"]:
            assert a["evidence_frame_ids"] and a["rationale"] and a["recommendation"]


def test_baseline_without_memory_misses_loitering():
    r = run("03_night_loiter", mode="baseline")
    assert not any(a["rule_id"] == "SEC_LOITER" for a in r["alerts"])


@pytest.mark.parametrize("path", sorted(SC.glob("[01]*.yaml")), ids=lambda p: p.stem)
def test_dev_scenarios_match_ground_truth(path):
    from agent.evaluate import score_run
    sc = load_scenario(path)
    s = score_run(run_scenario(sc), sc["ground_truth"])
    assert s["fn"] == 0 and s["fp"] == 0, (s["missed"], s["false_alerts"])
    assert all(c["ok"] for c in s["entity_checks"])


# ---------- index ----------

@pytest.fixture()
def db(tmp_path):
    conn = index.init_db(tmp_path / "t.sqlite")
    for name in ("02_repeat_visitor", "03_night_loiter"):
        run(name, conn=conn, run_id=name)
    return conn


def test_index_query_by_object(db):
    res = index.query_frames(db, "02_repeat_visitor", object="truck")
    assert res["total"] >= 4
    assert all(any(d["subtype"] == "truck" for d in f["detections"]) for f in res["frames"])


def test_index_query_by_time_wraps_midnight(db):
    res = index.query_frames(db, "03_night_loiter", from_ts="23:58", to_ts="00:02")
    assert [f["ts"][11:16] for f in res["frames"]] == ["23:58", "23:59", "00:00", "00:01", "00:02"]


def test_index_full_text(db):
    assert index.query_frames(db, "03_night_loiter", q="hoodie")["total"] >= 8


def test_index_entity_search(db):
    ents = index.list_entities(db, "02_repeat_visitor", text="blue f150")
    assert len(ents) == 1 and len(ents[0]["visits"]) == 2


def test_scenario_timestamps_roll_over_midnight():
    frames = scenario_frames(load_scenario(SC / "03_night_loiter.yaml"))
    assert frames[0].ts.startswith("2026-12-08T23:55") and frames[-1].ts.startswith("2026-12-09T00:09")


def test_property_after_hours_window():
    from datetime import datetime
    p = load_property()
    assert p.in_window(datetime(2026, 1, 1, 0, 1), "after_hours")
    assert not p.in_window(datetime(2026, 1, 1, 12, 0), "after_hours")


def test_courier_with_delivery_van_on_site_is_not_loitering():
    r = run("11_heldout_night_delivery")
    assert not any(a["rule_id"] == "SEC_LOITER" for a in r["alerts"])
    assert any("delivery van" in s["reason"] for s in r["stats"]["suppressed"])


def test_courier_without_a_van_still_raises_loitering():
    r = run("10_heldout_fake_courier")
    assert [a["rule_id"] for a in r["alerts"]] == ["SEC_LOITER"]


def test_two_blue_cars_of_different_makes_are_not_merged():
    r = run("13_heldout_two_blue_cars")
    assert r["alerts"] == [] and sum(e["obj_class"] == "vehicle" for e in r["entities"]) == 2


def test_routine_is_learned_deterministically_and_flags_only_rare_sightings():
    import json as _json
    import subprocess
    import sys
    from datetime import datetime

    from agent import routine
    from agent.config import CONFIG_DIR
    before = (CONFIG_DIR / "routine_baseline.json").read_text()
    subprocess.run([sys.executable, "scripts/learn_routine.py"], check=True, capture_output=True)
    assert (CONFIG_DIR / "routine_baseline.json").read_text() == before
    base = _json.loads(before)
    noon = datetime.fromisoformat("2026-12-10T12:10:00+05:30")
    night = datetime.fromisoformat("2026-12-10T02:10:00+05:30")
    assert routine.check("front_door", "person", noon, base) is None
    hit = routine.check("backyard", "person", night, base)
    assert hit and hit["days_seen"] == 0 and hit["days"] == 28
    assert routine.check("backyard", "fire", night, base) is None   # hazards are the rules' job


def test_routine_insights_do_not_change_alerts():
    from agent.pipeline import load_scenario, run_scenario
    normal = run_scenario(load_scenario("scenarios/01_normal_day.yaml"))
    assert not [e for e in normal["events"] if e["kind"] == "UNUSUAL"]
    intr = run_scenario(load_scenario("scenarios/04_intrusion.yaml"))
    assert [e for e in intr["events"] if e["kind"] == "UNUSUAL"]
    base = run_scenario(load_scenario("scenarios/04_intrusion.yaml"), mode="baseline")
    assert not [e for e in base["events"] if e["kind"] == "UNUSUAL"]


def test_how_many_questions_count_the_right_thing():
    # "how many" used to match the person word "man"
    from agent import index
    from agent.qa.fallback import answer
    conn = index.init_db(":memory:")
    run("02_repeat_visitor", conn=conn)
    rid = conn.execute("SELECT run_id FROM runs").fetchone()[0]
    assert answer(conn, rid, "How many trucks?")["answer"].startswith("Across") and "1 truck: Blue Ford F150" in answer(conn, rid, "How many trucks?")["answer"]
    assert "2 people" in answer(conn, rid, "how many people were seen?")["answer"]
    assert answer(conn, rid, "How many people came to the gate?")["answer"] == "No frame in this run shows anyone at the main gate."
