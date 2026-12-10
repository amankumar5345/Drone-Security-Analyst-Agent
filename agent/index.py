"""SQLite frame index: storage + the queries the API and Q&A agent use."""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from pathlib import Path

from agent.config import ROOT, env

SCHEMA = ROOT / "db" / "schema.sql"
OBJECT_ALIASES = {"people": "person", "persons": "person", "humans": "person", "human": "person",
                  "trucks": "truck", "cars": "car", "vans": "van", "vehicles": "vehicle",
                  "bikes": "motorbike", "bike": "motorbike", "scooter": "motorbike", "animals": "animal",
                  "dogs": "dog", "packages": "package", "parcel": "package", "f-150": "f150", "pickup": "truck"}


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(path: str | Path, fresh: bool = False) -> sqlite3.Connection:
    p = Path(path)
    if fresh and p.exists():
        p.unlink()
        for suffix in ("-wal", "-shm"):
            Path(str(p) + suffix).unlink(missing_ok=True)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(p)
    conn.executescript(SCHEMA.read_text())
    return conn


def bootstrap_live_db() -> sqlite3.Connection:
    """Copy the committed seed DB to a writable path (Render's disk is ephemeral)."""
    seed = Path(env("DB_SEED_PATH", str(ROOT / "db" / "seed.sqlite")))
    if not seed.is_absolute():
        seed = ROOT / seed
    live = Path(env("DB_LIVE_PATH", "/tmp/vigil-live.sqlite"))
    if seed.exists():
        live.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("-wal", "-shm"):          # stale journals from a previous run would replay old data
            Path(str(live) + suffix).unlink(missing_ok=True)
        shutil.copyfile(seed, live)
    return init_db(live)


# ---------- writes ----------

def write_run(conn, run: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?)",
                 (run["run_id"], run["scenario_id"], run["mode"], run.get("title"), run.get("started_at"),
                  json.dumps(run.get("stats", {})), json.dumps(run.get("config", {}))))


def write_frame(conn, f: dict) -> None:
    t = f.get("telemetry") or {}
    conn.execute(
        "INSERT OR REPLACE INTO frames (frame_id, run_id, scenario_id, seq, ts, zone, lat, lon, alt_m, battery_pct,"
        " drone_state, telemetry_ok, description, caption, source, image_url, perception)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f["frame_id"], f["run_id"], f["scenario_id"], f["seq"], f["ts"], t.get("zone"), t.get("lat"), t.get("lon"),
         t.get("alt_m"), t.get("battery_pct"), t.get("drone_state"), int(bool(f.get("telemetry"))),
         f.get("description"), f.get("caption"), f.get("source"), f.get("image_url"), f.get("perception")))
    for d in f.get("detections", []):
        conn.execute(
            "INSERT INTO detections (frame_id, run_id, obj_class, subtype, color, make, model, attributes, zone,"
            " action, confidence, entity_id, source, bbox) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f["frame_id"], f["run_id"], d["obj_class"], d.get("subtype"), d.get("color"), d.get("make"),
             d.get("model"), json.dumps(d.get("attributes", [])), d.get("zone"), d.get("action"),
             d.get("confidence"), d.get("entity_id"), d.get("source"), json.dumps(d["bbox"]) if d.get("bbox") else None))


def update_frame_text(conn, frame_id: str, description: str, caption: str | None) -> None:
    """Replace a frame's description, keeping the full-text index in step (it has no update trigger)."""
    row = conn.execute("SELECT rowid, description, caption FROM frames WHERE frame_id=?", (frame_id,)).fetchone()
    if not row:
        return
    conn.execute("INSERT INTO frames_fts(frames_fts, rowid, description, caption) VALUES ('delete', ?, ?, ?)",
                 (row[0], row[1], row[2]))
    conn.execute("UPDATE frames SET description=?, caption=? WHERE frame_id=?", (description, caption, frame_id))
    conn.execute("INSERT INTO frames_fts(rowid, description, caption) VALUES (?, ?, ?)", (row[0], description, caption))


def write_event(conn, e: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO events VALUES (?,?,?,?,?,?,?,?,?)",
                 (e["event_id"], e["run_id"], e["ts"], e["kind"], e.get("entity_id"), e.get("zone"),
                  e.get("frame_id"), e.get("log_text"), json.dumps(e.get("data", {}))))


def write_alert(conn, a: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (a["alert_id"], a["run_id"], a["rule_id"], a["category"], a["severity"], a["status"], a["first_ts"],
                  a["last_ts"], a["count"], a.get("entity_id"), a.get("zone"), a["text"],
                  json.dumps(a.get("evidence_frame_ids", [])), a.get("rationale"), a.get("recommendation"),
                  a.get("enriched_by"), json.dumps(a.get("response")) if a.get("response") else None))


def write_entity(conn, ent: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO entities VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (ent["entity_id"], ent["run_id"], ent["obj_class"], ent["label"], json.dumps(ent["signature"]),
                  ent["first_seen"], ent["last_seen"], ent["visit_count"], int(ent["known"]), ent.get("known_label"),
                  ent["status"], ent.get("current_zone")))
    for v in ent.get("visits", []):
        conn.execute("INSERT OR REPLACE INTO visits VALUES (?,?,?,?,?,?,?)",
                     (v["visit_id"], ent["entity_id"], ent["run_id"], v["start_ts"], v.get("end_ts"),
                      json.dumps(v["zones"]), json.dumps(v["frame_ids"])))


def write_summary(conn, run_id: str, scope: str, from_ts: str | None, to_ts: str | None, text: str) -> None:
    conn.execute("INSERT INTO summaries (run_id, scope, from_ts, to_ts, text) VALUES (?,?,?,?,?)",
                 (run_id, scope, from_ts, to_ts, text))


def delete_run(conn, run_id: str) -> None:
    for t in ("detections", "events", "alerts", "visits", "entities", "summaries", "frames", "runs"):
        conn.execute(f"DELETE FROM {t} WHERE run_id=?", (run_id,))


# ---------- reads ----------

def _rows(cur) -> list[dict]:
    return [dict(r) for r in cur.fetchall()]


def _time_clause(col: str, from_ts: str | None, to_ts: str | None, args: list) -> str:
    """Accepts full ISO timestamps or HH:MM (time of day, wrapping midnight)."""
    clauses = []
    hm = re.compile(r"^\d{1,2}:\d{2}$")
    if (from_ts and hm.match(from_ts)) or (to_ts and hm.match(to_ts)):
        a = (from_ts or "00:00").zfill(5)
        b = (to_ts or "23:59").zfill(5)
        expr = f"substr({col}, 12, 5)"
        if a <= b:
            clauses.append(f"{expr} BETWEEN ? AND ?")
            args += [a, b]
        else:
            clauses.append(f"({expr} >= ? OR {expr} <= ?)")
            args += [a, b]
    else:
        if from_ts:
            clauses.append(f"{col} >= ?")
            args.append(from_ts)
        if to_ts:
            clauses.append(f"{col} <= ?")
            args.append(to_ts)
    return " AND ".join(clauses)


def query_frames(conn, run_id: str, from_ts: str | None = None, to_ts: str | None = None,
                 object: str | None = None, zone: str | None = None, q: str | None = None,
                 limit: int = 200, offset: int = 0) -> dict:
    args: list = [run_id]
    where = ["f.run_id = ?"]
    tc = _time_clause("f.ts", from_ts, to_ts, args)
    if tc:
        where.append(tc)
    if zone:
        where.append("(f.zone = ? OR EXISTS (SELECT 1 FROM detections dz WHERE dz.frame_id=f.frame_id AND dz.zone=?))")
        args += [zone, zone]
    if object:
        toks = [OBJECT_ALIASES.get(t, t) for t in re.findall(r"[a-z0-9\-]+", object.lower())]
        conds = []
        for t in toks:
            conds.append("(lower(d.obj_class)=? OR lower(d.subtype)=? OR lower(d.color)=? OR lower(d.make)=? "
                         "OR lower(d.model)=? OR d.attributes LIKE ?)")
            args += [t, t, t, t, t, f"%{t}%"]
        where.append(f"EXISTS (SELECT 1 FROM detections d WHERE d.frame_id=f.frame_id AND {' AND '.join(conds)})")
    if q:
        terms = " ".join(f'"{w}"' for w in re.findall(r"\w+", q))
        if terms:
            where.append("f.rowid IN (SELECT rowid FROM frames_fts WHERE frames_fts MATCH ?)")
            args.append(terms)
    sql_where = " AND ".join(where)
    total = conn.execute(f"SELECT count(*) FROM frames f WHERE {sql_where}", args).fetchone()[0]
    rows = _rows(conn.execute(f"SELECT f.* FROM frames f WHERE {sql_where} ORDER BY f.ts, f.seq LIMIT ? OFFSET ?",
                              args + [limit, offset]))
    ids = [r["frame_id"] for r in rows]
    dets: dict[str, list] = {i: [] for i in ids}
    if ids:
        qmarks = ",".join("?" * len(ids))
        for d in _rows(conn.execute(f"SELECT * FROM detections WHERE frame_id IN ({qmarks})", ids)):
            d["attributes"] = json.loads(d["attributes"] or "[]")
            d["bbox"] = json.loads(d["bbox"]) if d.get("bbox") else None
            dets[d["frame_id"]].append(d)
    for r in rows:
        r["detections"] = dets[r["frame_id"]]
    return {"total": total, "frames": rows}


def list_alerts(conn, run_id: str, severity: str | None = None, category: str | None = None) -> list[dict]:
    args: list = [run_id]
    where = "run_id=?"
    if severity:
        where += " AND severity=?"
        args.append(severity.upper())
    if category:
        where += " AND category=?"
        args.append(category)
    rows = _rows(conn.execute(f"SELECT * FROM alerts WHERE {where} ORDER BY first_ts", args))
    for r in rows:
        r["evidence_frame_ids"] = json.loads(r.pop("evidence_json") or "[]")
        r["response"] = json.loads(r.pop("response_json") or "null")
    return rows


def list_entities(conn, run_id: str, obj_class: str | None = None, text: str | None = None) -> list[dict]:
    args: list = [run_id]
    where = "run_id=?"
    if obj_class:
        where += " AND obj_class=?"
        args.append(obj_class)
    rows = _rows(conn.execute(f"SELECT * FROM entities WHERE {where} ORDER BY first_seen", args))
    out = []
    for r in rows:
        r["signature"] = json.loads(r.pop("signature_json"))
        r["visits"] = [dict(v, zones=json.loads(v["zones_json"]), frame_ids=json.loads(v["frame_ids_json"]))
                       for v in _rows(conn.execute("SELECT * FROM visits WHERE entity_id=? ORDER BY start_ts",
                                                   (r["entity_id"],)))]
        for v in r["visits"]:
            v.pop("zones_json", None)
            v.pop("frame_ids_json", None)
        if text:
            hay = (r["label"] + " " + " ".join(str(x) for x in r["signature"].values() if x)).lower()
            toks = [OBJECT_ALIASES.get(t, t) for t in re.findall(r"[a-z0-9\-]+", text.lower())]
            if not all(t in hay for t in toks):
                continue
        out.append(r)
    return out


def list_events(conn, run_id: str, kind: str | None = None) -> list[dict]:
    args: list = [run_id]
    where = "run_id=?"
    if kind:
        where += " AND kind=?"
        args.append(kind)
    rows = _rows(conn.execute(f"SELECT * FROM events WHERE {where} ORDER BY ts, event_id", args))
    for r in rows:
        r["data"] = json.loads(r.pop("data_json") or "{}")
    return rows


def count_objects(conn, run_id: str) -> dict:
    ents = list_entities(conn, run_id)
    by_class: dict[str, list] = {}
    for e in ents:
        by_class.setdefault(e["obj_class"], []).append(
            {"entity_id": e["entity_id"], "label": e["label"], "visits": e["visit_count"]})
    frames = conn.execute("SELECT count(*) FROM frames WHERE run_id=?", (run_id,)).fetchone()[0]
    return {"frames": frames, "by_class": by_class}


def get_summaries(conn, run_id: str, scope: str | None = None) -> list[dict]:
    args: list = [run_id]
    where = "run_id=?"
    if scope:
        where += " AND scope=?"
        args.append(scope)
    return _rows(conn.execute(f"SELECT scope, from_ts, to_ts, text FROM summaries WHERE {where} ORDER BY id", args))


def list_runs(conn) -> list[dict]:
    rows = _rows(conn.execute("SELECT * FROM runs ORDER BY run_id"))
    for r in rows:
        r["stats"] = json.loads(r.pop("stats_json") or "{}")
        r.pop("config_json", None)
    return rows


def frame_ids_exist(conn, run_id: str, ids: list[str]) -> set[str]:
    if not ids:
        return set()
    q = ",".join("?" * len(ids))
    return {r[0] for r in conn.execute(f"SELECT frame_id FROM frames WHERE run_id=? AND frame_id IN ({q})", [run_id, *ids])}
