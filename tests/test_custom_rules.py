"""Rules in plain English and what-if testing (agent/custom_rules.py)."""
import pytest

from agent import custom_rules as cr


@pytest.mark.parametrize("text,expect", [
    ("alert me if anyone is near the shed after 9 pm", {"obj_class": "person", "zones": ["shed"], "window": {"from": "21:00", "to": "06:00"}}),
    ("tell me when a red truck comes back", {"obj_class": "vehicle", "colors": ["red"], "subtypes": ["truck"], "visit_count_gte": 2}),
    ("someone standing at the main gate for more than 5 minutes at night, urgent",
     {"zones": ["main_gate"], "dwell_min": 5.0, "window": "after_hours", "severity": "CRITICAL"}),
    ("an unknown car parked in visitor parking between 10 pm and 6 am",
     {"exclude_known": True, "zones": ["parking"], "window": {"from": "22:00", "to": "06:00"}}),
    ("a person climbing the fence", {"actions": ["climbing"], "zones": ["perimeter_fence"]}),
])
def test_common_phrasings_become_checked_rules(text, expect):
    rule = cr.draft(text, use_llm=False)["rule"]
    for k, v in expect.items():
        assert rule[k] == v, (k, rule)
    assert rule["id"].startswith("USR_")


@pytest.mark.parametrize("bad,why", [
    ({"obj_class": "dragon", "zones": ["shed"]}, "Say what to watch for"),
    ({"obj_class": "person", "zones": ["moon"]}, "Unknown zone"),
    ({"obj_class": "person"}, "every sighting"),
    ({"obj_class": "person", "zones": ["shed"], "window": {"from": "25:00", "to": "06:00"}}, "Times"),
    ({"obj_class": "person", "zones": ["shed"], "actions": ["teleporting"]}, "Unknown action"),
    ({"obj_class": "person", "zones": ["shed"], "exec": "rm -rf"}, "Unknown setting"),
])
def test_drafts_outside_the_schema_are_refused(bad, why):
    with pytest.raises(cr.RuleError, match=why):
        cr.validate(bad)


def test_what_if_a_new_rule_shows_the_alerts_it_would_add():
    rule = cr.draft("alert me if anyone is near the shed after 9 pm", use_llm=False)["rule"]
    r = cr.backtest({"add": [rule]})
    assert r["scenarios"] == 13 and r["added"] >= 1 and r["removed"] == 0
    assert any(row["scenario"] == "04_intrusion" for row in r["changes"])
    assert r["after"]["recall"] == r["before"]["recall"]           # nothing expected was lost


def test_what_if_a_stricter_threshold_loses_real_alerts():
    r = cr.backtest({"change": {"SEC_LOITER": {"dwell_min": 10}}})
    assert r["after"]["recall"] < r["before"]["recall"] and r["removed"] >= 1
    assert all(a["expected"] for row in r["changes"] for a in row["removed"])


def test_custom_rule_round_trip_through_the_api(client):
    import json as _json
    d = client.post("/api/rules/draft", json={"text": "alert me if anyone is near the shed after 9 pm"}).json()
    assert d["drafted_by"] == "built-in parser" and "shed" in d["sentence"]
    assert client.post("/api/rules/test", json={"add": [d["rule"]]}).json()["added"] >= 1
    on = client.post("/api/rules/custom", json=d["rule"]).json()
    assert any(x["id"] == on["id"] for x in client.get("/api/rules").json()["custom"])
    alerts = []
    with client.stream("GET", "/api/stream/04_intrusion?interval=0.15") as r:
        cur = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                cur = line[7:]
            elif line.startswith("data: ") and cur == "frame":
                alerts += _json.loads(line[6:])["alerts"]
    assert any(a["rule_id"] == on["id"] for a in alerts)            # the live agent now uses it
    assert client.delete(f"/api/rules/custom/{on['id']}").status_code == 200
    assert client.post("/api/rules/draft", json={"text": "hello there friend"}).status_code == 422
