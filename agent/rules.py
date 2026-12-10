"""Deterministic rules engine.

Rules live in config/rules.yaml. Each rule is a set of conditions over an observation
(a tracked object in a frame, with memory: dwell time, visit count, known/unknown) or over
a telemetry event. Pure functions, so every rule is unit-testable.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from agent.config import Property, hhmm
from agent.tracker import Observation


@dataclass
class RuleHit:
    rule: dict
    key: str
    ts: datetime
    zone: str | None
    entity_id: str | None
    frame_id: str
    text: str
    facts: dict


@dataclass
class Suppressed:
    rule_id: str
    entity_label: str
    reason: str
    ts: str


def _as_list(v) -> list:
    return v if isinstance(v, list) else [v]


def _between(ts: datetime, a: str, b: str) -> bool:
    t = ts.strftime("%H:%M")
    return a <= t < b if a <= b else (t >= a or t < b)     # wraps midnight


class RulesEngine:
    def __init__(self, prop: Property, cfg: dict):
        self.prop = prop
        self.rules = cfg["rules"]
        self.suppressed: list[Suppressed] = []
        self.owner_suppress: list[dict] = []     # false alarms the owner flagged (see agent/feedback.py)

    def _text(self, rule: dict, **kw) -> str:
        subj = kw.get("subject", "")
        return rule["text"].format(Subject=subj[:1].upper() + subj[1:], **kw)

    def _context_suppressed(self, r: dict, o: Observation, ts: datetime, present: list) -> str | None:
        for cond in r.get("suppress_if", []):
            ok = True
            if cond.get("role") and cond["role"] not in o.entity.sig.get("attributes", []):
                ok = False
            if ok and cond.get("delivery_vehicle_on_site"):
                ok = any(e.obj_class == "vehicle" and (e.sig.get("subtype") == "van" or e.sig.get("make") in ("DHL", "Amazon"))
                         and e.status == "present" and (ts - e.last_seen).total_seconds() <= 15 * 60 for e in present)
            if ok:
                return cond.get("reason", "context")
        return None

    def _owner_suppressed(self, r: dict, o: Observation) -> str | None:
        from agent.feedback import matches
        for fb in self.owner_suppress:
            if fb.get("rule_id") == r["id"] and (not fb.get("zone") or fb["zone"] == o.zone) \
                    and matches(fb, o.entity.obj_class, {**o.entity.sig, "attributes": o.entity.sig.get("attributes", [])}):
                return f"owner marked this as a false alarm on {fb['created_at'][:10]}"
        return None

    def check_observation(self, o: Observation, ts: datetime, present: list | None = None) -> list[RuleHit]:
        hits = []
        ent, det = o.entity, o.det
        for r in self.rules:
            if r["trigger"] != "observation":
                continue
            if ent.obj_class not in _as_list(r["obj_class"]):
                continue
            if "zones" in r and o.zone not in r["zones"]:
                continue
            if "actions" in r and det.action not in r["actions"]:
                continue
            if det.action and det.action in r.get("exclude_actions", []):
                continue
            w = r.get("window", "any")
            if isinstance(w, dict):                       # custom rules: an explicit time range
                if not _between(ts, w["from"], w["to"]):
                    continue
            elif not self.prop.in_window(ts, w):
                continue
            if "colors" in r and (ent.sig.get("color") or det.color or "").lower() not in r["colors"]:
                continue
            if "subtypes" in r and (ent.sig.get("subtype") or det.subtype or "").lower() not in r["subtypes"]:
                continue
            if "dwell_min" in r and o.dwell_min < r["dwell_min"]:
                continue
            visits = len(ent.visits)
            if "visit_count_gte" in r and visits < r["visit_count_gte"]:
                continue
            if r.get("new_visit_only") and not o.is_new_visit:
                continue
            if r.get("exclude_known") and ent.known:
                self.suppressed.append(Suppressed(r["id"], ent.label, f"registered: {ent.known_label}", ts.isoformat()))
                continue
            owner = self._owner_suppressed(r, o)
            if owner:
                self.suppressed.append(Suppressed(r["id"], ent.label, owner, ts.isoformat()))
                continue
            why = self._context_suppressed(r, o, ts, present or [])
            if why:
                self.suppressed.append(Suppressed(r["id"], ent.label, why, ts.isoformat()))
                continue
            zone_label = self.prop.zone_label(o.zone)
            dedupe_by = r.get("dedupe_by", "entity")
            key = f"{r['id']}|{o.zone if dedupe_by == 'zone' else ent.entity_id}"
            facts = {"subject": ent.label if ent.obj_class in ("person", "vehicle") else ent.label.lower(),
                     "zone": zone_label.lower(), "hhmm": hhmm(ts), "visits": visits,
                     "dwell_min": round(o.dwell_min, 1), "since": hhmm(ent.zone_since) if ent.zone_since else hhmm(ts),
                     "action": det.action, "restricted": self.prop.is_restricted(o.zone),
                     "after_hours": self.prop.in_window(ts, "after_hours"),
                     "visit_times": [hhmm(v.start_ts) for v in ent.visits], "confidence": det.confidence,
                     "entity_label": ent.label, "obj_class": ent.obj_class}
            text = self._text(r, **facts)
            if r["id"] == "SEC_LOITER":
                text = f"Person loitering at {zone_label.lower()} since {facts['since']}, {facts['hhmm']}."
            hits.append(RuleHit(r, key, ts, o.zone, ent.entity_id, o.frame_id, text, facts))
        return hits

    def check_telemetry(self, ev: dict, frame_id: str, zone: str | None) -> list[RuleHit]:
        hits = []
        for r in self.rules:
            if r["trigger"] != "telemetry" or r["event"] != ev["kind"]:
                continue
            facts = {"hhmm": hhmm(ev["ts"]), **ev.get("data", {}), "zone": self.prop.zone_label(zone).lower()}
            facts.setdefault("battery", "?")
            facts.setdefault("gap_s", "?")
            facts.setdefault("alt_m", "?")
            hits.append(RuleHit(r, f"{r['id']}|drone", ev["ts"], zone, None, frame_id,
                                r["text"].format(**facts), facts))
        return hits
