"""The agent pipeline. The same code runs offline (build) and live (API sandbox).

frame -> normalise -> perception -> telemetry monitor -> tracker (memory) -> events
      -> rules -> alert manager -> analyst -> index (+ rolling summaries)
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import yaml

from agent import index
from agent.alerts import AlertManager
from agent.analyst import Analyst
from agent.config import hhmm, load_property, load_rules, parse_ts
from agent.memory import llm_polish, run_summary, window_summary
from agent.perception import text_llm
from agent.rules import RulesEngine
from agent.schemas import Detection, FrameInput, Telemetry
from agent.telemetry import TelemetryMonitor
from agent.tracker import Tracker

log = logging.getLogger("vigil.pipeline")
SUMMARY_EVERY = 10


class AgentSession:
    """One run of the agent over a stream of frames.

    mode='agent'    -> memory (tracker) + dedupe: the real design
    mode='baseline' -> memory-less ablation: every detection is new, no dedupe
    """

    def __init__(self, run_id: str, scenario_id: str, title: str = "", conn=None, mode: str = "agent",
                 use_llm: bool = False, spatial: bool = True):
        self.run_id, self.scenario_id, self.title, self.mode = run_id, scenario_id, title, mode
        self.conn = conn
        self.use_llm = use_llm
        self.prop = load_property()
        rules_cfg = load_rules()
        memory = mode != "baseline"
        self.tracker = Tracker(self.prop, run_id, memory=memory, spatial=spatial)
        self.telemetry = TelemetryMonitor(self.prop)
        self.rules = RulesEngine(self.prop, rules_cfg)
        self.alerts = AlertManager(run_id, rules_cfg, dedupe=memory)
        self.analyst = Analyst(self.prop, use_llm=use_llm)
        self.event_log: list[dict] = []
        self._ev_n = 0
        self._window: list[dict] = []
        self._window_alerts: list = []
        self._window_start: str | None = None
        self.frames_processed = 0
        self.first_ts: str | None = None
        self.last_ts: str | None = None
        self.perception_sources: dict[str, int] = {}
        self.latency_ms: list[float] = []
        if conn is not None:
            index.write_run(conn, {"run_id": run_id, "scenario_id": scenario_id, "mode": mode, "title": title,
                                   "started_at": time.strftime("%Y-%m-%dT%H:%M:%S")})

    # ------------------------------------------------------------------
    def _event(self, ev: dict, frame_id: str) -> dict:
        self._ev_n += 1
        ent = ev.get("entity")
        e = {"event_id": f"{self.run_id}/V{self._ev_n:04d}", "run_id": self.run_id, "ts": ev["ts"].isoformat(),
             "kind": ev["kind"], "entity_id": ent.entity_id if ent else None,
             "label": ent.label if ent else "Drone", "zone": ev.get("zone"), "frame_id": frame_id,
             "log_text": ev["log"], "data": ev.get("data", {})}
        self.event_log.append(e)
        if self.conn is not None:
            index.write_event(self.conn, e)
        return e

    def process(self, f: FrameInput) -> dict:
        t0 = time.perf_counter()
        ts = parse_ts(f.ts)
        frame_id = f"{self.run_id}/F{f.seq:04d}"
        self.first_ts = self.first_ts or f.ts
        self.last_ts = f.ts
        self._window_start = self._window_start or f.ts
        tel = f.telemetry
        default_zone = tel.zone if tel else None

        # 1-2 perception
        if f.detections is not None:
            dets = [d.model_copy() for d in f.detections]
            src = dets[0].source if dets else f.source
        else:
            dets, src = text_llm.perceive(f.description, default_zone, use_llm=self.use_llm)
        for d in dets:
            d.zone = d.zone or default_zone
        self.perception_sources[src] = self.perception_sources.get(src, 0) + 1

        new_events: list[dict] = []
        changed_alerts: dict[str, object] = {}

        # 3 telemetry
        for ev in self.telemetry.observe(ts, tel):
            new_events.append(self._event(ev, frame_id))
            for hit in self.rules.check_telemetry(ev, frame_id, default_zone):
                status, a = self.alerts.handle(hit)
                if status in ("new", "escalated"):
                    self.analyst.enrich(a, hit.facts, [e["log_text"] for e in self.event_log], 0)
                changed_alerts[a.alert_id] = (status, a)

        # 4 memory: close stale visits, then match detections to entities
        for ev in self.tracker.sweep(ts):
            new_events.append(self._event(ev, frame_id))
            for a in self.alerts.on_exit(ev["entity"].entity_id, ts):
                changed_alerts[a.alert_id] = ("resolved", a)
        observations, tev = self.tracker.observe(frame_id, ts, dets, camera=f.camera)
        for ev in tev:
            new_events.append(self._event(ev, frame_id))
            if ev["kind"] == "EXITED":
                for a in self.alerts.on_exit(ev["entity"].entity_id, ts):
                    changed_alerts[a.alert_id] = ("resolved", a)

        # 5-7 rules -> alerts -> analyst
        present = sum(1 for e in self.tracker.entities if e.status == "present")
        for o in observations:
            o.det.entity_id = o.entity.entity_id
            for hit in self.rules.check_observation(o, ts, self.tracker.entities):
                status, a = self.alerts.handle(hit)
                if status in ("new", "escalated"):
                    self.analyst.enrich(a, hit.facts, [e["log_text"] for e in self.event_log], present)
                changed_alerts[a.alert_id] = (status, a)

        frame = {"frame_id": frame_id, "run_id": self.run_id, "scenario_id": self.scenario_id, "seq": f.seq,
                 "ts": f.ts, "telemetry": tel.model_dump() if tel else None, "description": f.description,
                 "caption": f.caption, "source": f.source, "image_url": f.image_path, "perception": src,
                 "detections": [d.model_dump() for d in dets]}
        if self.conn is not None:
            index.write_frame(self.conn, frame)
            for _, a in changed_alerts.values():
                index.write_alert(self.conn, a.model_dump())

        # 9 rolling memory
        self._window += new_events
        self._window_alerts += [a for s, a in changed_alerts.values() if s == "new"]
        self.frames_processed += 1
        summary = None
        if self.frames_processed % SUMMARY_EVERY == 0:
            summary = self._flush_window(f.ts)
        self.latency_ms.append((time.perf_counter() - t0) * 1000)
        return {"frame": frame, "events": new_events,
                "alerts": [{**a.model_dump(), "change": s} for s, a in changed_alerts.values()],
                "summary": summary}

    def _flush_window(self, to_ts: str) -> dict | None:
        if not self._window_start:
            return None
        text = window_summary(self._window, self._window_alerts, self._window_start, to_ts)
        s = {"scope": "window", "from_ts": self._window_start, "to_ts": to_ts, "text": text}
        if self.conn is not None:
            index.write_summary(self.conn, self.run_id, "window", self._window_start, to_ts, text)
        self._window, self._window_alerts, self._window_start = [], [], None
        return s

    def entities(self) -> list[dict]:
        return [e.to_dict(self.run_id) for e in self.tracker.entities]

    def finish(self) -> dict:
        if self._window:
            self._flush_window(self.last_ts)
        ents = self.entities()
        alerts = [a.model_dump() for a in self.alerts.alerts]
        one, para = run_summary(self.prop.name, ents, alerts, self.first_ts or "", self.last_ts or "")
        one_final, src = llm_polish(one, para, self.use_llm)
        stats = {"frames": self.frames_processed, "entities": len(ents), "alerts": len(alerts),
                 "events": len(self.event_log), "perception": self.perception_sources,
                 "suppressed": [s.__dict__ for s in self.rules.suppressed][:50],
                 "llm_calls": self.analyst.llm_calls, "summary_source": src,
                 "p50_ms": round(sorted(self.latency_ms)[len(self.latency_ms) // 2], 2) if self.latency_ms else 0,
                 "start": self.first_ts, "end": self.last_ts}
        if self.conn is not None:
            for e in ents:
                index.write_entity(self.conn, e)
            index.write_summary(self.conn, self.run_id, "run", self.first_ts, self.last_ts, para)
            index.write_summary(self.conn, self.run_id, "sentence", self.first_ts, self.last_ts, one_final)
            index.write_run(self.conn, {"run_id": self.run_id, "scenario_id": self.scenario_id, "mode": self.mode,
                                        "title": self.title, "started_at": self.first_ts, "stats": stats})
            self.conn.commit()
        return {"one_sentence": one_final, "paragraph": para, "stats": stats, "entities": ents, "alerts": alerts}


# ----------------------------------------------------------------------
def load_scenario(path: str | Path) -> dict:
    return yaml.safe_load(Path(path).read_text())


def scenario_frames(sc: dict) -> list[FrameInput]:
    """Expand a scenario YAML into FrameInputs (fills timestamps from start + interval)."""
    from datetime import timedelta
    prop = load_property()
    start = parse_ts(sc["start"])
    interval = sc.get("interval_s", 60)
    out = []
    last_tel: dict = {}
    prev = None
    for i, fr in enumerate(sc["frames"]):
        if "t" in fr:
            hh, mm, *ss = [int(x) for x in str(fr["t"]).split(":")]
            ts = start.replace(hour=hh, minute=mm, second=ss[0] if ss else 0)
            while ts < (prev or start):
                ts += timedelta(days=1)
        else:
            ts = prev + timedelta(seconds=interval) if prev else start
        prev = ts
        tel = fr.get("telemetry", "inherit")
        if tel == "inherit":
            tel_obj = Telemetry(**last_tel) if last_tel else None
        elif tel is None:
            tel_obj = None
        else:
            last_tel = {**last_tel, **tel}
            z = prop.zones.get(last_tel.get("zone") or "")
            if z and "lat" not in tel:
                last_tel["lat"], last_tel["lon"] = z["lat"], z["lon"]
            tel_obj = Telemetry(**last_tel)
        dets = None
        if "detections" in fr:
            dets = [Detection(**d) for d in fr["detections"]]
        out.append(FrameInput(seq=i + 1, ts=ts.isoformat(), description=fr.get("description"),
                              caption=fr.get("caption"), image_path=fr.get("image"), telemetry=tel_obj,
                              source=fr.get("source", "text"), detections=dets,
                              camera=fr.get("camera")))
    return out


def run_scenario(sc: dict, conn=None, mode: str = "agent", use_llm: bool = False, run_id: str | None = None) -> dict:
    run_id = run_id or f"{sc['id']}.{mode}"
    if conn is not None:
        index.delete_run(conn, run_id)
    s = AgentSession(run_id, sc["id"], sc.get("title", sc["id"]), conn=conn, mode=mode, use_llm=use_llm)
    frames = []
    for f in scenario_frames(sc):
        frames.append(s.process(f))
    result = s.finish()
    result["run_id"] = run_id
    result["frames"] = frames
    result["events"] = s.event_log
    return result


if __name__ == "__main__":  # python -m agent.pipeline scenarios/03_night_loiter.yaml
    import sys
    sc = load_scenario(sys.argv[1])
    r = run_scenario(sc)
    for e in r["events"]:
        print("LOG  ", e["log_text"])
    for a in r["alerts"]:
        print("ALERT", a["severity"].ljust(8), a["text"], "|", a["recommendation"])
    print("SUMMARY", r["one_sentence"])
    print(hhmm(r["stats"]["start"]), "→", hhmm(r["stats"]["end"]), r["stats"]["frames"], "frames")
