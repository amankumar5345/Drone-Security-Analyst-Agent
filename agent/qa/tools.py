"""Tools the Q&A agent may call. Each returns JSON-able data with frame IDs for citations."""
from __future__ import annotations

from agent import index

TOOL_SPECS = [
    {"type": "function", "function": {
        "name": "search_frames",
        "description": "Search indexed frames by time range (HH:MM or ISO), object words (e.g. 'truck', 'blue f150', 'person'), zone, or free text.",
        "parameters": {"type": "object", "properties": {
            "object": {"type": "string"}, "zone": {"type": "string"}, "from_ts": {"type": "string"},
            "to_ts": {"type": "string"}, "text": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "search_entities",
        "description": "List tracked entities (people, vehicles, hazards) with their visit history. Optional class and description filter.",
        "parameters": {"type": "object", "properties": {
            "obj_class": {"type": "string", "enum": ["person", "vehicle", "animal", "package", "fire", "smoke", "other"]},
            "text": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "list_alerts",
        "description": "List alerts raised, optionally by severity (LOW/MEDIUM/HIGH/CRITICAL) or category (security/safety).",
        "parameters": {"type": "object", "properties": {
            "severity": {"type": "string"}, "category": {"type": "string"}}}}},
    {"type": "function", "function": {
        "name": "count_objects",
        "description": "Count every distinct object the agent tracked in this run, grouped by class.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "list_unusual",
        "description": "Sightings the learned routine says are rare for that zone and hour (context, not alerts).",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "search_guide",
        "description": "Search Vigil's own guide: how to use the app and each page, how the agent, rules, models (detectors, watch list, vision model, LLMs) and the website work, settings, privacy, limits and troubleshooting. Use it for any question about Vigil itself rather than about this run.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_summary",
        "description": "Get the run summaries: one sentence, the paragraph and rolling window summaries.",
        "parameters": {"type": "object", "properties": {}}}},
]


def _slim_frame(f: dict) -> dict:
    return {"frame_id": f["frame_id"], "time": f["ts"][11:16], "zone": f["zone"], "description": f["description"],
            "objects": [" ".join(x for x in (d.get("color"), d.get("make"), d.get("model") or d.get("subtype") or d["obj_class"]) if x)
                        for d in f["detections"]]}


def call_tool(conn, run_id: str, name: str, args: dict) -> dict:
    args = {k: v for k, v in (args or {}).items() if v not in (None, "")}
    if name == "search_guide":
        from agent.qa import guide
        return {"sections": [{"title": h["title"], "text": h["text"]} for h in guide.search(args.get("query", ""), 3)]}
    if name == "search_frames":
        res = index.query_frames(conn, run_id, from_ts=args.get("from_ts"), to_ts=args.get("to_ts"),
                                 object=args.get("object"), zone=args.get("zone"), q=args.get("text"), limit=25)
        return {"total": res["total"], "frames": [_slim_frame(f) for f in res["frames"]]}
    if name == "search_entities":
        ents = index.list_entities(conn, run_id, obj_class=args.get("obj_class"), text=args.get("text"))
        return {"entities": [{"entity_id": e["entity_id"], "label": e["label"], "known": bool(e["known"]),
                              "visits": [{"start": v["start_ts"][11:16], "end": (v["end_ts"] or "")[11:16] or None,
                                          "zones": v["zones"], "frame_ids": v["frame_ids"][:3]} for v in e["visits"]]}
                             for e in ents]}
    if name == "list_alerts":
        return {"alerts": [{"time": a["first_ts"][11:16], "severity": a["severity"], "text": a["text"],
                            "recommendation": a["recommendation"], "drone_response": (a.get("response") or {}).get("text"),
                            "frame_ids": a["evidence_frame_ids"][:3]}
                           for a in index.list_alerts(conn, run_id, args.get("severity"), args.get("category"))]}
    if name == "count_objects":
        return index.count_objects(conn, run_id)
    if name == "list_unusual":
        return {"unusual": [{"time": e["ts"][11:16], "text": e["log_text"], "frame_id": e["frame_id"]}
                            for e in index.list_events(conn, run_id, "UNUSUAL")]}
    if name == "get_summary":
        return {"summaries": index.get_summaries(conn, run_id)}
    return {"error": f"unknown tool {name}"}
