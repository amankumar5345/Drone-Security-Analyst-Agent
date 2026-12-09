"""Alert manager: dedupe, cooldown, escalation and lifecycle.

OPEN -> (repeat hits within cooldown update the same alert) -> ESCALATED -> ACK -> RESOLVED
LOW/MEDIUM alerts auto-resolve when their subject leaves.
"""
from __future__ import annotations

from datetime import datetime

from agent.config import parse_ts
from agent.rules import RuleHit
from agent.response import command_for
from agent.schemas import SEVERITY_ORDER, Alert


class AlertManager:
    def __init__(self, run_id: str, cfg: dict, dedupe: bool = True):
        self.run_id = run_id
        self.cooldown = cfg.get("cooldown_min", 10)
        self.escalate_after = cfg.get("escalate_after", 4)
        self.dedupe = dedupe
        self.alerts: list[Alert] = []
        self._by_key: dict[str, Alert] = {}
        self._n = 0

    def handle(self, hit: RuleHit) -> tuple[str, Alert]:
        """Returns ('new' | 'updated' | 'escalated', alert)."""
        existing = self._by_key.get(hit.key) if self.dedupe else None
        if existing and existing.status != "RESOLVED":
            gap = (hit.ts - parse_ts(existing.last_ts)).total_seconds() / 60
            if gap <= self.cooldown:
                existing.count += 1
                existing.last_ts = hit.ts.isoformat()
                if hit.frame_id not in existing.evidence_frame_ids:
                    existing.evidence_frame_ids = (existing.evidence_frame_ids + [hit.frame_id])[-12:]
                if (hit.rule.get("escalate") and existing.status == "OPEN"
                        and existing.count >= self.escalate_after and existing.severity != "CRITICAL"):
                    existing.severity = SEVERITY_ORDER[SEVERITY_ORDER.index(existing.severity) + 1]
                    existing.status = "ESCALATED"
                    existing.text = existing.text.rstrip(".") + f" — still there after {existing.count} sightings."
                    return "escalated", existing
                return "updated", existing
        self._n += 1
        a = Alert(alert_id=f"{self.run_id}/A{self._n:02d}", run_id=self.run_id, rule_id=hit.rule["id"],
                  category=hit.rule["category"], severity=hit.rule["severity"], first_ts=hit.ts.isoformat(),
                  last_ts=hit.ts.isoformat(), entity_id=hit.entity_id, zone=hit.zone, text=hit.text,
                  evidence_frame_ids=[hit.frame_id],
                  recommendation=hit.rule.get("recommendation", "").format(zone=hit.facts.get("zone", "")),
                  response=command_for(hit.rule["id"], hit.zone, hit.facts.get("zone", "") or ""))
        self.alerts.append(a)
        self._by_key[hit.key] = a
        return "new", a

    def on_exit(self, entity_id: str, ts: datetime) -> list[Alert]:
        changed = []
        for a in self.alerts:
            if a.entity_id == entity_id and a.status in ("OPEN",) and a.severity in ("LOW", "MEDIUM"):
                a.status = "RESOLVED"
                changed.append(a)
        return changed
