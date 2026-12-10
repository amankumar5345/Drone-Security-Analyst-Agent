"""Deterministic Q&A when no LLM is available: intent router -> the same tools -> templated answer."""
from __future__ import annotations

import re

from agent.qa import guide
from agent.qa.tools import call_tool

OBJ_WORDS = r"(trucks?|cars?|vans?|vehicles?|people|persons?|person|man|men|bikes?|scooters?|motorbikes?|dogs?|animals?|packages?|parcels?|smoke|fire|f150|innova|swift|hoodie)"
COLOR = r"(red|blue|white|black|grey|gray|silver|green|yellow)"


def _times(q: str) -> tuple[str | None, str | None]:
    t = re.findall(r"\b(\d{1,2}:\d{2})\b", q)
    if "midnight" in q:
        return "23:30", "00:30"
    if re.search(r"\b(night|after hours|after dark)\b", q):
        return "22:00", "05:00"
    if len(t) >= 2:
        return t[0], t[1]
    if len(t) == 1:
        if re.search(r"\b(after|since)\b", q):
            return t[0], None
        if re.search(r"\bbefore\b", q):
            return None, t[0]
        h, m = (int(x) for x in t[0].split(":"))
        return f"{h:02d}:{max(m - 5, 0):02d}", f"{h:02d}:{min(m + 5, 59):02d}"
    return None, None


def answer(conn, run_id: str, question: str) -> dict:
    q = question.lower().strip()
    cites: list[str] = []

    # a question about Vigil itself (how to use it, its models, the website): answer from the guide
    if guide.is_app_question(q):
        g = guide.answer(q)
        if g:
            return g

    has_scope = bool(re.search(r"\b(gate|garage|driveway|backyard|shed|fence|door|parking|\d{1,2}:\d{2}|midnight)\b", q))
    if re.search(r"\b(summar|what happened|overview|recap)", q) and not has_scope:
        s = call_tool(conn, run_id, "get_summary", {})["summaries"]
        sent = next((x["text"] for x in s if x["scope"] == "sentence"), "")
        para = next((x["text"] for x in s if x["scope"] == "run"), "")
        return {"answer": sent if sent in para else f"{sent} {para}", "citations": [], "tools": ["get_summary"]}

    if re.search(r"\b(unusual|out of the ordinary|odd|strange|abnormal|routine|normally|not normal)\b", q):
        un = call_tool(conn, run_id, "list_unusual", {})["unusual"]
        if not un:
            return {"answer": "Nothing was out of the ordinary: every sighting fits the routine learned from the last four weeks.",
                    "citations": [], "tools": ["list_unusual"]}
        lines = [f"{u['time']}: {u['text']}" for u in un]
        return {"answer": f"{len(un)} sighting{'s' if len(un) > 1 else ''} out of the usual routine (context only; alerts are decided by the rules):\n"
                + "\n".join(lines), "citations": [u["frame_id"] for u in un][:5], "tools": ["list_unusual"]}

    if re.search(r"\balerts?\b|\bwarn|\bincident|\bthreat|\bdanger|\bwrong\b", q):
        sev = next((s for s in ("critical", "high", "medium", "low") if s in q), None)
        cat = "safety" if re.search(r"safety|drone|battery", q) else "security" if "security" in q else None
        al = call_tool(conn, run_id, "list_alerts", {"severity": sev, "category": cat})["alerts"]
        if not al:
            return {"answer": "No alerts matched. The agent did not need to raise one.", "citations": [], "tools": ["list_alerts"]}
        lines = [f"{a['time']}, {a['severity'].lower()}: {a['text']} Next step: {a['recommendation']}" for a in al]
        cites = [fid for a in al for fid in a["frame_ids"][:1]]
        return {"answer": f"{len(al)} alert{'s' if len(al) > 1 else ''}:\n" + "\n".join(lines), "citations": cites,
                "tools": ["list_alerts"]}

    if re.search(r"what (objects|things|did you see)|which objects|what was (in|seen)|what did (it|the drone|vigil) see|how many (objects|things)", q):
        c = call_tool(conn, run_id, "count_objects", {})
        parts = []
        for cls, items in c["by_class"].items():
            names = ", ".join(f"{i['label']}{' (' + str(i['visits']) + ' visits)' if i['visits'] > 1 else ''}" for i in items)
            noun = ("people" if cls == "person" else cls + "s") if len(items) > 1 and cls not in ("smoke", "fire") else cls
            parts.append(f"{len(items)} {noun}: {names}")
        ents = call_tool(conn, run_id, "search_entities", {})["entities"]
        cites = [e["visits"][0]["frame_ids"][0] for e in ents if e["visits"] and e["visits"][0]["frame_ids"]][:6]
        body = "; ".join(parts) if parts else "nothing — the scene stayed empty"
        return {"answer": f"Across {c['frames']} frames I tracked {body}.", "citations": cites,
                "tools": ["count_objects", "search_entities"]}

    # word boundaries matter: without them "how many" matches "man"
    m = re.search(rf"\b(?:{COLOR}\s+)?(?:\w+\s+)?{OBJ_WORDS}\b", q)
    scoped = bool(re.search(r"\b(gate|garage|driveway|backyard|shed|fence|door|parking|\d{1,2}:\d{2}|midnight|night)\b", q))
    if m and re.search(r"\bhow many\b", q) and not re.search(r"\bhow many times\b", q) and not scoped:
        word = m.group(2)
        colour = m.group(1)
        cls = ("person" if re.match(r"(people|persons?|person|man|men)$", word) else
               "vehicle" if re.match(r"(trucks?|cars?|vans?|vehicles?|bikes?|scooters?|motorbikes?|f150|innova|swift)$", word) else
               "animal" if re.match(r"(dogs?|animals?)$", word) else None)
        if cls:
            c = call_tool(conn, run_id, "count_objects", {})
            kind = word[:-1] if word.endswith("s") and word not in ("people",) else word
            generic = kind in ("vehicle", "person", "people", "animal", "man", "men")
            if generic and not colour:
                items = c["by_class"].get(cls, [])
            else:                                    # a type or colour: match on what the tracker recorded
                text = " ".join(w for w in (colour, None if generic else kind) if w)
                found = call_tool(conn, run_id, "search_entities", {"text": text})["entities"]
                of_cls = {i["entity_id"] for i in c["by_class"].get(cls, [])}
                items = [{"label": e["label"], "visits": len(e["visits"])} for e in found if e["entity_id"] in of_cls]
            ents = call_tool(conn, run_id, "search_entities", {"text": cls})["entities"]
            cites = [e["visits"][0]["frame_ids"][0] for e in ents if e["visits"] and e["visits"][0]["frame_ids"]][:6]
            one, many = {"person": ("person", "people"), "vehicle": ("vehicle", "vehicles"), "animal": ("animal", "animals")}[cls]
            if not generic:
                one, many = kind, kind + "s"
            what = (colour + " " if colour else "") + (one if len(items) == 1 else many)
            names = ", ".join(i["label"] + (f" ({i['visits']} visits)" if i["visits"] > 1 else "") for i in items[:10])
            more = f", and {len(items) - 10} more" if len(items) > 10 else ""
            body = f"{len(items)} {what}" + (f": {names}{more}" if items else "")
            return {"answer": f"Across {c['frames']} frames I tracked {body}.", "citations": cites,
                    "tools": ["count_objects", "search_entities"]}

    if re.search(r"\b(when|how many times|visits?|come back|came back|return)", q) and m:
        words = " ".join(w for w in (m.group(1), m.group(2)) if w)
        ents = call_tool(conn, run_id, "search_entities", {"text": words})["entities"]
        if not ents:
            ents = call_tool(conn, run_id, "search_entities", {"text": m.group(2)})["entities"]
        if ents:
            lines = []
            for e in ents[:4]:
                v = "; ".join(f"{x['start']}{' to ' + x['end'] if x['end'] else ''} ({', then '.join(z.replace('_', ' ') for z in x['zones'])})"
                              for x in e["visits"])
                lines.append(f"{e['label']}: {len(e['visits'])} visit{'s' if len(e['visits']) > 1 else ''}. {v}"
                             + (" (registered)" if e["known"] else ""))
                cites += [x["frame_ids"][0] for x in e["visits"] if x["frame_ids"]]
            return {"answer": "\n".join(lines), "citations": cites, "tools": ["search_entities"]}

    f, t = _times(q)
    obj = None
    if m:
        obj = " ".join(w for w in (m.group(1), m.group(2)) if w)
    elif re.search(r"\b(who|anyone|somebody|someone)\b", q):
        obj = "person"
    zone = next((z for z, pat in (("main_gate", "gate"), ("garage", "garage"), ("driveway", "driveway"),
                                  ("backyard", "backyard"), ("shed", "shed"), ("perimeter_fence", "fence"),
                                  ("front_door", "door"), ("parking", "parking")) if pat in q), None)
    if obj or f or t or zone:
        res = call_tool(conn, run_id, "search_frames", {"object": obj, "from_ts": f, "to_ts": t, "zone": zone})
        if not res["frames"]:
            what = {"person": "anyone", "people": "anyone"}.get(obj or "", obj or "anything")
            where = f" at the {zone.replace('_', ' ')}" if zone else ""
            when = f" between {f} and {t}" if f and t else f" after {f}" if f else f" before {t}" if t else ""
            return {"answer": f"No frame in this run shows {what}{where}{when}.", "citations": [], "tools": ["search_frames"]}
        lines = [f"{x['time']}  {(x['zone'] or 'unknown').replace('_', ' ')}: {x['description']}" for x in res["frames"][:10]]
        more = f"\n…and {res['total'] - 10} more." if res["total"] > 10 else ""
        return {"answer": f"{res['total']} matching frame{'s' if res['total'] != 1 else ''}:\n" + "\n".join(lines) + more,
                "citations": [x["frame_id"] for x in res["frames"][:10]], "tools": ["search_frames"]}

    words = [w for w in re.findall(r"[a-z]{4,}", q) if w not in {"what", "when", "where", "show", "were", "there", "that", "with", "about", "which", "does"}]
    if words:
        res = call_tool(conn, run_id, "search_frames", {"text": " ".join(words[:3])})
        if res["frames"]:
            lines = [f"{x['time']}  {x['description']}" for x in res["frames"][:8]]
            return {"answer": "Frames mentioning that:\n" + "\n".join(lines),
                    "citations": [x["frame_id"] for x in res["frames"][:8]], "tools": ["search_frames"]}
    g = guide.answer(q)
    if g and guide.search(q, 1)[0]["score"] >= 6:
        return g
    return {"answer": "I can answer questions about this run (what was seen, how many, when, where, which alerts) and about "
                      "Vigil itself (how to use a page, how the models and rules work, settings, limits). Try “How many vehicles "
                      "were seen?”, “What objects were in the video?” or “How do I analyse a drone video?”.", "citations": [], "tools": []}
