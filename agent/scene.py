"""Scene mode: the agent on real footage, with no predefined property.

Scenarios describe a known house with named zones. Real video does not: the agent has to build the
"map" from the footage itself. For each frame it receives detector boxes and an estimate of how the
drone's view moved since the previous frame (pan and zoom, or a cut to a new view). From that it:

- places every frame on one ground plane (a mosaic), so positions are comparable over time even
  while the drone moves; a cut starts a new patch of ground beside the previous one;
- names areas: the ones you drew on the first frame (restricted, no parking, watch) and otherwise a
  grid fixed to the ground ("top left", "centre", "beyond right"...);
- tracks objects with the same memory as the scenarios (position first, after removing drone motion);
- measures behaviour in body lengths and seconds (staying put, running, stopping, gathering), so the
  rules work at any altitude or zoom, and applies config/scene_rules.yaml;
- writes logs about what happens in this video, including what the drone itself did;
- estimates where the drone was looking, how its height or zoom changed, and the camera tilt.

The output is a normal run (frames, events, alerts, entities, summaries in the index, so Ask and the
frame index work) plus a `scene` object the console draws instead of the house plan.
"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from functools import lru_cache

import yaml

from agent import index, watchlist
from agent.alerts import AlertManager
from agent.config import CONFIG_DIR, Property
from agent.response import command_for
from agent.rules import RuleHit
from agent.schemas import Detection
from agent.tracker import Tracker
from agent.video import WEAPONS, describe, map_coco

AREA_KINDS = {"restricted": "Restricted", "no_parking": "No parking", "watch": "Watch"}
ROWS = {-1: "above", 0: "top", 1: "middle", 2: "bottom", 3: "below"}
COLS = {-1: "far left", 0: "left", 1: "centre", 2: "right", 3: "far right"}


@lru_cache
def load_scene_rules() -> dict:
    return yaml.safe_load((CONFIG_DIR / "scene_rules.yaml").read_text())


def clock(t_s: float) -> str:
    """Position in the video, as m:ss."""
    t = int(round(t_s))
    return f"{t // 60}:{t % 60:02d}"


@dataclass
class Track:
    points: list = field(default_factory=list)   # (t_s, x, y, w, h) on the ground plane
    sizes: list = field(default_factory=list)
    told: set = field(default_factory=set)        # behaviours already logged
    num: int = 0
    stopped_since: float | None = None
    lying: list = field(default_factory=list)

    def size(self) -> float:
        return statistics.median(self.sizes) if self.sizes else 10.0

    def span(self, since: float) -> list:
        return [p for p in self.points if p[0] >= since]


class SceneSession:
    def __init__(self, run_id: str, title: str, width: int, height: int, start: datetime, conn=None,
                 areas: list[dict] | None = None, interval_s: float = 1.0, after_hours=("22:00", "05:00"),
                 detector: str = "coco-ssd", image_url=None, clock_known: bool = True):
        self.run_id, self.title, self.W, self.H, self.start, self.conn = run_id, title, width, height, start, conn
        # a downloaded clip carries no trustworthy recording time: then nothing is judged "after hours"
        self.clock_known = clock_known
        self.cfg = load_scene_rules()
        self.p = self.cfg["params"]
        self.rules = {r["id"]: r for r in self.cfg["rules"]}
        self.interval = interval_s
        self.detector = detector
        zones = {}
        self.areas = []
        for i, a in enumerate(areas or []):
            zid = f"area-{i + 1}"
            x, y, w, h = a["rect"]                     # normalised to the first frame
            rect = [x * width, y * height, w * width, h * height]
            kind = a.get("kind", "watch") if a.get("kind") in AREA_KINDS else "watch"
            name = (a.get("name") or f"Area {i + 1}").strip()[:40]
            zones[zid] = {"label": name, "kind": kind, "rect": rect, "restricted": kind == "restricted"}
            self.areas.append({"id": zid, "name": name, "kind": kind, "rect": rect})
        self.prop = Property(raw={"name": title, "allowlist": [], "after_hours": list(after_hours)}, zones=zones)
        # one frame a second: a runner or a car can move a few body lengths between frames
        self.tracker = Tracker(self.prop, run_id, spatial=True, spatial_gap_s=max(3.0, 2.5 * interval_s),
                               out_of_view_s=max(4.0, 3 * interval_s), reach=3.5)
        self.alerts = AlertManager(run_id, self.cfg, dedupe=True)
        self.A = (1.0, 0.0, 0.0)                       # frame -> ground: ground = S * p + T
        self.segment, self.seg_offset = 0, 0.0
        self.extent = [0.0, 0.0, float(width), float(height)]
        self.frames_out, self.events, self.placements = [], [], []
        self.tracks: dict[str, Track] = {}
        self.zone_counts: dict[str, list] = {}
        self.cell = (width / 3, height / 3)
        self._ev = 0
        self._num = {"person": 0, "vehicle": 0, "other": 0}
        self._motion_state = None
        self.first_ts = self.last_ts = None
        self.person_aspects: list[float] = []
        self.dark_since: float | None = None
        self.vision_labels: set[str] = set()
        self.vehicles_ok: bool | None = None     # the vision model's verdict on vehicles in the current scene
        self.vehicles_held = 0                    # detector vehicles left out because of it
        self._vehicle_note: tuple | None = None
        self.last_summary: tuple | None = None          # (t_s, segment, counts) of the last "in view" line

    # ---------------------------------------------------------------- geometry
    def _update_camera(self, camera: dict | None) -> str | None:
        """Advance the frame -> ground transform. Returns a drone-motion note when it changes."""
        S, tx, ty = self.A
        note = None
        if camera and camera.get("cut"):
            self.segment += 1
            self.seg_offset = self.extent[2] + self.W * 0.25       # new patch of ground beside the last
            self.A = (1.0, self.seg_offset, 0.0)
            state = "cut"
        elif camera and camera.get("m"):
            a, _, c, _, e, f = camera["m"]
            s = (a + e) / 2 or 1.0                    # new = s * old + t  (frame k-1 -> frame k)
            self.A = (S / s, tx - S * c / s, ty - S * f / s)
            mx, my = -c / self.W, -f / self.H          # the view moves opposite to the content
            state = ("closer" if s > 1.06 else "higher" if s < 0.94 else
                     "pan" + ("_right" if mx > 0.015 else "_left" if mx < -0.015 else "") +
                     ("_down" if my > 0.015 else "_up" if my < -0.015 else ""))
            if state == "pan":
                state = "still"
        else:
            state = "still"
        if state != self._motion_state:
            words = {"cut": "switched to a new view", "closer": "moved closer (or zoomed in)",
                     "higher": "climbed or zoomed out", "still": "held its view"}
            if state.startswith("pan_"):
                dirs = state[4:].replace("_", " and ").replace("right", "right").replace("up", "forward/up").replace("down", "back/down")
                note = f"The drone panned {dirs}."
            elif self._motion_state is not None or state != "still":
                note = f"The drone {words[state]}."
            self._motion_state = state
        return note

    def to_ground(self, b: list) -> list:
        S, tx, ty = self.A
        return [S * b[0] + tx, S * b[1] + ty, S * b[2], S * b[3]]

    def footprint(self) -> list:
        return self.to_ground([0, 0, self.W, self.H])

    def zone_of(self, g: list) -> str:
        cx, cy = g[0] + g[2] / 2, g[1] + g[3] / 2
        if self.segment == 0:
            for a in self.areas:
                x, y, w, h = a["rect"]
                if x <= cx <= x + w and y <= cy <= y + h:
                    return a["id"]
        c = int((cx - self.seg_offset) // self.cell[0])
        r = int(cy // self.cell[1])
        c, r = max(-1, min(3, c)), max(-1, min(3, r))
        zid = f"g{self.segment}-{c}-{r}"
        if zid not in self.prop.zones:
            row, col = ROWS[r], COLS[c]
            if r in (-1, 3) or c in (-1, 3):             # ground outside the first view
                v = "upper" if r == -1 else "lower" if r == 3 else {0: "upper", 1: "", 2: "lower"}[r]
                h = "left" if c <= 0 else "right" if c >= 2 else "centre"
                label = f"{v} {h} (new ground)".strip().replace("  ", " ")
            else:
                label = "centre" if (row, col) == ("middle", "centre") else f"{row} {col}".replace("middle ", "")
            if self.segment:
                label += f" (view {self.segment + 1})"
            self.prop.zones[zid] = {"label": label, "kind": "grid",
                                    "rect": [self.seg_offset + c * self.cell[0], r * self.cell[1], *self.cell]}
        return zid

    # ---------------------------------------------------------------- events and alerts
    def _event(self, kind: str, ts: datetime, frame_id: str, text: str, entity=None, zone=None, data=None) -> dict:
        self._ev += 1
        e = {"event_id": f"{self.run_id}/V{self._ev:04d}", "run_id": self.run_id, "ts": ts.isoformat(), "kind": kind,
             "entity_id": entity.entity_id if entity else None, "label": self.name(entity) if entity else "Drone",
             "zone": zone, "frame_id": frame_id, "log_text": text, "data": data or {}}
        self.events.append(e)
        if self.conn is not None:
            index.write_event(self.conn, e)
        return e

    def name(self, ent) -> str:
        tr = self.tracks.get(ent.entity_id)
        if tr and not tr.num:
            k = ent.obj_class if ent.obj_class in self._num else "other"
            self._num[k] += 1
            tr.num = self._num[k]
        base = ent.label
        sub = ent.sig.get("subtype")
        if ent.obj_class in ("package", "other") and sub:           # name objects by what they are
            base = str(sub).capitalize()
        return f"{base} #{tr.num}" if tr else base

    def after_hours(self, ts) -> bool:
        return self.clock_known and self.prop.in_window(ts, "after_hours")

    def area_label(self, zid: str | None) -> str:
        z = self.prop.zones.get(zid or "", {})
        return z.get("label", "the scene")

    def _hit(self, rid: str, key: str, ts, ent, zone, frame_id, t_s, **facts) -> tuple[str, object] | None:
        rule = self.rules[rid]
        subject = self.name(ent) if ent else "Several people"
        area = self.area_label(zone)
        ah = self.prop.raw["after_hours"]
        f = {"subject": subject, "area": area, "zone": area, "t": clock(t_s), "clock": ts.strftime("%H:%M"),
             "window": f"{ah[0]} to {ah[1]}", "night": "", **facts}
        if rid == "V_RESTRICTED" and self.after_hours(ts):
            f["night"] = "It is also inside the after-hours window."
        hit = RuleHit(rule, key, ts, zone, ent.entity_id if ent else None, frame_id, rule["text"].format(**f), f)
        status, a = self.alerts.handle(hit)
        if status == "new":
            a.rationale = rule["why"].format(**f)
            a.recommendation = rule["recommendation"].format(**f)
            if rid == "V_RESTRICTED" and f["night"]:
                a.severity = "CRITICAL"
            a.response = command_for(rid, zone, area)
        return status, a

    # ---------------------------------------------------------------- per frame
    def process(self, i: int, t_s: float, raw: list[dict], camera: dict | None, image_url: str | None,
                caption: str | None = None, quality: dict | None = None) -> dict:
        ts = self.start + timedelta(seconds=t_s)
        frame_id = f"{self.run_id}/F{i + 1:04d}"
        self.first_ts = self.first_ts or ts.isoformat()
        self.last_ts = ts.isoformat()
        new_events, changed = [], {}

        note = self._update_camera(camera)
        fp = self.footprint()
        self.extent = [min(self.extent[0], fp[0]), min(self.extent[1], fp[1]),
                       max(self.extent[2], fp[0] + fp[2]), max(self.extent[3], fp[1] + fp[3])]
        self.placements.append({"frame_id": frame_id, "t_s": t_s, "footprint": [round(v, 1) for v in fp],
                                "segment": self.segment, "scale": round(self.A[0], 3)})
        if note:
            new_events.append(self._event("DRONE", ts, frame_id, f"{note}", zone=None))

        min_score = 0.15 if self.detector == "yolo-visdrone" else 0.45
        for r in raw:
            r.setdefault("source", self.detector)
        if raw and "obj_class" in raw[0]:          # already typed (saved footage)
            keep = set(Detection.model_fields) - {"entity_id"}
            dets = [Detection(**{k: v for k, v in d.items() if k in keep}) for d in raw]
        else:                                      # browser boxes {class, score, bbox, color}
            dets = map_coco(raw, "scene", min_score=min_score, objects=True)
        held = 0
        if self.vehicles_ok is False:                  # the vision model counted no vehicles in this scene
            held = sum(1 for d in dets if d.obj_class == "vehicle")
            dets = [d for d in dets if d.obj_class != "vehicle"]
            self.vehicles_held += held
        if self._vehicle_note:
            new_events.append(self._event("HELD_BACK", ts, frame_id, self._vehicle_note[1]))
            self._vehicle_note = None
        grounds = []
        for d in dets:
            g = self.to_ground(d.bbox) if d.bbox else None
            d.zone = self.zone_of(g) if g else None
            grounds.append(g)

        exits = []
        for ev in self.tracker.sweep(ts):
            ent = ev["entity"]
            if ent.obj_class in ("person", "vehicle") and ent.entity_id in self.tracks:
                tr = self.tracks[ent.entity_id]
                if "seen_long" in tr.told or len(tr.points) >= 3:
                    exits.append(ent)
            for a in self.alerts.alerts:
                # behaviour of one object ends when it leaves; area alerts (watch, gathering, after hours) stay open
                if a.entity_id == ent.entity_id and a.status == "OPEN" and a.severity in ("LOW", "MEDIUM") \
                        and a.rule_id in ("V_LOITER", "V_RUNNING", "V_NO_PARKING"):
                    a.status = "RESOLVED"
                    changed[a.alert_id] = ("resolved", a)

        # exits: one line each when few, one line for the group when many (usually the drone moving on)
        if 0 < len(exits) <= 3:
            for ent in exits:
                new_events.append(self._event("EXITED", ts, frame_id, f"{self.name(ent)} left the view.", ent, ent.zone))
        elif exits:
            v = sum(1 for e in exits if e.obj_class == "vehicle")
            pp = len(exits) - v
            parts = [f"{v} vehicle{'s' if v != 1 else ''}"] * bool(v) + [f"{pp} {'person' if pp == 1 else 'people'}"] * bool(pp)
            why = " as the drone moved on" if note else ""
            new_events.append(self._event("EXITED", ts, frame_id, f"{' and '.join(parts)} left the view{why}.",
                                          data={"count": len(exits), "who": [self.name(e) for e in exits][:30]}))

        obs, tev = self.tracker.observe(frame_id, ts, dets, camera=camera)
        arrivals = []
        for o, g in zip(obs, grounds):
            o.det.entity_id = o.entity.entity_id
            ent = o.entity
            tr = self.tracks.setdefault(ent.entity_id, Track())
            if g:
                tr.points.append((t_s, g[0] + g[2] / 2, g[1] + g[3] / 2, g[2], g[3]))
                tr.sizes.append(g[3] if ent.obj_class == "person" else max(g[2], g[3]))
            if o.is_new_visit and len(tr.points) <= 1:
                arrivals.append((ent, o.zone))
        # arrivals: one line each when few, one summary line when many
        if 0 < len(arrivals) <= 3:
            for ent, z in arrivals:
                new_events.append(self._event("FIRST_SEEN", ts, frame_id, f"{self.name(ent)} came into view at {self.area_label(z)}.",
                                              ent, z))
        elif arrivals:
            for ent, _ in arrivals:
                self.name(ent)
            kinds: dict[str, int] = {}
            for ent, _ in arrivals:
                k = ent.obj_class if ent.obj_class in ("person", "vehicle") else "other"
                kinds[k] = kinds.get(k, 0) + 1
            where = sorted({self.area_label(z) for _, z in arrivals}, key=lambda s: -sum(1 for _, z in arrivals if self.area_label(z) == s))[:3]
            words = {"person": ("person", "people"), "vehicle": ("vehicle", "vehicles"), "other": ("other object", "other objects")}
            txt = " and ".join(f"{n} {words[k][0] if n == 1 else words[k][1]}" for k, n in kinds.items())
            new_events.append(self._event("ARRIVALS", ts, frame_id, f"{txt} came into view ({'; '.join(where)}).",
                                          data={"count": len(arrivals)}))

        # behaviour and rules
        people_by_zone: dict[str, int] = {}
        for o in obs:
            ent, z = o.entity, o.zone
            tr = self.tracks[ent.entity_id]
            zinfo = self.prop.zones.get(z or "", {})
            if ent.obj_class == "person":
                people_by_zone[z] = people_by_zone.get(z, 0) + 1
            for k, v in self._behaviour(ent, tr, t_s).items():
                if k == "loiter" and ent.obj_class == "person":
                    st = self._hit("V_LOITER", f"V_LOITER|{ent.entity_id}", ts, ent, z, frame_id, t_s, secs=v, move=self.p["loiter_move"])
                    changed[st[1].alert_id] = st
                    if "loiter" not in tr.told:
                        tr.told.add("loiter")
                        new_events.append(self._event("DWELL", ts, frame_id, f"{self.name(ent)} has stayed at {self.area_label(z)} for {v} s.", ent, z))
                elif k == "running" and ent.obj_class == "person":
                    st = self._hit("V_RUNNING", f"V_RUNNING|{ent.entity_id}", ts, ent, z, frame_id, t_s, speed=v)
                    changed[st[1].alert_id] = st
                    if "running" not in tr.told:
                        tr.told.add("running")
                        new_events.append(self._event("MOVED", ts, frame_id, f"{self.name(ent)} is running near {self.area_label(z)}.", ent, z))
                elif k == "stopped" and ent.obj_class == "vehicle":
                    if zinfo.get("kind") == "no_parking":
                        st = self._hit("V_NO_PARKING", f"V_NO_PARKING|{ent.entity_id}", ts, ent, z, frame_id, t_s, secs=v)
                        changed[st[1].alert_id] = st
                    if "stopped" not in tr.told:
                        tr.told.add("stopped")
                        new_events.append(self._event("DWELL", ts, frame_id, f"{self.name(ent)} has been stopped at {self.area_label(z)} for {v} s.", ent, z))
            if zinfo.get("kind") == "restricted" and ent.obj_class == "person":
                st = self._hit("V_RESTRICTED", f"V_RESTRICTED|{ent.entity_id}", ts, ent, z, frame_id, t_s)
                changed[st[1].alert_id] = st
            if zinfo.get("kind") == "watch" and ent.obj_class in ("person", "vehicle") and f"watch:{z}" not in tr.told:
                tr.told.add(f"watch:{z}")
                st = self._hit("V_WATCH_AREA", f"V_WATCH_AREA|{z}", ts, ent, z, frame_id, t_s)   # one alert per area, counting entries
                changed[st[1].alert_id] = st
            if ent.obj_class == "person" and self.after_hours(ts):
                st = self._hit("V_AFTER_HOURS", "V_AFTER_HOURS", ts, ent, z, frame_id, t_s)   # one alert, counting sightings
                changed[st[1].alert_id] = st
        for z, n in people_by_zone.items():
            # only count an area once it is wholly in view: people revealed by the drone panning
            # onto new ground are not a gathering
            r = self.prop.zones.get(z, {}).get("rect")
            if not r or not (fp[0] <= r[0] and fp[1] <= r[1] and r[0] + r[2] <= fp[0] + fp[2] and r[1] + r[3] <= fp[1] + fp[3]):
                continue
            hist = self.zone_counts.setdefault(z, [])
            usual = statistics.median(hist) if hist else 0
            hist.append(n)
            if n >= self.p["crowd_min"] and n >= self.p["crowd_factor"] * max(usual, 1) and len(hist) > 2:
                st = self._hit("V_GATHERING", f"V_GATHERING|{z}", ts, None, z, frame_id, t_s, n=n, usual=round(usual))
                changed[st[1].alert_id] = st

        self._general_rules(obs, ts, t_s, frame_id, quality, changed, new_events)
        line = self._summary(obs, t_s)
        if line:
            new_events.append(self._event("SUMMARY", ts, frame_id, line))

        counts: dict[str, int] = {}
        for d in dets:
            if d.zone:
                counts[d.zone] = counts.get(d.zone, 0) + 1
        frame = {"frame_id": frame_id, "run_id": self.run_id, "scenario_id": self.run_id, "seq": i + 1, "ts": ts.isoformat(),
                 "t_s": t_s, "telemetry": None, "zone": max(counts, key=counts.get) if counts else None, "description": caption or describe(dets), "caption": caption, "source": "video",
                 "image_url": image_url, "perception": self.detector, "camera": camera, "quality": quality,
                 "detections": [d.model_dump() for d in dets]}
        if held:
            frame["vehicles_held"] = held
        if self.vehicles_ok is False:
            frame["no_vehicles"] = True                # replay leaves vehicle boxes off this stretch too
        if self.conn is not None:
            index.write_frame(self.conn, frame)
            for _, a in changed.values():
                index.write_alert(self.conn, a.model_dump())
        self.frames_out.append(frame)
        return {"frame": frame, "events": new_events, "alerts": [{**a.model_dump(), "change": s} for s, a in changed.values()]}

    def _held(self, tr: Track, t_s: float, radius_sizes: float) -> float:
        """Seconds the object has stayed within radius_sizes of where it is now."""
        if not tr.points:
            return 0.0
        _, lx, ly, _, _ = tr.points[-1]
        r = radius_sizes * max(tr.size(), 1.0)
        since = t_s
        for p in reversed(tr.points):
            if ((p[1] - lx) ** 2 + (p[2] - ly) ** 2) ** 0.5 > r:
                break
            since = p[0]
        return t_s - since

    def _general_rules(self, obs, ts, t_s, frame_id, quality, changed, new_events) -> None:
        """Alert logic that applies to any footage, from the tracks of this frame."""
        p = self.p
        people = [o for o in obs if o.entity.obj_class == "person"]
        hit = lambda *a, **k: (lambda st: changed.__setitem__(st[1].alert_id, st))(self._hit(*a, **k))  # noqa: E731
        # a person lying still, in footage where people normally look upright
        for o in people:
            b = o.det.bbox
            if not b or b[3] <= 0:
                continue
            aspect = b[2] / b[3]
            self.person_aspects.append(aspect)
            if len(self.person_aspects) > 400:
                self.person_aspects.pop(0)
            tr = self.tracks[o.entity.entity_id]
            tr.lying = (tr.lying + [(t_s, aspect)])[-30:]
            usual = statistics.median(self.person_aspects) if len(self.person_aspects) >= 8 else None
            lying_for = t_s - min((t for t, a in tr.lying if all(x >= 1.3 for tt, x in tr.lying if tt >= t)), default=t_s)
            if usual is not None and usual <= 0.85 and aspect >= 1.3 and lying_for >= p["down_s"] and self._held(tr, t_s, 1.0) >= p["down_s"]:
                hit("V_PERSON_DOWN", f"V_PERSON_DOWN|{o.entity.entity_id}", ts, o.entity, o.zone, frame_id, t_s, secs=int(lying_for))
        # unattended bags: still for a while, nobody near
        here = [(self.tracks[o.entity.entity_id].points[-1][1:3], self.tracks[o.entity.entity_id].size()) for o in people
                if self.tracks[o.entity.entity_id].points]
        for o in obs:
            ent, tr = o.entity, self.tracks[o.entity.entity_id]
            if ent.obj_class == "package" and tr.points:
                held = self._held(tr, t_s, 1.0)
                (x, y), s = tr.points[-1][1:3], max(tr.size(), 1.0)
                alone = all(((x - px) ** 2 + (y - py) ** 2) ** 0.5 > 3 * max(s, ps) for (px, py), ps in here)
                if held >= p["unattended_s"] and alone:
                    hit("V_UNATTENDED", f"V_UNATTENDED|{ent.entity_id}", ts, ent, o.zone, frame_id, t_s, secs=int(held))
            kind = (o.det.subtype or "").lower()
            if ent.obj_class == "other" and kind in WEAPONS and len(tr.points) >= 2:
                hit("V_WEAPON", f"V_WEAPON|{ent.entity_id}", ts, ent, o.zone, frame_id, t_s, kind=kind, frames=len(tr.points))
            # watch-list finds that matter: signs of intrusion, hazards, emergency vehicles (two frames in a row)
            w = watchlist.lookup(kind)
            if w and w["alert"] in ("V_INTRUSION_SIGN", "V_HAZARD", "V_EMERGENCY") and len(tr.points) >= 2:
                hit(w["alert"], f"{w['alert']}|{kind}", ts, ent, o.zone, frame_id, t_s, kind=kind, Kind=kind.capitalize(),
                    frames=len(tr.points))
            if ent.obj_class == "animal" and len(tr.points) >= 2:
                st = self._hit("V_ANIMAL", f"V_ANIMAL|{kind or 'animal'}", ts, ent, o.zone, frame_id, t_s, kind=kind or "animal",
                               frames=len(tr.points))
                if st[0] == "new" and kind in ("bear", "elephant", "snake", "leopard", "tiger"):
                    st[1].severity = "MEDIUM"
                changed[st[1].alert_id] = st
            if ent.obj_class == "vehicle" and len(tr.points) >= 3:
                x0, y0 = tr.points[0][1:3]
                moved = max(((q[1] - x0) ** 2 + (q[2] - y0) ** 2) ** 0.5 for q in tr.points) / max(tr.size(), 1.0)
                held = self._held(tr, t_s, 1.0)
                if moved >= 3 and held >= p["stopped_after_move_s"]:
                    hit("V_VEHICLE_STOPPED", f"V_VEHICLE_STOPPED|{ent.entity_id}", ts, ent, o.zone, frame_id, t_s,
                        secs=int(held), moved=int(moved))
        # several people running in the same frame
        runners = [o for o in people if "running" in self._behaviour(o.entity, self.tracks[o.entity.entity_id], t_s)]
        if len(runners) >= p["scatter_min"]:
            hit("V_SCATTER", "V_SCATTER", ts, None, runners[0].zone, frame_id, t_s, n=len(runners))
        if len(people) >= p["crowd_limit"]:
            hit("V_CROWD_SIZE", "V_CROWD_SIZE", ts, None, people[0].zone, frame_id, t_s, n=len(people), limit=p["crowd_limit"])
        # visibility from the browser's measurement of the picture
        if quality and quality.get("brightness") is not None:
            dark = quality["brightness"] < p["dark"] or (quality.get("contrast") or 99) < 10
            self.dark_since = (self.dark_since if self.dark_since is not None else t_s) if dark else None
            if self.dark_since is not None and t_s - self.dark_since >= 3:
                hit("V_LOW_VISIBILITY", "V_LOW_VISIBILITY", ts, None, None, frame_id, t_s, secs=int(t_s - self.dark_since),
                    brightness=int(quality["brightness"]))

    # ---------------------------------------------------------------- the vision model's view
    # scenes where vehicles belong: a vision model that counts none there may simply have missed small ones
    ROAD_WORDS = ("road", "street", "traffic", "parking", "car park", "highway", "motorway", "intersection",
                  "junction", "roundabout", "lane", "garage", "driveway", "vehicle", "car", "truck", "bus")

    def check_vehicles(self, t_s: float, result: dict) -> None:
        """The vision model's vehicle count is the referee for the detector's cars. Seen from odd angles, at
        night or among crowds and lights, the drone-trained detector can be confidently wrong (people and
        lanterns at a fire show became cars at 50-70%). When the model counts no vehicles and the scene is
        not a road or car park, the detector's vehicles are left out until a later look sees one."""
        v = result.get("vehicles")
        if v is None:
            return                                     # no count (older answer, or no model): no change
        words = (result.get("scene") or "").lower() + " " + " ".join(o["label"].lower() for o in result.get("objects") or [])
        ok = v > 0 or any(re.search(rf"\b{w}s?\b", words) for w in self.ROAD_WORDS)
        if ok == self.vehicles_ok:
            return
        self.vehicles_ok = ok
        self._vehicle_note = (t_s, "The vision model sees vehicles here again, so the detector's vehicles count again." if ok else
                              "The vision model sees no vehicles in this scene, so the detector's vehicles are left out "
                              "until it sees one.")

    def look(self, t_s: float, result: dict) -> dict:
        """Take in what the vision-language model saw on the keyframe at t_s (see agent/vision.py)."""
        from agent.vision import EVENT_TYPES, _weapon_backstop
        # a rifle listed among the objects is a weapon, even if the model did not report it as an event
        result = _weapon_backstop({**result, "objects": list(result.get("objects") or []), "events": list(result.get("events") or [])})
        self.check_vehicles(t_s, result)
        ts = self.start + timedelta(seconds=t_s)
        k = max((i for i, f in enumerate(self.frames_out) if f["t_s"] <= t_s + 0.5), default=None)
        frame_id = self.frames_out[k]["frame_id"] if k is not None else f"{self.run_id}/F0000"
        if k is not None:
            self.frames_out[k]["vision"] = result
        new_events, changed = [], {}
        if result.get("scene"):
            new_events.append(self._event("SCENE", ts, frame_id, result["scene"], data={"model": result.get("model")}))
        known = {"person", "people", "man", "woman", "car", "truck", "van", "bus", "vehicle", "motorcycle", "bicycle"}
        novel = []
        for o in result.get("objects", []):
            lab = o["label"].lower()
            if lab not in known and lab not in self.vision_labels:
                self.vision_labels.add(lab)
                novel.append(o["label"])
        if novel:
            new_events.append(self._event("SEEN", ts, frame_id, "The vision model also sees: " + ", ".join(novel[:8]) + ".",
                                          data={"labels": novel}))
        for e in result.get("events", []):
            sev, what = EVENT_TYPES.get(e["type"], EVENT_TYPES["other"])
            if e["confidence"] < self.p["vision_min_conf"]:
                new_events.append(self._event("VISION", ts, frame_id,
                                              f"Possibly {what} ({round(e['confidence'] * 100)}% sure): {e['description']}", data=e))
                continue
            st = self._hit("V_VISION", f"V_VISION|{e['type']}", ts, None, None, frame_id, t_s, what=what[0].upper() + what[1:],
                           desc=e["description"].rstrip("."), conf=round(e["confidence"] * 100))
            if st[0] == "new":
                st[1].severity = sev
                st[1].category = "safety" if e["type"] in ("fire", "explosion", "smoke", "fall", "crash", "medical", "flood", "hazard") else "security"
            changed[st[1].alert_id] = st
            new_events.append(self._event("VISION", ts, frame_id, f"{what[0].upper() + what[1:]}: {e['description']}", data=e))
        if self.conn is not None:
            for _, a in changed.values():
                index.write_alert(self.conn, a.model_dump())
        return {"events": new_events, "alerts": [{**a.model_dump(), "change": s} for s, a in changed.values()]}

    def _summary(self, obs, t_s: float) -> str | None:
        """Every ~10 s of video, or when the drone shows new ground: what is in view and what it is doing."""
        moving = {"person": [0, 0, 0], "vehicle": [0, 0, 0]}    # [moving, still, just arrived]
        others: dict[str, int] = {}
        for o in obs:
            ent = o.entity
            if ent.obj_class in moving:
                tr = self.tracks.get(ent.entity_id)
                pts = tr.span(t_s - 3) if tr else []
                size = max(tr.size(), 1.0) if tr else 1.0
                if len(pts) < 2 or pts[-1][0] - pts[0][0] < 1.5:
                    moving[ent.obj_class][2] += 1
                    continue
                far = ((pts[-1][1] - pts[0][1]) ** 2 + (pts[-1][2] - pts[0][2]) ** 2) ** 0.5 / size >= 0.6
                moving[ent.obj_class][0 if far else 1] += 1
            else:
                k = str(ent.sig.get("subtype") or ent.obj_class)
                others[k] = others.get(k, 0) + 1
        total = sum(sum(v) for v in moving.values()) + sum(others.values())
        last = self.last_summary
        if last is None:
            due = t_s >= 4
        else:
            due = t_s - last[0] >= 10 or (self.segment != last[1] and t_s - last[0] >= 3)
        if not due or total == 0:
            return None
        self.last_summary = (t_s, self.segment, total)
        bits = []
        for cls in ("vehicle", "person"):
            mv, st, new = moving[cls]
            n = mv + st + new
            if not n:
                continue
            noun = ("vehicle" if n == 1 else "vehicles") if cls == "vehicle" else ("person" if n == 1 else "people")
            verb = ("moving", "stopped or parked") if cls == "vehicle" else ("walking or moving", "standing still")
            parts = [f"{x} {w}" for x, w in ((mv, verb[0]), (st, verb[1]), (new, "just arrived")) if x]
            if len(parts) == 1:
                parts = [("all " if n > 1 else "") + parts[0].split(" ", 1)[1]]
            bits.append(f"{n} {noun} ({', '.join(parts)})")
        bits += [f"{n} {k}{'s' if n > 1 and not k.endswith('s') else ''}" for k, n in sorted(others.items(), key=lambda kv: -kv[1])[:4]]
        busy = moving["vehicle"][0] >= 8 or moving["person"][0] >= 10
        lead = "Busy scene. " if busy else ""
        return f"{lead}In view: " + "; ".join(bits) + "."

    def _behaviour(self, ent, tr: Track, t_s: float) -> dict:
        """Behaviour measured on the ground plane, in body lengths and seconds."""
        out = {}
        if len(tr.points) < 2:
            return out
        size = max(tr.size(), 1.0)
        # staying put: walk back from the latest position while the object stays within the radius
        radius = (self.p["loiter_move"] if ent.obj_class == "person" else 1.0) * size
        win = self.p["loiter_s"] if ent.obj_class == "person" else self.p["stopped_s"]
        _, lx, ly, _, _ = tr.points[-1]
        since = t_s
        for p in reversed(tr.points):
            if ((p[1] - lx) ** 2 + (p[2] - ly) ** 2) ** 0.5 > radius:
                break
            since = p[0]
        held = t_s - since
        if held >= win:
            out["loiter" if ent.obj_class == "person" else "stopped"] = int(round(held))
        # running: two consecutive fast steps
        if ent.obj_class == "person" and len(tr.points) >= 3:
            sp = []
            for a, b in zip(tr.points[-3:-1], tr.points[-2:]):
                dt = b[0] - a[0]
                if dt > 0:
                    sp.append((((b[1] - a[1]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5 / size) / dt)
            if len(sp) == 2 and min(sp) >= self.p["run_speed"]:
                out["running"] = round(sum(sp) / 2, 1)
        if t_s - tr.points[0][0] >= 10:
            tr.told.add("seen_long")
        return out

    # ---------------------------------------------------------------- summary
    def view_estimate(self) -> dict:
        """Camera tilt from how vehicle size changes down the frame; height/zoom from the mosaic scale."""
        top, bottom = [], []
        for f in self.frames_out:
            for d in f["detections"]:
                b = d.get("bbox")
                if not b or d["obj_class"] != "vehicle":
                    continue
                cy = b[1] + b[3] / 2
                (top if cy < self.H / 2 else bottom).append(max(b[2], b[3]))
        if len(top) >= 5 and len(bottom) >= 5:
            r = statistics.median(bottom) / max(statistics.median(top), 1)
            tilt = ("oblique: looking forward, far objects appear much smaller" if r >= 1.45 else
                    "tilted: looking down at an angle" if r >= 1.12 else "looking straight down")
        else:
            r, tilt = None, "not enough vehicles to tell"
        scales = [p["scale"] for p in self.placements]
        return {"tilt": tilt, "size_ratio": round(r, 2) if r else None,
                "height_change": round(max(scales) / max(min(scales), 1e-3), 2) if scales else 1.0,
                "views": self.segment + 1}

    def finish(self) -> dict:
        ents = [e.to_dict(self.run_id) for e in self.tracker.entities]
        for e in ents:
            tr = self.tracks.get(e["entity_id"])
            if tr and tr.num:
                sub = (e.get("signature") or {}).get("subtype")
                base = str(sub).capitalize() if e["obj_class"] in ("package", "other") and sub else e["label"]
                e["label"] = f"{base} #{tr.num}"
        alerts = [a.model_dump() for a in self.alerts.alerts]
        dur = (self.frames_out[-1]["t_s"] - self.frames_out[0]["t_s"]) if self.frames_out else 0
        n_v = sum(1 for e in ents if e["obj_class"] == "vehicle")
        n_p = sum(1 for e in ents if e["obj_class"] == "person")
        sev = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
        top = max(alerts, key=lambda a: sev.index(a["severity"]), default=None)
        view = self.view_estimate()
        moved = "held one view" if view["views"] == 1 and self._moved() < 0.3 else \
            f"covered {view['views']} separate views" if view["views"] > 1 else "moved across the area"
        pl = lambda n, w, ws: f"{n} {w if n == 1 else ws}"  # noqa: E731
        one = (f"In {clock(dur)} of footage the drone {moved} and the agent tracked {pl(n_v, 'vehicle', 'vehicles')} and {pl(n_p, 'person', 'people')}; "
               + (f"it raised {len(alerts)} alert{'s' if len(alerts) != 1 else ''}, the most serious {top['severity'].lower()}: “{top['text'].rstrip('.')}”."
                  if top else "nothing needed an alert."))
        notable = [e["log_text"] for e in self.events if e["kind"] in ("DWELL", "MOVED")][:4]
        para = (f"{self.title}: {len(self.frames_out)} frames over {clock(dur)}. Camera: {view['tilt']}"
                + (f"; height or zoom changed by up to {view['height_change']}×" if view["height_change"] > 1.15 else "")
                + f". Areas: {', '.join(a['name'] + ' (' + AREA_KINDS[a['kind']].lower() + ')' for a in self.areas) or 'none drawn, so the scene was split into a grid'}. "
                + (f"Notable: {' '.join(notable)} " if notable else "")
                + (f"Alerts: {'; '.join(a['text'] for a in alerts[:5])}" if alerts else "No alerts."))
        scene = {
            "width": self.W, "height": self.H, "interval_s": self.interval, "duration_s": dur,
            "extent": [round(v, 1) for v in self.extent], "frames": self.placements,
            "areas": self.areas,
            "zones": {k: {"label": v["label"], "kind": v["kind"], "rect": [round(x, 1) for x in v["rect"]]}
                      for k, v in self.prop.zones.items()},
            "tracks": {k: [[round(p[0], 2), round(p[1], 1), round(p[2], 1), round(p[3], 1), round(p[4], 1)] for p in t.points]
                       for k, t in self.tracks.items() if t.points},
            "view": view,
        }
        stats = {"frames": len(self.frames_out), "entities": len(ents), "alerts": len(alerts), "events": len(self.events),
                 "vehicles_held": self.vehicles_held,
                 "start": self.first_ts, "end": self.last_ts, "uploaded": True, "detector": self.detector, "mode": "scene",
                 "clock_known": self.clock_known}
        if self.conn is not None:
            for e in ents:
                index.write_entity(self.conn, e)
            index.write_summary(self.conn, self.run_id, "run", self.first_ts, self.last_ts, para)
            index.write_summary(self.conn, self.run_id, "sentence", self.first_ts, self.last_ts, one)
            index.write_run(self.conn, {"run_id": self.run_id, "scenario_id": self.run_id, "mode": "scene",
                                        "title": self.title, "started_at": self.first_ts, "stats": stats})
            self.conn.commit()
        return {"run_id": self.run_id, "scenario": {"id": self.run_id, "title": self.title, "start": self.first_ts},
                "frames": self.frames_out, "events": self.events, "alerts": alerts, "entities": ents,
                "summaries": [{"scope": "run", "text": para}, {"scope": "sentence", "text": one}],
                "one_sentence": one, "paragraph": para, "stats": stats, "scene": scene}

    def _moved(self) -> float:
        """How far the view travelled, in frame widths."""
        if len(self.placements) < 2:
            return 0.0
        a, b = self.placements[0]["footprint"], self.placements[-1]["footprint"]
        return (((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5) / self.W


def run_video_scenario(sc: dict, conn=None, public_dir=None) -> dict:
    """Saved real footage (a scenario with split: video) through the scene engine."""
    from pathlib import Path

    from agent.config import parse_ts
    frames = sc["frames"]
    start = parse_ts(sc["start"])
    t_list = []
    for fr in frames:
        if "t_s" in fr:
            t_list.append(float(fr["t_s"]))
            continue
        h, m, *rest = (int(x) for x in fr["t"].split(":"))
        t = start.replace(hour=h, minute=m, second=rest[0] if rest else 0)
        if t < start:
            t += timedelta(days=1)
        t_list.append((t - start).total_seconds())
    w, h = sc.get("frame_size") or (512, 288)
    if not sc.get("frame_size") and frames and frames[0].get("image"):
        from PIL import Image
        root = Path(public_dir) if public_dir else Path(__file__).resolve().parents[1] / "web" / "public"
        try:
            with Image.open(root / frames[0]["image"].lstrip("/")) as im:
                w, h = im.size
        except OSError:
            pass
    gaps = [b - a for a, b in zip(t_list, t_list[1:]) if b > a]
    s = SceneSession(sc["id"], sc.get("title", sc["id"]), w, h, start, conn=conn, areas=sc.get("areas"),
                     interval_s=sc.get("interval_s") or (statistics.median(gaps) if gaps else 1.0),
                     detector=sc.get("detector", "yolo-visdrone"), after_hours=tuple(sc.get("after_hours", ("22:00", "05:00"))))
    for i, (fr, t_s) in enumerate(zip(frames, t_list)):
        s.process(i, t_s, [dict(d) for d in fr.get("detections", [])], fr.get("camera"), fr.get("image"), fr.get("caption"))
    b = s.finish()
    b["scenario"] = {k: sc.get(k) for k in ("id", "title", "blurb", "start")}
    return b
