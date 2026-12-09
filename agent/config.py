"""Loads the property profile and rules, and holds small time helpers."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, time
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT / "config"


@dataclass
class Property:
    raw: dict
    zones: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.raw["name"]

    def zone_label(self, zone: str | None) -> str:
        if not zone:
            return "unknown area"
        return self.zones.get(zone, {}).get("label", zone.replace("_", " "))

    def is_restricted(self, zone: str | None) -> bool:
        return bool(zone and self.zones.get(zone, {}).get("restricted"))

    def window(self, name: str) -> tuple[time, time]:
        a, b = self.raw[name]
        return _t(a), _t(b)

    def in_window(self, ts: datetime, name: str) -> bool:
        if name in (None, "any"):
            return True
        start, end = self.window(name)
        t = ts.time()
        if start <= end:
            return start <= t < end
        return t >= start or t < end      # wraps midnight

    def known_label(self, sig: dict) -> str | None:
        for item in self.raw.get("allowlist", []):
            ok = True
            for k in ("obj_class", "subtype", "color", "make", "model"):
                want = item.get(k)
                have = sig.get(k)
                if want and have and str(want).lower() != str(have).lower():
                    ok = False
                    break
                if want and not have and k in ("make", "color"):
                    ok = False
                    break
            if ok and item.get("obj_class") == sig.get("obj_class"):
                return item.get("label")
        return None

    def in_geofence(self, lat: float | None, lon: float | None) -> bool:
        if lat is None or lon is None:
            return True
        g = self.raw["geofence"]
        return g["lat"][0] <= lat <= g["lat"][1] and g["lon"][0] <= lon <= g["lon"][1]


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


@lru_cache
def load_property() -> Property:
    raw = yaml.safe_load((CONFIG_DIR / "property.yaml").read_text())
    return Property(raw=raw, zones=raw["zones"])


@lru_cache
def load_rules() -> dict:
    return yaml.safe_load((CONFIG_DIR / "rules.yaml").read_text())


def parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts)


def hhmm(ts: str | datetime) -> str:
    d = parse_ts(ts) if isinstance(ts, str) else ts
    return d.strftime("%H:%M")


def env(key: str, default: str | None = None) -> str | None:
    v = os.getenv(key)
    return v if v not in (None, "") else default
