"""Simulate four weeks of patrol history from config/routine.yaml and learn the routine from it.

The output, config/routine_baseline.json, records for each zone, object type and hour the days
on which that combination was seen. The agent only ever reads the learned file.

    python scripts/learn_routine.py            # writes config/routine_baseline.json
    python scripts/learn_routine.py --show     # also prints the busiest and quietest slots
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.config import CONFIG_DIR  # noqa: E402


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def simulate(cfg: dict) -> list[dict]:
    """Patrol sightings for every simulated day: (day, minute, zone, class)."""
    rnd = random.Random(cfg.get("seed", 0))
    out = []
    for day in range(cfg["days"]):
        weekday = day % 7
        for act in cfg["activities"]:
            if "weekdays" in act and weekday not in act["weekdays"]:
                continue
            if rnd.random() > act["prob"]:
                continue
            lo, hi = minutes(act["window"][0]), minutes(act["window"][1])
            times = act.get("times", [1, 1])
            for _ in range(rnd.randint(times[0], times[1])):
                t = rnd.randint(lo, hi)
                classes = act["obj_class"] if isinstance(act["obj_class"], list) else [act["obj_class"]]
                # an activity is seen in one or two of its zones, a few minutes apart
                for k, zone in enumerate(rnd.sample(act["zones"], min(len(act["zones"]), rnd.randint(1, 2)))):
                    for c in classes:
                        out.append({"day": day, "minute": min(t + 4 * k, 1439), "zone": zone, "obj_class": c,
                                    "activity": act["name"]})
    return out


def learn(sightings: list[dict], days: int) -> dict:
    by_key: dict[str, set] = defaultdict(set)
    for s in sightings:
        by_key[f"{s['zone']}|{s['obj_class']}|{s['minute'] // 60}"].add(s["day"])
    return {"days": days, "sightings": len(sightings), "source": "simulated from config/routine.yaml",
            "days_by_key": {k: sorted(v) for k, v in sorted(by_key.items())}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    cfg = yaml.safe_load((CONFIG_DIR / "routine.yaml").read_text())
    base = learn(simulate(cfg), cfg["days"])
    (CONFIG_DIR / "routine_baseline.json").write_text(json.dumps(base, indent=0))
    print(f"learned {len(base['days_by_key'])} zone/type/hour slots from {base['sightings']} sightings over {cfg['days']} days")
    if a.show:
        rank = sorted(base["days_by_key"].items(), key=lambda kv: -len(kv[1]))
        for k, v in rank[:12]:
            print(f"  {k:32s} {len(v)}/{cfg['days']} days")


if __name__ == "__main__":
    main()
