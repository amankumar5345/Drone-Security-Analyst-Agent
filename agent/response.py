"""Drone responses: each alert becomes a structured command the dock could send to the drone.

The command is deterministic (one per rule), so it is testable and safe; the analyst's text
recommendation explains it to people. Commands are simulated here; a real integration would
hand them to the dock's mission API.
"""
from __future__ import annotations

RESPONSES = {
    "SEC_LOITER": {"action": "HOLD", "alt_m": 30, "spotlight": True, "record": True,
                   "say": "Hold over {zone} at 30 m with the spotlight on and keep recording."},
    "SEC_RESTRICTED": {"action": "TRACK", "alt_m": 35, "spotlight": True, "record": True, "siren": True,
                       "say": "Track the person from 35 m, spotlight and siren on."},
    "SEC_CLIMB": {"action": "TRACK", "alt_m": 30, "spotlight": True, "record": True, "siren": True,
                  "say": "Track the climber from 30 m and record continuously."},
    "SEC_REPEAT_VEHICLE": {"action": "CAPTURE", "alt_m": 25, "record": True,
                           "say": "Orbit the vehicle at 25 m to capture a clear frame for the owner."},
    "SEC_AFTERHOURS_VEHICLE": {"action": "CAPTURE", "alt_m": 25, "spotlight": True, "record": True,
                               "say": "Light the vehicle and capture a clear frame from 25 m."},
    "SEC_UNATTENDED": {"action": "INSPECT", "alt_m": 20, "say": "Inspect {zone} on the next patrol pass."},
    "SAF_FIRE": {"action": "HOLD_UPWIND", "alt_m": 60, "record": True,
                 "say": "Hold upwind of {zone} at 60 m and stream video to the fire service."},
    "SAF_BATTERY_LOW": {"action": "RETURN_AFTER_PASS", "target": "dock", "say": "Finish this pass, then return to the dock."},
    "SAF_BATTERY_CRITICAL": {"action": "RETURN_TO_DOCK", "target": "dock", "say": "Return to the dock now."},
    "SAF_TELEMETRY_GAP": {"action": "FAILSAFE_RETURN", "target": "dock",
                          "say": "If the link is not back in 60 s, return to the dock automatically."},
    "SAF_GEOFENCE": {"action": "RETURN_INSIDE", "target": "driveway", "alt_m": 40,
                     "say": "Fly back inside the boundary to the driveway at 40 m."},
    "SAF_ALTITUDE": {"action": "SET_ALTITUDE", "alt_m": 40, "say": "Return to the 40 m patrol altitude."},
}


def command_for(rule_id: str, zone: str | None, zone_label: str) -> dict | None:
    spec = RESPONSES.get(rule_id)
    if not spec:
        return None
    target = spec.get("target", zone)
    return {
        "action": spec["action"], "target_zone": target, "alt_m": spec.get("alt_m"),
        "spotlight": bool(spec.get("spotlight")), "siren": bool(spec.get("siren")), "record": bool(spec.get("record")),
        "text": spec["say"].format(zone=zone_label.lower()),
    }
