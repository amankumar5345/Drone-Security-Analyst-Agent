"""Evaluation harness: compares agent outputs with hand-written ground truth.

Metrics: alert precision / recall / F1, false alerts per hour of footage, detection
latency (minutes from the labelled moment to the alert) and entity visit-count accuracy.
"""
from __future__ import annotations

from agent.config import parse_ts


def _minutes_apart(alert_ts: str, gt_hhmm: str) -> float:
    d = parse_ts(alert_ts)
    h, m = (int(x) for x in gt_hhmm.split(":"))
    a = d.hour * 60 + d.minute
    b = h * 60 + m
    diff = (a - b) % 1440
    return diff if diff <= 720 else diff - 1440


def score_run(result: dict, gt: dict) -> dict:
    alerts = result["alerts"]
    expected = gt.get("alerts", []) or []
    matched_alerts: set[str] = set()
    tp, latencies, misses = 0, [], []
    for g in expected:
        tol = g.get("tolerance_min", 2)
        best = None
        for a in alerts:
            if a["alert_id"] in matched_alerts or a["rule_id"] != g["rule"]:
                continue
            if g.get("zone") and a.get("zone") != g["zone"]:
                continue
            delta = _minutes_apart(a["first_ts"], g["at"])
            if abs(delta) <= tol and (best is None or abs(delta) < abs(best[1])):
                best = (a, delta)
        if best:
            tp += 1
            matched_alerts.add(best[0]["alert_id"])
            latencies.append(max(0.0, best[1]))
        else:
            misses.append(g)
    fp_alerts = [a for a in alerts if a["alert_id"] not in matched_alerts]
    ents = result.get("entities", [])
    ent_checks = []
    for e in gt.get("entities", []) or []:
        cands = [x for x in ents if e["match"].lower() in x["label"].lower()]
        got = max((x["visit_count"] for x in cands), default=0)
        ent_checks.append({"match": e["match"], "expected": e["visits"], "got": got, "ok": got == e["visits"]})
    start, end = parse_ts(result["stats"]["start"]), parse_ts(result["stats"]["end"])
    hours = max((end - start).total_seconds() / 3600, 1 / 60)
    return {"tp": tp, "fp": len(fp_alerts), "fn": len(misses), "alerts": len(alerts), "hours": round(hours, 3),
            "latencies": latencies, "entity_checks": ent_checks,
            "false_alerts": [{"rule": a["rule_id"], "text": a["text"]} for a in fp_alerts][:8],
            "missed": misses}


def aggregate(per_scenario: dict[str, dict]) -> dict:
    tp = sum(s["tp"] for s in per_scenario.values())
    fp = sum(s["fp"] for s in per_scenario.values())
    fn = sum(s["fn"] for s in per_scenario.values())
    hours = sum(s["hours"] for s in per_scenario.values())
    lats = [x for s in per_scenario.values() for x in s["latencies"]]
    checks = [c for s in per_scenario.values() for c in s["entity_checks"]]
    p = tp / (tp + fp) if tp + fp else 1.0
    r = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f1, 3), "tp": tp, "fp": fp, "fn": fn,
            "false_alerts_per_hour": round(fp / hours, 2) if hours else 0,
            "mean_latency_min": round(sum(lats) / len(lats), 2) if lats else None,
            "visit_accuracy": round(sum(c["ok"] for c in checks) / len(checks), 3) if checks else None,
            "alerts_total": sum(s["alerts"] for s in per_scenario.values()), "footage_hours": round(hours, 2)}
