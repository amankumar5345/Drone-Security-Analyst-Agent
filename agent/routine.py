"""Learned routine: how often each kind of object is seen in each zone at each hour.

The baseline is learned from patrol history (here, four simulated weeks; see
scripts/learn_routine.py). At run time the agent asks one question when something appears:
"on how many past days was a <class> seen in <zone> around this hour?" If the answer is rare,
it records an insight. Insights are not alerts: rules decide alerts, the routine adds context
("a person by the shed at 02:00 has happened on 0 of 28 nights"), and the metrics stay unchanged.
"""
from __future__ import annotations

import json
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from agent.config import CONFIG_DIR

BASELINE = CONFIG_DIR / "routine_baseline.json"
CLASSES = ("person", "vehicle", "animal")
RARE = 0.1          # seen on fewer than 10% of past days, in this hour or the next/previous one


@lru_cache
def load(path: str | None = None) -> dict | None:
    p = Path(path) if path else BASELINE
    return json.loads(p.read_text()) if p.exists() else None


def days_seen(base: dict, zone: str, obj_class: str, hour: int) -> int:
    """Days on which this class was seen in this zone within one hour of `hour`."""
    seen = set()
    for h in (hour - 1, hour, hour + 1):
        seen |= set(base["days_by_key"].get(f"{zone}|{obj_class}|{h % 24}", []))
    return len(seen)


def check(zone: str | None, obj_class: str, ts: datetime, base: dict | None = None) -> dict | None:
    base = base if base is not None else load()
    if not base or not zone or obj_class not in CLASSES:
        return None
    n, total = days_seen(base, zone, obj_class, ts.hour), base["days"]
    if n / total >= RARE:
        return None
    return {"days_seen": n, "days": total, "hour": ts.hour, "zone": zone, "obj_class": obj_class}
