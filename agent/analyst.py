"""Analyst: explains alerts and recommends an action.

Guard-rails: it runs only on new or escalated alerts (not per frame), can raise severity by
at most one level, can never lower it, and falls back to a deterministic, fact-based
template when no LLM is available or the output fails validation.
"""
from __future__ import annotations

import json
import logging

from agent.cache import JsonlCache
from agent.config import CONFIG_DIR, Property, hhmm
from agent.providers import AllProvidersFailed, get_chain
from agent.schemas import SEVERITY_ORDER, Alert

log = logging.getLogger("vigil.analyst")
PROMPT_VERSION = "a1"


def template_rationale(alert: Alert, facts: dict, prop: Property, present_count: int) -> str:
    parts = []
    t = facts.get("hhmm")
    if alert.category == "safety":
        if "battery" in facts and facts["battery"] != "?":
            parts.append(f"Battery read {facts['battery']}% at {t}; below this level the drone cannot finish a full patrol loop.")
        if "gap_s" in facts and facts["gap_s"] != "?":
            parts.append(f"No telemetry for {facts['gap_s']}s, so the drone's position and health are unknown.")
        if "alt_m" in facts and facts["alt_m"] != "?":
            parts.append(f"Altitude {facts['alt_m']} m is outside the safe 20–120 m patrol band.")
        if alert.rule_id == "SAF_GEOFENCE":
            parts.append("The drone's GPS position is outside the property boundary it is cleared to fly in.")
        if alert.rule_id == "SAF_FIRE":
            parts.append(f"{facts.get('entity_label', 'Smoke/fire')} was described near {facts.get('zone')} at {t}.")
    else:
        subj = facts.get("entity_label", "The subject")
        if facts.get("after_hours"):
            parts.append(f"{subj} was seen at {facts.get('zone')} at {t}, inside the after-hours window ({prop.raw['after_hours'][0]}–{prop.raw['after_hours'][1]}).")
        else:
            parts.append(f"{subj} was seen at {facts.get('zone')} at {t}.")
        if facts.get("dwell_min", 0) >= 2:
            parts.append(f"They have stayed in the same spot for {int(facts['dwell_min'])} min (since {facts.get('since')}).")
        if facts.get("visits", 1) >= 2 and facts.get("obj_class") == "vehicle":
            parts.append(f"This is visit {facts['visits']} today (arrivals at {', '.join(facts.get('visit_times', []))}) and the vehicle is not registered.")
        if facts.get("action") == "climbing":
            parts.append("Climbing a boundary is a strong sign of attempted entry.")
        if facts.get("restricted"):
            parts.append(f"{facts.get('zone', '').capitalize()} is a restricted area at night.")
        if present_count > 1:
            parts.append(f"{present_count} tracked objects are on site right now.")
        if facts.get("confidence", 1) < 0.6:
            parts.append("Perception confidence is low, so confirm visually.")
    return " ".join(parts[:3])


class Analyst:
    def __init__(self, prop: Property, use_llm: bool = False):
        self.prop = prop
        self.use_llm = use_llm
        self.cache = JsonlCache("analyst")
        self.llm_calls = 0

    def enrich(self, alert: Alert, facts: dict, recent_events: list[str], present_count: int) -> Alert:
        rule_severity = alert.severity
        alert.rationale = template_rationale(alert, facts, self.prop, present_count)
        alert.enriched_by = "template"
        if not self.use_llm:
            return alert
        context = {"alert": {"rule": alert.rule_id, "severity": alert.severity, "text": alert.text,
                             "category": alert.category},
                   "facts": {k: v for k, v in facts.items() if k not in ("obj_class",)},
                   "recent_events": recent_events[-10:],
                   "property": {"after_hours": self.prop.raw["after_hours"],
                                "restricted_zones": [k for k, v in self.prop.zones.items() if v.get("restricted")]}}
        user = json.dumps(context, default=str)
        key = JsonlCache.key("analyst", PROMPT_VERSION, user)
        data = self.cache.get(key)
        chain = get_chain()
        if data is None and chain.available:
            try:
                self.llm_calls += 1
                data, _ = chain.complete_json((CONFIG_DIR / "prompts" / "analyst.md").read_text(), user)
                self.cache.put(key, data)
            except (AllProvidersFailed, ValueError) as e:
                log.warning("analyst LLM failed, template kept: %s", e)
                return alert
        if not isinstance(data, dict):
            return alert
        rationale, rec = data.get("rationale"), data.get("recommendation")
        if not rationale or not rec or len(rec) > 240:
            return alert
        alert.rationale = str(rationale)[:400]
        alert.recommendation = str(rec)
        alert.enriched_by = "llm"
        if data.get("severity") == "raise" and rule_severity != "CRITICAL":
            alert.severity = SEVERITY_ORDER[SEVERITY_ORDER.index(rule_severity) + 1]
        return alert
