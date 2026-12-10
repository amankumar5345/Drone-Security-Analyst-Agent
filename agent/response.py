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
    # real footage (scene mode)
    "V_RESTRICTED": {"action": "TRACK", "alt_m": 35, "spotlight": True, "record": True, "siren": True,
                     "say": "Track the person in {zone} from 35 m, spotlight and siren on."},
    "V_LOITER": {"action": "HOLD", "alt_m": 30, "record": True, "say": "Hold over {zone} and keep the person in frame."},
    "V_NO_PARKING": {"action": "CAPTURE", "alt_m": 25, "record": True, "say": "Capture the stopped vehicle in {zone} from 25 m."},
    "V_RUNNING": {"action": "TRACK", "alt_m": 40, "record": True, "say": "Follow the runner from 40 m and keep recording."},
    "V_GATHERING": {"action": "WIDEN_VIEW", "alt_m": 60, "record": True, "say": "Climb to 60 m to keep the whole group around {zone} in view."},
    "V_AFTER_HOURS": {"action": "CAPTURE", "alt_m": 30, "spotlight": True, "record": True,
                      "say": "Light {zone} and capture a clear frame from 30 m."},
    "V_WATCH_AREA": {"action": "CAPTURE", "alt_m": 30, "record": True, "say": "Capture a frame of {zone} for review."},
    "V_PERSON_DOWN": {"action": "HOLD", "alt_m": 20, "spotlight": True, "record": True,
                      "say": "Drop to 20 m over {zone}, light the person and keep recording; prepare to call for help."},
    "V_UNATTENDED": {"action": "HOLD", "alt_m": 25, "record": True, "say": "Hold over {zone} and keep the object in frame."},
    "V_WEAPON": {"action": "TRACK", "alt_m": 45, "record": True, "say": "Track from a safe 45 m and keep the person in frame."},
    "V_ANIMAL": {"action": "TRACK", "alt_m": 40, "record": True, "say": "Follow the animal from 40 m."},
    "V_VEHICLE_STOPPED": {"action": "CAPTURE", "alt_m": 30, "record": True, "say": "Capture the stopped vehicle in {zone}."},
    "V_SCATTER": {"action": "WIDEN_VIEW", "alt_m": 70, "record": True, "say": "Climb to 70 m to see what people are running from."},
    "V_CROWD_SIZE": {"action": "WIDEN_VIEW", "alt_m": 60, "record": True, "say": "Climb to 60 m and keep the whole crowd in view."},
    "V_LOW_VISIBILITY": {"action": "HOLD", "alt_m": 25, "spotlight": True, "say": "Lower to 25 m and switch the spotlight on."},
    "V_VISION": {"action": "HOLD", "alt_m": 30, "record": True, "say": "Hold position and record; confirm what the vision model reported."},
    "V_INTRUSION_SIGN": {"action": "HOLD", "alt_m": 30, "record": True, "say": "Hold over {zone} and record; look for someone using it."},
    "V_HAZARD": {"action": "HOLD", "alt_m": 35, "record": True, "say": "Hold over {zone} and record the hazard for the report."},
    "V_EMERGENCY": {"action": "HOLD", "alt_m": 50, "record": True, "say": "Climb to 50 m and keep clear of the emergency services."},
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
