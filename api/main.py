"""Vigil API. Run: uvicorn api.main:app --reload --port 8000

Read endpoints serve the pre-built seed runs from SQLite. The sandbox endpoints run the
real agent live: replay a scenario, then inject your own frames and watch it react.
If web/dist exists, the dashboard is served from "/" too (single-service deploy).
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

from agent import index  # noqa: E402
from agent.config import env, load_property, parse_ts  # noqa: E402
from agent.pipeline import AgentSession, load_scenario, scenario_frames  # noqa: E402
from agent.providers import get_chain  # noqa: E402
from agent.qa.agent import ask as qa_ask  # noqa: E402
from agent.schemas import FrameInput, Telemetry  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("vigil.api")

app = FastAPI(title="Vigil — Drone Security Analyst Agent", version="1.0")
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
origins = [o.strip() for o in (env("ALLOWED_ORIGINS", "*") or "*").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

DB = index.bootstrap_live_db()
LOCK = threading.Lock()
BOOTED = time.time()
SANDBOXES: dict[str, dict] = {}
SANDBOX_TTL_S = 30 * 60
SANDBOX_MAX = 30
SCENARIOS = {p.stem: p for p in sorted((ROOT / "scenarios").glob("*.yaml"))}


def err(code: str, message: str, status: int = 400, hint: str | None = None):
    raise HTTPException(status_code=status, detail={"code": code, "message": message, "hint": hint})


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    detail = exc.detail if isinstance(exc.detail, dict) else {"code": "error", "message": str(exc.detail)}
    return JSONResponse({"error": detail}, status_code=exc.status_code)


@app.exception_handler(RateLimitExceeded)
async def rate_limited(_: Request, exc: RateLimitExceeded):
    return JSONResponse({"error": {"code": "rate_limited", "message": "Too many requests — wait a minute.",
                                   "hint": str(exc.detail)}}, status_code=429, headers={"Retry-After": "60"})


def _run_exists(run_id: str) -> None:
    if not DB.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone():
        err("not_found", f"Run '{run_id}' not found", 404, "GET /api/scenarios lists available runs")


# ---------------- read API ----------------

@app.get("/health")
def health():
    n = DB.execute("SELECT count(*) FROM frames").fetchone()[0]
    return {"status": "ok", "uptime_s": int(time.time() - BOOTED), "frames_indexed": n,
            "runs": DB.execute("SELECT count(*) FROM runs").fetchone()[0], "sandboxes": len(SANDBOXES),
            "llm": {"enabled": get_chain().available, "providers": get_chain().status()}}


@app.get("/api/scenarios")
def scenarios():
    out = []
    for r in index.list_runs(DB):
        if r["run_id"].startswith("sbx-"):
            continue
        sent = DB.execute("SELECT text FROM summaries WHERE run_id=? AND scope='sentence'", (r["run_id"],)).fetchone()
        out.append({**r, "one_sentence": sent[0] if sent else None})
    return {"scenarios": out}


@app.get("/api/runs/{run_id}/frames")
def frames(run_id: str, from_ts: str | None = Query(None, alias="from"), to_ts: str | None = Query(None, alias="to"),
           object: str | None = None, zone: str | None = None, q: str | None = None,
           limit: int = Query(100, le=500), offset: int = 0):
    _run_exists(run_id)
    return index.query_frames(DB, run_id, from_ts, to_ts, object, zone, q, limit, offset)


@app.get("/api/runs/{run_id}/entities")
def entities(run_id: str, obj_class: str | None = None, text: str | None = None):
    _run_exists(run_id)
    return {"entities": index.list_entities(DB, run_id, obj_class, text)}


@app.get("/api/runs/{run_id}/alerts")
def alerts(run_id: str, severity: str | None = None, category: str | None = None):
    _run_exists(run_id)
    return {"alerts": index.list_alerts(DB, run_id, severity, category)}


@app.get("/api/runs/{run_id}/events")
def events(run_id: str, kind: str | None = None):
    _run_exists(run_id)
    return {"events": index.list_events(DB, run_id, kind)}


@app.get("/api/runs/{run_id}/summary")
def summary(run_id: str):
    _run_exists(run_id)
    return {"summaries": index.get_summaries(DB, run_id)}


class AlertStatus(BaseModel):
    alert_id: str
    status: str = Field(pattern="^(ACK|RESOLVED|OPEN)$")


@app.post("/api/alerts/status")
def set_alert_status(body: AlertStatus):
    with LOCK:
        cur = DB.execute("UPDATE alerts SET status=? WHERE alert_id=?", (body.status, body.alert_id))
        DB.commit()
    if not cur.rowcount:
        err("not_found", "Alert not found", 404)
    return {"ok": True, "alert_id": body.alert_id, "status": body.status}


@app.get("/api/eval")
def evaluation():
    p = ROOT / "web" / "public" / "data" / "metrics.json"
    if not p.exists():
        p = ROOT / "web" / "dist" / "data" / "metrics.json"
    if not p.exists():
        err("not_built", "Run scripts/build.py first", 404)
    return json.loads(p.read_text())


# ---------------- Q&A ----------------

class AskBody(BaseModel):
    run_id: str
    question: str = Field(min_length=2, max_length=300)


@app.post("/api/ask")
@limiter.limit(env("ASK_RATE_LIMIT", "8/minute"))
def ask(request: Request, body: AskBody):
    _run_exists(body.run_id)
    t0 = time.time()
    with LOCK:
        res = qa_ask(DB, body.run_id, body.question)
    return {**res, "latency_ms": int((time.time() - t0) * 1000)}


# ---------------- live sandbox ----------------

def _gc_sandboxes() -> None:
    now = time.time()
    for sid, sb in list(SANDBOXES.items()):
        if now - sb["created"] > SANDBOX_TTL_S:
            index.delete_run(DB, sb["session"].run_id)
            SANDBOXES.pop(sid, None)
    DB.commit()


class SandboxBody(BaseModel):
    scenario_id: str


@app.post("/api/sandbox")
@limiter.limit("10/minute")
def create_sandbox(request: Request, body: SandboxBody):
    if body.scenario_id not in SCENARIOS:
        err("not_found", f"Unknown scenario {body.scenario_id}", 404)
    with LOCK:
        _gc_sandboxes()
        if len(SANDBOXES) >= SANDBOX_MAX:
            err("busy", "Too many live sessions right now — try again in a few minutes.", 503)
        sid = uuid.uuid4().hex[:8]
        sc = load_scenario(SCENARIOS[body.scenario_id])
        session = AgentSession(f"sbx-{sid}", sc["id"], f"Live: {sc.get('title')}", conn=DB, use_llm=False)
        frames_in = scenario_frames(sc)
        for f in frames_in:
            session.process(f)
        DB.commit()
        SANDBOXES[sid] = {"session": session, "created": time.time(), "last": frames_in[-1], "seq": len(frames_in)}
    return {"session_id": sid, "run_id": session.run_id, "frames": len(frames_in),
            "alerts": [a.model_dump() for a in session.alerts.alerts], "entities": session.entities()}


class InjectBody(BaseModel):
    description: str = Field(min_length=2, max_length=240)
    time: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")
    zone: str | None = None
    battery_pct: float | None = Field(None, ge=0, le=100)


@app.post("/api/sandbox/{sid}/frames")
@limiter.limit("30/minute")
def inject(request: Request, sid: str, body: InjectBody):
    sb = SANDBOXES.get(sid)
    if not sb:
        err("expired", "Live session expired or unknown", 404, "Start a new one with POST /api/sandbox")
    prop = load_property()
    if body.zone and body.zone not in prop.zones:
        err("bad_zone", f"Unknown zone {body.zone}", 422, ", ".join(prop.zones))
    with LOCK:
        last: FrameInput = sb["last"]
        last_ts = parse_ts(last.ts)
        if body.time:
            h, m = (int(x) for x in body.time.split(":"))
            ts = last_ts.replace(hour=h, minute=m, second=0)
            if ts <= last_ts:
                # time only moves forward: far earlier means "tomorrow", slightly earlier means "now"
                ts = ts + timedelta(days=1) if last_ts - ts > timedelta(hours=6) else last_ts + timedelta(minutes=1)
        else:
            ts = last_ts + timedelta(minutes=1)
        tel = (last.telemetry.model_copy() if last.telemetry else Telemetry(alt_m=40, battery_pct=80))
        if body.zone:
            z = prop.zones[body.zone]
            tel.zone, tel.lat, tel.lon = body.zone, z["lat"], z["lon"]
        if body.battery_pct is not None:
            tel.battery_pct = body.battery_pct
        sb["seq"] += 1
        f = FrameInput(seq=sb["seq"], ts=ts.isoformat(), description=body.description, telemetry=tel)
        session: AgentSession = sb["session"]
        session.use_llm = get_chain().available
        out = session.process(f)
        session.use_llm = False
        for e in session.entities():
            index.write_entity(DB, e)
        DB.commit()
        sb["last"] = f
    return {**out, "entities": session.entities(), "all_alerts": [a.model_dump() for a in session.alerts.alerts]}


# ---------------- dashboard (optional single-service mode) ----------------

DIST = ROOT / "web" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")
    if (DIST / "data").exists():
        app.mount("/data", StaticFiles(directory=DIST / "data"), name="data")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        f = DIST / path
        if path and f.is_file():
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
