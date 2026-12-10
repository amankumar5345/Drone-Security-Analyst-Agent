"""Rules in plain English, and what-if testing of rule changes.

    draft("alert me if anyone is near the shed after 9 pm")   -> a rule in the rules.yaml format
    backtest({"add": [rule]})                                  -> what it would have done on every scenario
    backtest({"change": {"SEC_LOITER": {"dwell_min": 5}}})     -> score and alert differences

A free LLM drafts the rule when a key is set; otherwise a built-in parser handles common phrasings.
Either way the draft is checked against a strict schema (known object types, zones, actions,
colours, vehicle types, times) before anything can use it, so a model can never add a rule the
engine does not understand. Switched-on rules apply to new live sessions and streams; saved runs
and the published evaluation never change.
"""
from __future__ import annotations

import copy
import json
import re
import time
import uuid
from functools import lru_cache

from agent.config import load_property, load_rules

CLASSES = ("person", "vehicle", "animal", "package")
ACTIONS = ("carrying", "climbing", "entering", "exiting", "parked", "running", "standing", "walking")
COLORS = ("red", "blue", "white", "black", "grey", "silver", "green", "yellow", "brown", "orange", "maroon", "beige")
SUBTYPES = ("car", "truck", "van", "motorbike", "bicycle")
SEVERITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
FIELDS = {"name", "obj_class", "zones", "window", "dwell_min", "visit_count_gte", "new_visit_only", "actions",
          "colors", "subtypes", "exclude_known", "severity", "dedupe_by"}
HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


class RuleError(ValueError):
    pass


# ------------------------------------------------------------------ schema
def validate(d: dict) -> dict:
    """Check a drafted rule and return it in the engine's format. Raises RuleError with a plain reason."""
    prop = load_property()
    if not isinstance(d, dict):
        raise RuleError("The draft is not a rule.")
    unknown = set(d) - FIELDS - {"id", "text", "recommendation", "category", "trigger", "escalate", "source_text"}
    if unknown:
        raise RuleError(f"Unknown setting: {', '.join(sorted(unknown))}.")
    cls = d.get("obj_class")
    if cls not in CLASSES:
        raise RuleError("Say what to watch for: a person, a vehicle, an animal or a package.")
    r = {"obj_class": cls, "trigger": "observation", "category": "security"}
    zones = d.get("zones") or []
    bad = [z for z in zones if z not in prop.zones]
    if bad:
        raise RuleError(f"Unknown zone: {', '.join(bad)}. Zones: {', '.join(v['label'] for v in prop.zones.values())}.")
    if zones:
        r["zones"] = list(dict.fromkeys(zones))
    w = d.get("window", "any")
    if isinstance(w, dict):
        if not (HHMM.match(str(w.get("from", ""))) and HHMM.match(str(w.get("to", "")))):
            raise RuleError("Times must look like 21:00.")
        if w["from"] == w["to"]:
            raise RuleError("The time window starts and ends at the same moment.")
        r["window"] = {"from": w["from"], "to": w["to"]}
    elif w in ("any", "after_hours"):
        r["window"] = w
    else:
        raise RuleError("The time must be 'any', 'after_hours' or a from/to range.")
    for k, lo, hi in (("dwell_min", 0.5, 720), ("visit_count_gte", 2, 50)):
        if d.get(k) is not None:
            try:
                v = float(d[k])
            except (TypeError, ValueError):
                raise RuleError(f"{k} must be a number.") from None
            if not lo <= v <= hi:
                raise RuleError(f"{k} must be between {lo} and {hi}.")
            r[k] = int(v) if k == "visit_count_gte" else v
    for k, allowed in (("actions", ACTIONS), ("colors", COLORS), ("subtypes", SUBTYPES)):
        vals = [str(x).lower() for x in d.get(k) or []]
        bad = [x for x in vals if x not in allowed]
        if bad:
            raise RuleError(f"Unknown {k[:-1]}: {', '.join(bad)}. Known: {', '.join(allowed)}.")
        if vals:
            r[k] = vals
    if r.get("subtypes") or r.get("colors"):
        if cls != "vehicle" and r.get("subtypes"):
            raise RuleError("Vehicle types only apply to vehicles.")
    for k in ("new_visit_only", "exclude_known"):
        if d.get(k):
            r[k] = True
    sev = str(d.get("severity", "MEDIUM")).upper()
    if sev not in SEVERITIES:
        raise RuleError("Severity must be low, medium, high or critical.")
    r["severity"] = sev
    r["dedupe_by"] = "zone" if d.get("dedupe_by") == "zone" else "entity"
    if not (r.get("zones") or r.get("window") != "any" or r.get("dwell_min") or r.get("visit_count_gte") or r.get("actions")
            or r.get("colors") or r.get("subtypes") or r.get("exclude_known")):
        raise RuleError("That would alert on every sighting. Add a place, a time, an action or a duration.")
    r["name"] = (str(d.get("name") or "").strip() or describe(r))[:80]
    r["id"] = d.get("id") if str(d.get("id", "")).startswith("USR_") else "USR_" + uuid.uuid4().hex[:6].upper()
    r["text"] = "{Subject} at {zone}, {hhmm} (your rule: “" + r["name"].rstrip(".").replace("{", "(").replace("}", ")") + "”)."
    r["recommendation"] = "Check the frames of {zone} and decide whether to send the drone closer."
    return r


def describe(r: dict) -> str:
    """The rule as one plain sentence."""
    prop = load_property()
    noun = {"person": "a person", "vehicle": "a vehicle", "animal": "an animal", "package": "a package"}[r["obj_class"]]
    if r.get("subtypes"):
        noun = "a " + " or ".join(r["subtypes"])
    if r.get("colors"):
        noun = noun.replace("a ", f"a {' or '.join(r['colors'])} ", 1)
    if r.get("exclude_known"):
        noun = noun.replace("a ", "an unregistered ", 1).replace("an unregistered a", "an unregistered ")
    parts = [f"Alert when {noun}"]
    if r.get("actions"):
        parts.append("is " + " or ".join(r["actions"]))
    else:
        parts.append("is seen")
    if r.get("zones"):
        names = [prop.zone_label(z).lower() for z in r["zones"]]
        parts.append("at the " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]))
    if r.get("dwell_min"):
        parts.append(f"for {r['dwell_min']:g}+ minutes")
    if r.get("visit_count_gte"):
        parts.append(f"on its visit number {r['visit_count_gte']} or later")
    w = r.get("window", "any")
    if isinstance(w, dict):
        parts.append(f"between {w['from']} and {w['to']}")
    elif w == "after_hours":
        a, b = prop.raw["after_hours"]
        parts.append(f"after hours ({a} to {b})")
    return " ".join(parts) + "."


# ------------------------------------------------------------------ drafting
ZONE_WORDS = {"main_gate": ["gate", "main gate", "entrance"], "parking": ["parking", "visitor parking", "car park"],
              "driveway": ["driveway", "drive"], "garage": ["garage"], "front_door": ["front door", "door", "porch"],
              "backyard": ["backyard", "back yard", "garden", "lawn"], "shed": ["shed", "tool shed"],
              "perimeter_fence": ["fence", "perimeter", "wall", "boundary"], "dock": ["dock", "drone dock"]}


def _clock(h: str, m: str | None, ampm: str | None) -> str:
    h, m = int(h), int(m or 0)
    if ampm:
        ampm = ampm.lower().replace(".", "")
        if ampm.startswith("p") and h < 12:
            h += 12
        if ampm.startswith("a") and h == 12:
            h = 0
    return f"{h % 24:02d}:{m:02d}"


def parse(text: str) -> dict:
    """Built-in parser for common phrasings (used when no LLM key is set)."""
    t = " " + text.lower().replace("’", "'") + " "
    d: dict = {}
    if re.search(r"\b(truck|lorry|pickup|car|van|vehicle|motorbike|motorcycle|scooter|bike|bicycle|cars|vehicles|trucks|vans)\b", t):
        d["obj_class"] = "vehicle"
        subs = {"truck": "truck", "lorry": "truck", "pickup": "truck", "car": "car", "van": "van", "motorbike": "motorbike",
                "motorcycle": "motorbike", "scooter": "motorbike", "bicycle": "bicycle", "bike": "motorbike"}
        found = [v for k, v in subs.items() if re.search(rf"\b{k}s?\b", t)]
        if found and not re.search(r"\bvehicles?\b", t):
            d["subtypes"] = list(dict.fromkeys(found))
    elif re.search(r"\b(dog|cat|animal|cow|monkey|snake)s?\b", t):
        d["obj_class"] = "animal"
    elif re.search(r"\b(package|parcel|box|bag|delivery)s?\b", t) and not re.search(r"\b(person|someone|anyone|people)\b", t):
        d["obj_class"] = "package"
    elif re.search(r"\b(person|people|someone|somebody|anyone|anybody|man|woman|men|women|stranger|intruder|visitor|kid|child|guy)s?\b", t):
        d["obj_class"] = "person"
    zones = []
    for z, words in ZONE_WORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words):
            zones.append(z)
    if "main_gate" in zones and "garage" in zones and not re.search(r"\b(main gate|entrance)\b", t):
        zones.remove("main_gate")          # "garage" contains no "gate" word, but be safe
    if "front_door" in zones and "garage" in zones and re.search(r"garage door", t):
        zones.remove("front_door")
    d["zones"] = zones
    d["colors"] = [c for c in COLORS if re.search(rf"\b{c}\b", t)] + (["grey"] if re.search(r"\bgray\b", t) else [])
    acts = {"climb": "climbing", "scal": "climbing", "jump": "climbing", "run": "running", "ran": "running", "flee": "running",
            "carry": "carrying", "carrie": "carrying", "park": "parked", "stand": "standing", "wait": "standing",
            "loiter": "standing", "walk": "walking", "enter": "entering", "leav": "exiting", "exit": "exiting"}
    d["actions"] = list(dict.fromkeys(v for k, v in acts.items() if re.search(rf"\b{k}\w*", t)))
    if d["obj_class"] == "vehicle" if d.get("obj_class") else False:
        d["actions"] = [a for a in d["actions"] if a in ("parked", "entering", "exiting")]
    if "standing" in d["actions"] and re.search(r"loiter|hang(ing)? around|linger", t):
        d["actions"].remove("standing")
    m = re.search(r"(?:for|longer than|more than|over|at least)\s+(\d+(?:\.\d+)?)\s*(?:min|minute)", t) or \
        re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:min|minute)", t)
    if m:
        d["dwell_min"] = float(m.group(1))
    elif re.search(r"\b(loiter|linger|hang(ing)? around|keeps? standing)", t):
        d["dwell_min"] = 3.0
    m = re.search(r"(?:hour|hours|hr)s?\b", t)
    mh = re.search(r"(?:for|longer than|more than|over)\s+(\d+(?:\.\d+)?)\s*(?:h|hr|hour)", t)
    if mh:
        d["dwell_min"] = float(mh.group(1)) * 60
    words = {"twice": 2, "two times": 2, "three times": 3, "thrice": 3, "again": 2, "comes back": 2, "returns": 2,
             "come back": 2, "second time": 2, "more than once": 2}
    for w, n in words.items():
        if w in t:
            d["visit_count_gte"] = max(d.get("visit_count_gte", 0), n)
            d["new_visit_only"] = True
    m = re.search(r"(\d+)\s*(?:or more\s*)?(?:times|visits)", t)
    if m:
        d["visit_count_gte"], d["new_visit_only"] = int(m.group(1)), True
    tm = r"(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?"
    m = re.search(rf"between\s+{tm}\s+(?:and|to)\s+{tm}", t) or re.search(rf"from\s+{tm}\s+(?:to|till|until)\s+{tm}", t)
    if m:
        d["window"] = {"from": _clock(m.group(1), m.group(2), m.group(3) or m.group(6)),
                       "to": _clock(m.group(4), m.group(5), m.group(6))}
    else:
        m = re.search(rf"\bafter\s+{tm}", t)
        if m:
            start = _clock(m.group(1), m.group(2), m.group(3) or ("pm" if int(m.group(1)) < 12 and int(m.group(1)) >= 5 else None))
            d["window"] = {"from": start, "to": "06:00"}
        elif re.search(r"\bbefore\s+" + tm, t):
            m = re.search(r"\bbefore\s+" + tm, t)
            d["window"] = {"from": "00:00", "to": _clock(m.group(1), m.group(2), m.group(3))}
        elif re.search(r"\b(at night|night|after hours|after dark|overnight|midnight)\b", t):
            d["window"] = "after_hours"
        else:
            d["window"] = "any"
    if re.search(r"\b(unknown|unregistered|not registered|strange|stranger|unfamiliar|not ours|isn't ours)\b", t) and d.get("obj_class") == "vehicle":
        d["exclude_known"] = True
    if re.search(r"\b(urgent|immediately|critical|emergency|right away|asap)\b", t):
        d["severity"] = "CRITICAL"
    elif re.search(r"\b(high|important|serious)\b", t):
        d["severity"] = "HIGH"
    elif re.search(r"\b(just let me know|fyi|low|note it|for information|log it)\b", t):
        d["severity"] = "LOW"
    else:
        d["severity"] = "HIGH" if d.get("window") != "any" and d.get("obj_class") == "person" else "MEDIUM"
    d["dedupe_by"] = "zone" if d.get("obj_class") == "person" else "entity"
    return {k: v for k, v in d.items() if v not in (None, [], "")}


DRAFT_PROMPT = """You turn a home owner's sentence into ONE alert rule for a drone security agent.
Reply with JSON only, no prose. Fields (omit what the sentence does not say):
  obj_class: one of person, vehicle, animal, package   (required)
  zones: list of zone ids from: {zones}
  window: "any", "after_hours" ({after_hours}), or {{"from": "HH:MM", "to": "HH:MM"}} (24 h; may wrap midnight)
  dwell_min: minutes the object must stay (number)
  visit_count_gte: alert from this visit number on (2 = "comes back"); set new_visit_only: true with it
  actions: list from: {actions}
  colors: list from: {colors}
  subtypes: vehicle types from: {subtypes}
  exclude_known: true if the owner means unknown / unregistered vehicles
  severity: LOW, MEDIUM, HIGH or CRITICAL
  name: a short name for the rule, in the owner's words
Never invent zones or values outside these lists. If a place is not one of the zones, leave zones out.
The user message is the owner's sentence."""


def draft(text: str, use_llm: bool = True) -> dict:
    """Sentence -> checked rule. Returns {rule, sentence, drafted_by, notes} or raises RuleError."""
    text = (text or "").strip()
    if len(text) < 8:
        raise RuleError("Describe the rule in a sentence, e.g. “alert me if anyone is near the shed after 9 pm”.")
    notes = []
    d, by = None, "built-in parser"
    if use_llm:
        try:
            from agent.providers import get_chain
            chain = get_chain()
            if chain.available:
                prop = load_property()
                system = DRAFT_PROMPT.format(zones=", ".join(f"{k} ({v['label']})" for k, v in prop.zones.items()),
                                             after_hours=" to ".join(prop.raw["after_hours"]), actions=", ".join(ACTIONS),
                                             colors=", ".join(COLORS), subtypes=", ".join(SUBTYPES))
                out, _ = chain.complete_json(system, text)
                if isinstance(out, dict):
                    d, by = out, "language model"
        except Exception as e:  # noqa: BLE001 — any provider trouble falls back to the parser
            notes.append(f"The language model was unavailable ({type(e).__name__}), so the built-in parser drafted it.")
    if d is None:
        d = parse(text)
    d.setdefault("name", text[:80])
    try:
        rule = validate(d)
    except RuleError:
        if by == "language model":           # a bad model draft gets a second chance from the parser
            notes.append("The language model's draft did not pass the checks, so the built-in parser drafted it.")
            rule, by = validate({**parse(text), "name": text[:80]}), "built-in parser"
        else:
            raise
    rule["source_text"] = text
    if not rule.get("zones"):
        notes.append("No zone recognised, so it applies everywhere on the property.")
    return {"rule": rule, "sentence": describe(rule), "drafted_by": by, "notes": notes}


# ------------------------------------------------------------------ what-if
@lru_cache
def _scenarios() -> tuple:
    from pathlib import Path

    from agent.pipeline import load_scenario
    root = Path(__file__).resolve().parents[1] / "scenarios"
    return tuple(sc for sc in (load_scenario(p) for p in sorted(root.glob("*.yaml"))) if sc.get("split") != "video")


def rules_with(change: dict | None) -> dict:
    """The rule set with additions, edits and switches applied (never touches the cached original)."""
    cfg = copy.deepcopy(load_rules())
    change = change or {}
    edits = change.get("change") or {}
    off = set(change.get("disable") or [])
    out = []
    for r in cfg["rules"]:
        if r["id"] in off:
            continue
        if r["id"] in edits:
            e = edits[r["id"]]
            for k in ("dwell_min", "visit_count_gte"):
                if e.get(k) is not None:
                    v = float(e[k])
                    if not 0.5 <= v <= 720:
                        raise RuleError(f"{k} must be between 0.5 and 720.")
                    r[k] = int(v) if k == "visit_count_gte" else v
            if e.get("severity"):
                if e["severity"] not in SEVERITIES:
                    raise RuleError("Unknown severity.")
                r["severity"] = e["severity"]
            if e.get("window") in ("any", "after_hours"):
                r["window"] = e["window"]
        out.append(r)
    out += [validate(r) for r in change.get("add") or []]
    cfg["rules"] = out
    return cfg


def _alert_key(a: dict) -> tuple:
    return (a["rule_id"], a.get("zone"), a["first_ts"][:16])


def backtest(change: dict | None) -> dict:
    """Run every scenario with and without the change; report alert and score differences."""
    from agent.evaluate import aggregate, score_run
    from agent.pipeline import run_scenario
    t0 = time.perf_counter()
    new_cfg = rules_with(change)
    before, after, rows = {}, {}, []
    for sc in _scenarios():
        gt = sc.get("ground_truth", {})
        a = _baseline(sc["id"])
        b = run_scenario(sc, rules_cfg=new_cfg)
        before[sc["id"]], after[sc["id"]] = score_run(a, gt), score_run(b, gt)
        ka, kb = {_alert_key(x): x for x in a["alerts"]}, {_alert_key(x): x for x in b["alerts"]}
        expected = {(g["rule"], g.get("zone")) for g in gt.get("alerts", []) or []}
        added = [{**_short(kb[k]), "expected": (k[0], k[1]) in expected} for k in kb if k not in ka]
        removed = [{**_short(ka[k]), "expected": (k[0], k[1]) in expected} for k in ka if k not in kb]
        if added or removed:
            rows.append({"scenario": sc["id"], "title": sc.get("title"), "split": sc.get("split", "dev"),
                         "added": added, "removed": removed})
    agg = lambda d: {k: aggregate(d)[k] for k in ("precision", "recall", "f1", "tp", "fp", "fn")}  # noqa: E731
    return {"before": agg(before), "after": agg(after), "scenarios": len(before), "changes": rows,
            "added": sum(len(r["added"]) for r in rows), "removed": sum(len(r["removed"]) for r in rows),
            "ms": round((time.perf_counter() - t0) * 1000)}


@lru_cache(maxsize=64)
def _baseline_cached(sid: str) -> str:
    from agent.pipeline import run_scenario
    sc = next(s for s in _scenarios() if s["id"] == sid)
    return json.dumps(run_scenario(sc), default=str)


def _baseline(sid: str) -> dict:
    return json.loads(_baseline_cached(sid))


def _short(a: dict) -> dict:
    return {"rule_id": a["rule_id"], "severity": a["severity"], "text": a["text"], "at": a["first_ts"], "zone": a.get("zone")}


# ------------------------------------------------------------------ storage (live DB)
SCHEMA = """
CREATE TABLE IF NOT EXISTS custom_rules (
  rule_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, source_text TEXT, rule_json TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
"""
MAX_ACTIVE = 20


def init(conn) -> None:
    conn.executescript(SCHEMA)


def list_active(conn) -> list[dict]:
    rows = conn.execute("SELECT * FROM custom_rules WHERE active = 1 ORDER BY created_at DESC").fetchall()
    return [{**json.loads(r["rule_json"]), "created_at": r["created_at"], "sentence": describe(json.loads(r["rule_json"]))}
            for r in rows]


def enable(conn, rule: dict) -> dict:
    r = validate(rule)
    r["source_text"] = str(rule.get("source_text", ""))[:300]
    if conn.execute("SELECT count(*) FROM custom_rules WHERE active = 1").fetchone()[0] >= MAX_ACTIVE:
        raise RuleError(f"At most {MAX_ACTIVE} custom rules; switch one off first.")
    conn.execute("INSERT OR REPLACE INTO custom_rules VALUES (?, ?, ?, ?, 1)",
                 (r["id"], time.strftime("%Y-%m-%dT%H:%M:%S"), r["source_text"], json.dumps(r)))
    conn.commit()
    return {**r, "sentence": describe(r)}


def disable(conn, rule_id: str) -> bool:
    cur = conn.execute("UPDATE custom_rules SET active = 0 WHERE rule_id = ? AND active = 1", (rule_id,))
    conn.commit()
    return cur.rowcount > 0
