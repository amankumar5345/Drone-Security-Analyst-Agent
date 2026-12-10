"""Owner feedback: what the owner said about an alert, turned into lasting changes to the agent.

Three verdicts:
  real          the alert was right; kept as a confirmation, changes nothing
  expected      a vehicle the owner knows: it joins the allowlist ("registered" from now on)
  false_alarm   this rule should not fire for this kind of object in this zone again

Feedback applies to every new session (live sandbox, live stream, uploads). Saved runs and the
evaluation are never changed by it, so the reported metrics stay reproducible.
"""
from __future__ import annotations

import json
import time
import uuid

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
  feedback_id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  verdict TEXT NOT NULL,
  run_id TEXT, alert_id TEXT, rule_id TEXT, zone TEXT,
  obj_class TEXT, label TEXT, signature_json TEXT,
  active INTEGER NOT NULL DEFAULT 1
);
"""
VERDICTS = ("real", "expected", "false_alarm")
MAX_ACTIVE = 50
SIG_KEYS = ("subtype", "color", "make", "model")


def init(conn) -> None:
    conn.executescript(SCHEMA)


def _row(r) -> dict:
    d = dict(r)
    d["signature"] = json.loads(d.pop("signature_json") or "{}")
    d["active"] = bool(d["active"])
    return d


def list_active(conn) -> list[dict]:
    rows = conn.execute("SELECT * FROM feedback WHERE active = 1 ORDER BY created_at DESC").fetchall()
    return [_row(r) for r in rows]


def add(conn, verdict: str, alert: dict, entity: dict | None) -> dict:
    if verdict not in VERDICTS:
        raise ValueError(f"verdict must be one of {VERDICTS}")
    if verdict == "expected" and (not entity or entity.get("obj_class") != "vehicle"):
        raise ValueError("only vehicles can be registered as expected")
    n = conn.execute("SELECT count(*) FROM feedback WHERE active = 1").fetchone()[0]
    if n >= MAX_ACTIVE:
        raise OverflowError("too much feedback stored; undo some first")
    sig = dict((entity or {}).get("signature") or {})
    keep = {k: sig[k] for k in SIG_KEYS if sig.get(k)}
    if sig.get("attributes"):
        keep["attributes"] = sorted(sig["attributes"])
    # one verdict per alert: a new verdict replaces the old one
    conn.execute("UPDATE feedback SET active = 0 WHERE alert_id = ? AND active = 1", (alert["alert_id"],))
    fb = {"feedback_id": uuid.uuid4().hex[:10], "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
          "verdict": verdict, "run_id": alert.get("run_id"), "alert_id": alert["alert_id"],
          "rule_id": alert.get("rule_id"), "zone": alert.get("zone"),
          "obj_class": (entity or {}).get("obj_class"), "label": (entity or {}).get("label") or alert.get("text"),
          "signature_json": json.dumps(keep), "active": 1}
    conn.execute("INSERT INTO feedback VALUES (:feedback_id, :created_at, :verdict, :run_id, :alert_id, :rule_id, :zone, "
                 ":obj_class, :label, :signature_json, :active)", fb)
    conn.commit()
    return _row(fb)


def undo(conn, feedback_id: str) -> bool:
    cur = conn.execute("UPDATE feedback SET active = 0 WHERE feedback_id = ? AND active = 1", (feedback_id,))
    conn.commit()
    return cur.rowcount > 0


def matches(fb: dict, obj_class: str, sig: dict) -> bool:
    """Does an object look like the one the owner gave feedback on? Every stored trait must agree."""
    if fb.get("obj_class") and fb["obj_class"] != obj_class:
        return False
    want = fb.get("signature") or {}
    for k in SIG_KEYS:
        if want.get(k) and str(want[k]).lower() != str(sig.get(k) or "").lower():
            return False
    if want.get("attributes") and not set(want["attributes"]) <= set(sig.get("attributes") or []):
        return False
    return True


def apply(session, items: list[dict]) -> None:
    """Teach a fresh session what the owner has said so far."""
    # the session holds its own copy of the property config (see AgentSession), so this stays local
    session.prop.raw["allowlist"] = list(session.prop.raw.get("allowlist", []))
    for fb in items:
        if fb["verdict"] == "expected":
            sig = fb.get("signature") or {}
            session.prop.raw["allowlist"].append({"obj_class": "vehicle", **{k: sig[k] for k in SIG_KEYS if sig.get(k)},
                                                  "label": f"{fb['label']} (registered by the owner)"})
        elif fb["verdict"] == "false_alarm":
            session.rules.owner_suppress.append(fb)
