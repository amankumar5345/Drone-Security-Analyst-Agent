"""LLM-only baseline for the three-way experiment (rules vs LLM-only vs hybrid).

The model reads the run in windows of frames, carries its own short notes forward as memory,
and decides the alerts itself from a list of rule names. No tracker, no rules engine.
Outputs are cached, so the experiment costs nothing to re-run.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import timedelta

from agent.cache import JsonlCache
from agent.config import env, load_property, load_rules, parse_ts
from agent.pipeline import scenario_frames
from agent.providers import AllProvidersFailed, get_chain

log = logging.getLogger("vigil.llm_only")
PROMPT_VERSION = "l1"
WINDOW = 6

SYSTEM = """You are the only decision-maker in a drone security system watching one property.
You get a window of frames (time, zone the drone looks at, telemetry, description) and your own notes
from earlier windows. Decide which alerts to raise in THIS window.

Rules you may raise (use these ids exactly):
{rules}

Property: after hours is {after_hours}. Restricted zones at night: {restricted}.
Registered vehicles (never alert on them): {allow}.

Return JSON only:
{{"alerts": [{{"rule": "RULE_ID", "zone": "zone_id or null", "time": "HH:MM", "text": "short alert"}}],
  "notes": "max 60 words: who/what is on site, since when, visit counts, anything to remember"}}
Raise each incident once; do not repeat an alert you already raised (check your notes)."""


def _system() -> str:
    prop = load_property()
    rules = "\n".join(f"- {r['id']}: {r['text']}" + (f" (after {r['dwell_min']} min)" if r.get("dwell_min") else "")
                      + (" (after hours only)" if r.get("window") == "after_hours" else "") for r in load_rules()["rules"])
    return SYSTEM.format(rules=rules, after_hours=" to ".join(prop.raw["after_hours"]),
                         restricted=", ".join(k for k, v in prop.zones.items() if v.get("restricted")),
                         allow="; ".join(a["label"] for a in prop.raw.get("allowlist", [])))


def run_llm_only(sc: dict) -> dict:
    chain = get_chain()
    if not chain.available:
        raise AllProvidersFailed("no LLM configured")
    cache = JsonlCache("llm_only")
    frames = scenario_frames(sc)
    system = _system()
    spacing = float(env("LLM_ONLY_SPACING_S", "4"))
    notes, alerts, calls = "", [], 0
    for w in range(0, len(frames), WINDOW):
        chunk = frames[w:w + WINDOW]
        lines = []
        for f in chunk:
            t = f.telemetry
            tel = f"zone={t.zone} alt={t.alt_m} battery={t.battery_pct} state={t.drone_state}" if t else "NO TELEMETRY"
            lines.append(f"{f.ts[11:16]} | {tel} | {f.description}")
        user = f"Your notes so far: {notes or 'none'}\n\nFrames:\n" + "\n".join(lines)
        key = JsonlCache.key("llm_only", PROMPT_VERSION, chain.providers[0].model, system, user)
        data = cache.get(key)
        if data is None:
            data, _ = chain.complete_json(system, user)
            cache.put(key, data)
            calls += 1
            time.sleep(spacing)
        notes = str(data.get("notes", ""))[:600]
        for a in data.get("alerts", []) or []:
            if not isinstance(a, dict) or not a.get("rule"):
                continue
            hh = str(a.get("time") or chunk[0].ts[11:16])[:5]
            base = parse_ts(chunk[0].ts)
            ts = base.replace(hour=int(hh[:2]), minute=int(hh[3:5])) if hh[2:3] == ":" else base
            if ts < base - timedelta(hours=12):
                ts += timedelta(days=1)
            dup = any(x["rule_id"] == a["rule"] and x.get("zone") == a.get("zone")
                      and abs((parse_ts(x["first_ts"]) - ts).total_seconds()) <= 600 for x in alerts)
            if not dup:
                alerts.append({"alert_id": f"{sc['id']}/L{len(alerts) + 1:02d}", "rule_id": a["rule"], "zone": a.get("zone"),
                               "first_ts": ts.isoformat(), "text": str(a.get("text", ""))[:200], "severity": "MEDIUM"})
    return {"alerts": alerts, "entities": [], "stats": {"start": frames[0].ts, "end": frames[-1].ts, "llm_calls": calls,
                                                        "p50_ms": 0}, "notes": notes}


def to_json(r: dict) -> str:
    return json.dumps(r, default=str)
