"""Episodic memory: rolling window summaries -> run summary -> one-sentence summary.

Summaries are written from the event log, not from raw frames, so their cost stays flat
however long the video is (hierarchical summarisation).
"""
from __future__ import annotations

import logging
from collections import Counter

from agent.cache import JsonlCache
from agent.config import hhmm
from agent.providers import AllProvidersFailed, get_chain
from agent.schemas import SEVERITY_ORDER

log = logging.getLogger("vigil.memory")


def window_summary(events: list[dict], alerts_new: list, from_ts: str, to_ts: str) -> str:
    kinds = Counter(e["kind"] for e in events)
    seen = [e for e in events if e["kind"] in ("FIRST_SEEN", "RETURNED")]
    bits = []
    if seen:
        labels = Counter(e["label"] for e in seen)
        bits.append(", ".join(f"{lbl}{' ×' + str(n) if n > 1 else ''}" for lbl, n in labels.items()) + " arrived")
    dwell = [e for e in events if e["kind"] == "DWELL"]
    if dwell:
        d = max(dwell, key=lambda e: e.get("data", {}).get("dwell_min", 0))
        bits.append(f"{d['label']} lingered {int(d['data']['dwell_min'])} min")
    if kinds.get("EXITED"):
        bits.append(f"{kinds['EXITED']} left")
    tele = [e for e in events if e["kind"] in ("BATTERY_LOW", "BATTERY_CRITICAL", "TELEMETRY_GAP",
                                              "GEOFENCE_BREACH", "ALTITUDE_OUT_OF_BAND")]
    if tele:
        bits.append("drone issue: " + ", ".join(sorted({e["kind"].replace("_", " ").lower() for e in tele})))
    if alerts_new:
        bits.append(f"{len(alerts_new)} alert{'s' if len(alerts_new) > 1 else ''} raised")
    body = "; ".join(bits) if bits else "quiet, nothing of note"
    return f"{hhmm(from_ts)}–{hhmm(to_ts)}: {body}."


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def run_summary(prop_name: str, entities: list[dict], alerts: list[dict], start: str, end: str) -> tuple[str, str]:
    """Returns (one_sentence, paragraph). Deterministic."""
    vehicles = [e for e in entities if e["obj_class"] == "vehicle"]
    people = [e for e in entities if e["obj_class"] == "person"]
    hazards = [e for e in entities if e["obj_class"] in ("fire", "smoke")]
    parts = []
    if vehicles:
        if len(vehicles) <= 3:
            v_desc = ", ".join(f"{e['label']}{' ×' + str(e['visit_count']) + ' visits' if e['visit_count'] > 1 else ''}"
                               for e in vehicles)
        else:   # many vehicles (real footage): group by description
            groups = Counter(e["label"].lower() for e in vehicles).most_common(3)
            v_desc = ", ".join(f"{n} {lbl}{'s' if n > 1 else ''}" for lbl, n in groups) + (", and others" if len(groups) < len(set(e["label"] for e in vehicles)) else "")
        parts.append(f"{_plural(len(vehicles), 'vehicle')} ({v_desc})")
    if people:
        parts.append(_plural(len(people), "person") if len(people) == 1 else f"{len(people)} people")
    seen = " and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else (parts[0] if parts else "")
    if hazards:
        hz = " and ".join(sorted({e["label"].lower() for e in hazards}))
        seen = f"{seen}, plus {hz}" if seen else hz
    if not seen:
        seen = "no people or vehicles"
    if alerts:
        top = max(alerts, key=lambda a: (SEVERITY_ORDER.index(a["severity"]), -len(a["first_ts"])))
        first = top["text"].split(" — ")[0].rstrip(".")
        alert_part = (f"it raised {_plural(len(alerts), 'alert')}" + ("" if len(alerts) == 1 else f", the most serious {top['severity'].lower()}") +
                      f": “{first}”" + ("" if len(alerts) > 1 else f" ({top['severity'].lower()})"))
    else:
        alert_part = "nothing needed an alert"
    a, b = hhmm(start), hhmm(end)
    if start and end and a == b:            # a short clip: show seconds
        a, b = start[11:19], end[11:19]
    one = f"Between {a} and {b} Vigil watched {prop_name} and {'saw' if seen.startswith('no ') else 'tracked'} {seen}; {alert_part}."
    para_bits = [one]
    sev = Counter(a["severity"] for a in alerts)
    if alerts:
        para_bits.append("Alerts by severity: " + ", ".join(f"{k} {sev[k]}" for k in reversed(SEVERITY_ORDER) if sev.get(k)) + ".")
    known = [e for e in entities if e.get("known")]
    if known:
        para_bits.append("Registered vehicles seen (no alerts): " + ", ".join(e["known_label"] for e in known) + ".")
    return one, " ".join(para_bits)


def llm_polish(one_sentence: str, facts: str, use_llm: bool) -> tuple[str, str]:
    """Optionally rewrite the summary with the LLM (cached). Returns (text, source)."""
    if not use_llm:
        return one_sentence, "template"
    chain = get_chain()
    cache = JsonlCache("summary")
    key = JsonlCache.key("summary", "s1", facts)
    data = cache.get(key)
    if data is None and chain.available:
        try:
            data, _ = chain.complete_json(
                "Rewrite this drone security summary as ONE vivid but factual sentence (max 40 words). "
                "Keep every number and time. Return JSON {\"sentence\": \"...\"}.", facts)
            cache.put(key, data)
        except (AllProvidersFailed, ValueError) as e:
            log.warning("summary LLM failed: %s", e)
    if isinstance(data, dict) and data.get("sentence"):
        return data["sentence"], "llm"
    return one_sentence, "template"
