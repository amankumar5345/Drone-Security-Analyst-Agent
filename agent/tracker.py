"""Entity tracker: the agent's memory of who and what it has seen.

Two ideas are kept apart:
  * Entity = identity ("the blue Ford F150")
  * Visit  = one continuous presence ("arrived 09:14, left 09:40")
So "a blue Ford F150 entered twice today" is one entity with two visits.

People are only re-identified within one session window (60 min) and only by clothing
attributes; there is no face recognition and no cross-day identity for people.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from agent.config import Property, hhmm
from agent.schemas import Detection

DWELL_STEPS = [2, 3, 5, 10, 15, 20, 30, 45, 60, 90, 120]
ROLES = {"courier", "guard", "gardener"}
VEHICLE_ABSENCE_MIN = 12 * 60   # a parked car out of view has not left; vehicles leave by exiting
WEIGHTS = {"model": 3, "make": 3, "color": 2, "subtype": 2}


@dataclass
class Visit:
    visit_id: str
    start_ts: str
    end_ts: str | None = None
    zones: list[str] = field(default_factory=list)
    frame_ids: list[str] = field(default_factory=list)


@dataclass
class Entity:
    entity_id: str
    short_id: str
    obj_class: str
    sig: dict
    first_seen: datetime
    last_seen: datetime
    known_label: str | None = None
    visits: list[Visit] = field(default_factory=list)
    status: str = "present"
    zone: str | None = None
    zone_since: datetime | None = None
    dwell_emitted: set = field(default_factory=set)
    match_confidence: str = "high"
    last_action: str | None = None
    last_bbox: list | None = None          # where it was in the last frame (video only)
    last_bbox_ts: datetime | None = None

    @property
    def known(self) -> bool:
        return self.known_label is not None

    @property
    def label(self) -> str:
        return entity_label(self.obj_class, self.sig)

    def to_dict(self, run_id: str) -> dict:
        return {
            "entity_id": self.entity_id, "short_id": self.short_id, "run_id": run_id, "obj_class": self.obj_class,
            "label": self.label, "signature": {**self.sig, "attributes": sorted(self.sig.get("attributes", []))},
            "first_seen": self.first_seen.isoformat(), "last_seen": self.last_seen.isoformat(),
            "visit_count": len(self.visits), "known": self.known, "known_label": self.known_label,
            "status": self.status, "current_zone": self.zone, "match_confidence": self.match_confidence,
            "visits": [v.__dict__ for v in self.visits],
        }


def entity_label(obj_class: str, sig: dict) -> str:
    if obj_class == "vehicle":
        parts = [sig.get("color"), sig.get("make"), sig.get("model") or sig.get("subtype") or "vehicle"]
        txt = " ".join(p for p in parts if p)
        return txt[:1].upper() + txt[1:]
    if obj_class == "person":
        attrs = [a for a in sorted(sig.get("attributes", [])) if a not in {"courier", "guard", "gardener"}]
        role = next((a for a in sig.get("attributes", []) if a in {"courier", "guard", "gardener"}), None)
        base = role.capitalize() if role else "Person"
        return f"{base} ({', '.join(attrs)})" if attrs else base
    if obj_class == "animal":
        return (sig.get("subtype") or "animal").capitalize()
    if obj_class == "other":
        return "Unidentified movement"
    return obj_class.capitalize()


@dataclass
class Observation:
    entity: Entity
    det: Detection
    is_new_visit: bool
    dwell_min: float
    zone: str | None
    frame_id: str


class Tracker:
    def __init__(self, prop: Property, run_id: str, memory: bool = True,
                 visit_gap_min: float = 5, person_session_min: float = 60, spatial: bool = True,
                 spatial_gap_s: float = 40, out_of_view_s: float = 60):
        self.spatial = spatial               # match video detections by position first
        self.spatial_gap_s = spatial_gap_s   # how long a box can be missed and still be the same object
        self.out_of_view_s = out_of_view_s   # unseen this long in video: it left the camera's view
        self.prop = prop
        self.run_id = run_id
        self.memory = memory
        self.visit_gap = visit_gap_min
        self.person_session = person_session_min
        self.entities: list[Entity] = []
        self._n = 0

    # -- helpers --
    def _new_id(self) -> tuple[str, str]:
        self._n += 1
        short = f"E{self._n:02d}"
        return f"{self.run_id}/{short}", short

    @staticmethod
    def _score(ent: Entity, det: Detection) -> int | None:
        if ent.obj_class != det.obj_class:
            return None
        score = 0
        for k, w in WEIGHTS.items():
            a, b = ent.sig.get(k), getattr(det, k)
            if a and b:
                if str(a).lower() != str(b).lower():
                    return None
                score += w
        score += len(set(ent.sig.get("attributes", [])) & set(det.attributes))
        return score

    def gap_for(self, obj_class: str) -> float:
        return VEHICLE_ABSENCE_MIN if obj_class == "vehicle" else self.visit_gap

    def _match(self, det: Detection, ts: datetime, used: set[str]) -> tuple[Entity | None, str]:
        if not self.memory:
            return None, "high"
        best, best_key, conf = None, None, "high"
        ranked = []
        for ent in self.entities:
            if ent.entity_id in used:
                continue
            s = self._score(ent, det)
            if s is None:
                continue
            gap = (ts - ent.last_seen).total_seconds() / 60
            present = ent.status == "present" and gap <= self.gap_for(ent.obj_class)
            if det.obj_class == "vehicle":
                if not present and s < 4:          # need colour+type or make to re-identify a returning vehicle
                    continue
            elif det.obj_class == "person":
                shared_role = set(ent.sig.get("attributes", [])) & set(det.attributes) & ROLES
                if gap > (VEHICLE_ABSENCE_MIN if shared_role else self.person_session):
                    continue
                if not present and not (set(ent.sig.get("attributes", [])) & set(det.attributes)):
                    continue
            else:
                if not present:
                    continue
            key = (s, present, ent.zone == det.zone, ent.last_seen)
            ranked.append((key, ent))
        if not ranked:
            return None, conf
        ranked.sort(key=lambda r: r[0], reverse=True)
        best_key, best = ranked[0]
        if len(ranked) > 1 and ranked[1][0][:2] == best_key[:2] and det.obj_class != "person":
            conf = "low"
        return best, conf

    def _spatial_assign(self, dets: list[Detection], ts: datetime) -> dict[int, Entity]:
        """Greedy nearest-box association, like a minimal SORT without a motion model.

        Distance is centre offset divided by object size, and the allowed distance grows with the
        time since the object was last seen, so slow-moving people and parked cars keep their identity.
        """
        cands = []
        for di, det in enumerate(dets):
            if not det.bbox or len(det.bbox) != 4:
                continue
            x, y, w, h = det.bbox
            cx, cy = x + w / 2, y + h / 2
            for ent in self.entities:
                if ent.last_bbox is None or ent.obj_class != det.obj_class or self._score(ent, det) is None:
                    continue
                dt = (ts - ent.last_bbox_ts).total_seconds()
                if dt <= 0 or dt > self.spatial_gap_s:
                    continue
                ex, ey, ew, eh = ent.last_bbox
                size = max(w, h, ew, eh, 8)
                d = ((cx - ex - ew / 2) ** 2 + (cy - ey - eh / 2) ** 2) ** 0.5 / size
                if d <= min(3.0, 1.0 + 0.6 * dt):
                    cands.append((d, di, ent))
        cands.sort(key=lambda c: c[0])
        out, taken = {}, set()
        for d, di, ent in cands:
            if di in out or ent.entity_id in taken:
                continue
            out[di] = ent
            taken.add(ent.entity_id)
        return out

    # -- main API --
    def sweep(self, ts: datetime) -> list[dict]:
        """Close visits of entities that have not been seen for longer than the visit gap."""
        out = []
        for ent in self.entities:
            if ent.status != "present":
                continue
            gone_min = (ts - ent.last_seen).total_seconds() / 60
            if gone_min > self.gap_for(ent.obj_class) or (ent.last_bbox is not None and gone_min * 60 > self.out_of_view_s):
                out.append(self._exit(ent, ent.last_seen))
        return out

    def _exit(self, ent: Entity, ts: datetime) -> dict:
        ent.status = "absent"
        if ent.visits and not ent.visits[-1].end_ts:
            ent.visits[-1].end_ts = ts.isoformat()
        return {"kind": "EXITED", "entity": ent, "zone": ent.zone, "ts": ts,
                "log": f"{ent.label} left {self.prop.zone_label(ent.zone).lower()}, {hhmm(ts)}."}

    def observe(self, frame_id: str, ts: datetime, dets: list[Detection]) -> tuple[list[Observation], list[dict]]:
        obs: list[Observation] = []
        events: list[dict] = []
        used: set[str] = set()
        spatial = self._spatial_assign(dets, ts) if (self.memory and self.spatial) else {}
        for di, det in enumerate(dets):
            if di in spatial:
                ent, conf = spatial[di], "high"
            elif det.bbox and self.spatial and self.memory:
                # A video object that was not found by position may only be re-identified with strong
                # evidence (same colour and type, or same make): two plain "cars" are not the same car.
                weak = {e.entity_id for e in self.entities if e.last_bbox is not None and (self._score(e, det) or 0) < 4}
                ent, conf = self._match(det, ts, used | weak)
            else:
                ent, conf = self._match(det, ts, used)
            zone = det.zone
            is_new_visit = False
            if ent is None:
                eid, short = self._new_id()
                sig = {k: getattr(det, k) for k in ("subtype", "color", "make", "model")}
                sig["attributes"] = list(det.attributes)
                ent = Entity(eid, short, det.obj_class, sig, ts, ts, zone=zone, zone_since=ts)
                ent.known_label = self.prop.known_label({"obj_class": det.obj_class, **sig})
                self.entities.append(ent)
                ent.visits.append(Visit(f"{eid}/v1", ts.isoformat(), zones=[zone] if zone else []))
                is_new_visit = True
                known = f" — registered: {ent.known_label}" if ent.known_label else ""
                events.append({"kind": "FIRST_SEEN", "entity": ent, "zone": zone, "ts": ts,
                               "log": f"{ent.label} spotted at {self.prop.zone_label(zone).lower()}, {hhmm(ts)}.{known}"})
            else:
                ent.match_confidence = conf if conf == "low" else ent.match_confidence
                for k in ("subtype", "color", "make", "model"):
                    if getattr(det, k) and not ent.sig.get(k):
                        ent.sig[k] = getattr(det, k)
                ent.sig["attributes"] = sorted(set(ent.sig.get("attributes", [])) | set(det.attributes))
                if not ent.known_label:
                    ent.known_label = self.prop.known_label({"obj_class": ent.obj_class, **ent.sig})
                gap = (ts - ent.last_seen).total_seconds() / 60
                re_entry = (ent.obj_class == "vehicle" and det.action == "entering"
                            and ent.last_action != "entering" and gap > self.visit_gap)
                if ent.status != "present" or gap > self.gap_for(ent.obj_class) or re_entry:
                    if ent.status == "present":
                        events.append(self._exit(ent, ent.last_seen))
                    ent.status = "present"
                    n = len(ent.visits) + 1
                    ent.visits.append(Visit(f"{ent.entity_id}/v{n}", ts.isoformat(), zones=[zone] if zone else []))
                    ent.zone, ent.zone_since, ent.dwell_emitted = zone, ts, set()
                    is_new_visit = True
                    events.append({"kind": "RETURNED", "entity": ent, "zone": zone, "ts": ts,
                                   "log": f"{ent.label} spotted at {self.prop.zone_label(zone).lower()}, {hhmm(ts)} "
                                          f"— visit {n} today."})
                elif zone and zone != ent.zone:
                    events.append({"kind": "MOVED", "entity": ent, "zone": zone, "ts": ts,
                                   "log": f"{ent.label} moved from {self.prop.zone_label(ent.zone).lower()} to "
                                          f"{self.prop.zone_label(zone).lower()}, {hhmm(ts)}."})
                    ent.zone, ent.zone_since, ent.dwell_emitted = zone, ts, set()
            used.add(ent.entity_id)
            ent.last_seen = ts
            ent.last_action = det.action
            if det.bbox and len(det.bbox) == 4:
                ent.last_bbox, ent.last_bbox_ts = list(det.bbox), ts
            visit = ent.visits[-1]
            visit.frame_ids.append(frame_id)
            if zone and (not visit.zones or visit.zones[-1] != zone):
                visit.zones.append(zone)
            dwell = (ts - (ent.zone_since or ts)).total_seconds() / 60
            for step in DWELL_STEPS:
                if dwell >= step and step not in ent.dwell_emitted:
                    ent.dwell_emitted.add(step)
                    if step == max(s for s in DWELL_STEPS if dwell >= s):
                        events.append({"kind": "DWELL", "entity": ent, "zone": ent.zone, "ts": ts,
                                       "data": {"dwell_min": round(dwell, 1), "since": hhmm(ent.zone_since)},
                                       "log": f"{ent.label} at {self.prop.zone_label(ent.zone).lower()} for "
                                              f"{int(dwell)} min (since {hhmm(ent.zone_since)}), {hhmm(ts)}."})
            obs.append(Observation(ent, det, is_new_visit, dwell, ent.zone, frame_id))
            # "leaving the shed" is a move; leaving through a gate/parking/fence leaves the property
            if det.action == "exiting" and self.prop.zones.get(zone or "", {}).get("public_edge"):
                events.append(self._exit(ent, ts))
        return obs, events
