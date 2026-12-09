"""Drone telemetry monitor: turns the telemetry stream into safety events."""
from __future__ import annotations

from datetime import datetime

from agent.config import Property, hhmm
from agent.schemas import Telemetry


class TelemetryMonitor:
    def __init__(self, prop: Property):
        self.prop = prop
        self.interval = prop.raw.get("telemetry_interval_s", 60)
        self.band = prop.raw.get("altitude_band_m", [20, 120])
        self.last_ok: datetime | None = None
        self.gap_open = False
        self.flags: set[str] = set()
        self.last: Telemetry | None = None

    def observe(self, ts: datetime, tel: Telemetry | None) -> list[dict]:
        ev: list[dict] = []
        if tel is None:
            if self.last_ok and not self.gap_open:
                gap = (ts - self.last_ok).total_seconds()
                if gap > 2 * self.interval:
                    self.gap_open = True
                    ev.append({"kind": "TELEMETRY_GAP", "ts": ts, "data": {"gap_s": int(gap)},
                               "log": f"Telemetry lost for {int(gap)}s, {hhmm(ts)}."})
            return ev
        # Frames in a scenario may be sampled sparsely, so a gap is only "missing telemetry"
        # inside frames, never the time between two frames that both carry telemetry.
        if self.gap_open:
            ev.append({"kind": "TELEMETRY_RESTORED", "ts": ts, "data": {},
                       "log": f"Telemetry restored, {hhmm(ts)}."})
            self.gap_open = False
        self.last_ok = ts
        self.last = tel

        b = tel.battery_pct
        if b is not None:
            if b < 15 and "batt_crit" not in self.flags:
                self.flags |= {"batt_crit", "batt_low"}
                ev.append({"kind": "BATTERY_CRITICAL", "ts": ts, "data": {"battery": round(b)},
                           "log": f"Drone battery critical at {round(b)}%, {hhmm(ts)}."})
            elif b < 25 and "batt_low" not in self.flags:
                self.flags.add("batt_low")
                ev.append({"kind": "BATTERY_LOW", "ts": ts, "data": {"battery": round(b)},
                           "log": f"Drone battery low at {round(b)}%, {hhmm(ts)}."})
            elif b >= 40:
                self.flags -= {"batt_low", "batt_crit"}

        inside = self.prop.in_geofence(tel.lat, tel.lon)
        if not inside and "fence" not in self.flags:
            self.flags.add("fence")
            ev.append({"kind": "GEOFENCE_BREACH", "ts": ts, "data": {"lat": tel.lat, "lon": tel.lon},
                       "log": f"Drone left the geofence ({tel.lat:.5f}, {tel.lon:.5f}), {hhmm(ts)}."})
        elif inside:
            self.flags.discard("fence")

        if tel.alt_m is not None and tel.drone_state in ("PATROL", "HOVER"):
            out = not (self.band[0] <= tel.alt_m <= self.band[1])
            if out and "alt" not in self.flags:
                self.flags.add("alt")
                ev.append({"kind": "ALTITUDE_OUT_OF_BAND", "ts": ts, "data": {"alt_m": round(tel.alt_m)},
                           "log": f"Drone altitude {round(tel.alt_m)} m is outside the patrol band, {hhmm(ts)}."})
            elif not out:
                self.flags.discard("alt")
        return ev
