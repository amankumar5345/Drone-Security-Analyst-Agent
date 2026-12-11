"""Vigil API. Run: uvicorn api.main:app --reload --port 8000

Read endpoints serve the pre-built seed runs from SQLite. The sandbox endpoints run the
real agent live: replay a scenario, then inject your own frames and watch it react.
If web/dist exists, the dashboard is served from "/" too (single-service deploy).
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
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
from agent import video as video_agent  # noqa: E402
from agent import custom_rules  # noqa: E402
from agent import feedback as owner_feedback  # noqa: E402
from agent import notify, semantic  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("vigil.api")

app = FastAPI(title="Vigil — Drone Security Analyst Agent", version="1.0")
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
origins = [o.strip() for o in (env("ALLOWED_ORIGINS", "*") or "*").split(",")]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

DB = index.bootstrap_live_db()
owner_feedback.init(DB)
custom_rules.init(DB)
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


def _reindex(run_id: str) -> bool:
    """Footage files outlive the index (it is rebuilt from the seed on every start): index a saved
    bundle again when a run is asked about, so Ask, search and the read API keep working."""
    if not run_id.startswith("vid-") or not run_id[4:].isalnum():
        return False
    p = MEDIA / run_id[4:] / "run.json"
    if not p.exists():
        return False
    b = json.loads(p.read_text())
    with LOCK:
        for f in b.get("frames", []):
            index.write_frame(DB, f)
        for e in b.get("events", []):
            index.write_event(DB, e)
        for a in b.get("alerts", []):
            index.write_alert(DB, a)
        for e in b.get("entities", []):
            index.write_entity(DB, e)
        for sm in b.get("summaries", []):
            index.write_summary(DB, run_id, sm.get("scope", "run"), sm.get("from_ts"), sm.get("to_ts"), sm.get("text", ""))
        index.write_run(DB, {"run_id": run_id, "scenario_id": run_id, "mode": "scene",
                             "title": (b.get("scenario") or {}).get("title"), "started_at": (b.get("stats") or {}).get("start"),
                             "stats": b.get("stats", {})})
        DB.commit()
    return True


def _run_exists(run_id: str) -> None:
    if not DB.execute("SELECT 1 FROM runs WHERE run_id=?", (run_id,)).fetchone() and not _reindex(run_id):
        err("not_found", f"Run '{run_id}' not found", 404, "GET /api/scenarios lists available runs")


# ---------------- read API ----------------

def _vision_on() -> bool:
    from agent import vision
    return vision.available()


def _vision_status() -> list[dict]:
    from agent import vision
    return vision.status()


@app.get("/health")
def health():
    n = DB.execute("SELECT count(*) FROM frames").fetchone()[0]
    return {"status": "ok", "uptime_s": int(time.time() - BOOTED), "frames_indexed": n,
            "runs": DB.execute("SELECT count(*) FROM runs").fetchone()[0], "sandboxes": len(SANDBOXES), "streams": sum(1 for x in STREAMS.values() if x["active"]),
            "video_jobs": len(JOBS), "phone_alerts": notify.enabled(), "vision": _vision_on(), "vision_models": _vision_status(), "live_sessions": len(LIVE),
            "meaning_search": "embeddings" if env("GEMINI_EMBED_MODEL") and get_chain().available else "concepts",
            "llm": {"enabled": get_chain().available, "providers": get_chain().status()}}


@app.get("/api/scenarios")
def scenarios():
    out = []
    for r in index.list_runs(DB):
        if r["run_id"].startswith(("sbx-", "vid-")):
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


@app.get("/api/runs/{run_id}/search")
def meaning_search(run_id: str, q: str = Query(..., min_length=2, max_length=200), limit: int = Query(15, le=50)):
    _run_exists(run_id)
    t0 = time.time()
    with LOCK:
        res = semantic.search(DB, run_id, q, limit)
    return {**res, "latency_ms": int((time.time() - t0) * 1000)}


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
        session = AgentSession(f"sbx-{sid}", sc["id"], f"Live: {sc.get('title')}", conn=DB, use_llm=False,
                               feedback=owner_feedback.list_active(DB), extra_rules=custom_rules.list_active(DB))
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
        for a in out["alerts"]:
            notify.alert(a, "live test")
        for e in session.entities():
            index.write_entity(DB, e)
        DB.commit()
        sb["last"] = f
    return {**out, "entities": session.entities(), "all_alerts": [a.model_dump() for a in session.alerts.alerts]}


# ---------------- real-time stream ----------------
# Frames of a scenario are fed to a fresh agent one at a time, paced like a live feed, and each
# result is pushed to the browser as a server-sent event the moment it is processed.

STREAMS: dict[str, dict] = {}
STREAM_TTL_S = 30 * 60
STREAM_ACTIVE_MAX = int(env("STREAM_ACTIVE_MAX", "4") or 4)


def _gc_streams() -> None:
    now = time.time()
    for sid, st in list(STREAMS.items()):
        if not st["active"] and now - st["created"] > STREAM_TTL_S:
            index.delete_run(DB, st["run_id"])
            shutil.rmtree(MEDIA / st["run_id"], ignore_errors=True)
            STREAMS.pop(sid, None)
    DB.commit()


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@app.get("/api/stream/{scenario_id}")
@limiter.limit(env("STREAM_RATE_LIMIT", "6/minute"))
async def stream(request: Request, scenario_id: str, interval: float = Query(1.0, ge=0.15, le=5.0)):
    if scenario_id not in SCENARIOS:
        err("not_found", f"Unknown scenario {scenario_id}", 404)
    with LOCK:
        _gc_streams()
        if sum(1 for st in STREAMS.values() if st["active"]) >= STREAM_ACTIVE_MAX:
            err("busy", "Too many live streams right now — try again in a minute.", 503)
        sid = uuid.uuid4().hex[:8]
        sc = load_scenario(SCENARIOS[scenario_id])
        session = AgentSession(f"live-{sid}", sc["id"], f"Live stream: {sc.get('title')}", conn=DB, use_llm=False,
                               feedback=owner_feedback.list_active(DB), extra_rules=custom_rules.list_active(DB))
        frames_in = scenario_frames(sc)
        STREAMS[sid] = {"run_id": session.run_id, "created": time.time(), "active": True}

    frames_out: list[dict] = []

    def step(f):
        with LOCK:
            t0 = time.perf_counter()
            out = session.process(f)
            frames_out.append(out["frame"])
            DB.commit()
            ms = (time.perf_counter() - t0) * 1000
        for a in out["alerts"]:
            if a.get("change") == "new":
                notify.alert(a, "live stream")
        return out, ms

    def finish():
        with LOCK:
            done = session.finish()
            # keep a bundle so the finished live run opens in every console view, like an upload
            bundle = {"run_id": session.run_id, "scenario": {"id": sc["id"], "title": f"Live: {sc.get('title')}"},
                      "frames": frames_out, "events": session.event_log, "alerts": done["alerts"],
                      "entities": done["entities"], "summaries": index.get_summaries(DB, session.run_id),
                      "one_sentence": done["one_sentence"], "paragraph": done["paragraph"], "stats": done["stats"]}
            (MEDIA / session.run_id).mkdir(parents=True, exist_ok=True)
            (MEDIA / session.run_id / "run.json").write_text(json.dumps(bundle, default=str))
            return done

    async def gen():
        try:
            yield _sse("start", {"run_id": session.run_id, "scenario_id": sc["id"], "title": sc.get("title"),
                                 "frames": len(frames_in), "start": frames_in[0].ts, "end": frames_in[-1].ts})
            for n, f in enumerate(frames_in):
                if await request.is_disconnected():
                    return
                out, ms = await asyncio.to_thread(step, f)
                yield _sse("frame", {"n": n, "frame": out["frame"], "events": out["events"], "alerts": out["alerts"],
                                     "summary": out["summary"], "entities": session.entities(),
                                     "processing_ms": round(ms, 2)})
                if n < len(frames_in) - 1:
                    await asyncio.sleep(interval)
            done = await asyncio.to_thread(finish)
            yield _sse("done", {"run_id": session.run_id, "one_sentence": done["one_sentence"],
                                "paragraph": done["paragraph"], "stats": done["stats"],
                                "alerts": done["alerts"], "entities": done["entities"]})
        finally:
            STREAMS.get(sid, {})["active"] = False

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- owner feedback ----------------
# The owner's verdict on an alert changes how the agent treats that kind of object from now on.
# It applies to new live sessions, streams and uploads; saved runs and the evaluation stay fixed.

class FeedbackBody(BaseModel):
    alert_id: str = Field(min_length=3, max_length=120)
    verdict: str = Field(pattern="^(real|expected|false_alarm)$")


def _feedback() -> list[dict]:
    with LOCK:
        return owner_feedback.list_active(DB)


@app.get("/api/feedback")
def list_feedback():
    return {"items": _feedback()}


@app.post("/api/feedback")
@limiter.limit("12/minute")
def give_feedback(request: Request, body: FeedbackBody):
    with LOCK:
        a = DB.execute("SELECT * FROM alerts WHERE alert_id = ?", (body.alert_id,)).fetchone()
        if not a:
            err("not_found", "Unknown alert", 404)
        ent = None
        if a["entity_id"]:
            e = DB.execute("SELECT * FROM entities WHERE entity_id = ?", (a["entity_id"],)).fetchone()
            if e:
                ent = {"obj_class": e["obj_class"], "label": e["label"], "signature": json.loads(e["signature_json"] or "{}")}
        try:
            fb = owner_feedback.add(DB, body.verdict, dict(a), ent)
        except ValueError as ex:
            err("bad_verdict", str(ex), 422)
        except OverflowError as ex:
            err("full", str(ex), 409)
    return fb


@app.delete("/api/feedback/{feedback_id}")
@limiter.limit("20/minute")
def undo_feedback(request: Request, feedback_id: str):
    with LOCK:
        if not owner_feedback.undo(DB, feedback_id):
            err("not_found", "Nothing to undo", 404)
    return {"ok": True}


# ---------------- rules in plain English, and what-if testing ----------------

class DraftBody(BaseModel):
    text: str = Field(min_length=3, max_length=300)


class RuleChange(BaseModel):
    add: list[dict] = Field(default_factory=list, max_length=3)
    change: dict[str, dict] = Field(default_factory=dict)
    disable: list[str] = Field(default_factory=list, max_length=20)


def _rule_error(e: Exception):
    err("bad_rule", str(e), 422)


@app.get("/api/rules")
def list_rules():
    from agent.config import load_rules
    def sentence(r):
        try:
            return custom_rules.describe(r) if r.get("obj_class") in custom_rules.CLASSES else None
        except Exception:  # noqa: BLE001
            return None
    built = [{**{k: r.get(k) for k in ("id", "category", "severity", "trigger", "obj_class", "zones", "window", "dwell_min",
                                       "visit_count_gte", "actions", "event", "text")}, "sentence": sentence(r)}
             for r in load_rules()["rules"]]
    with LOCK:
        mine = custom_rules.list_active(DB)
    return {"built_in": built, "custom": mine}


@app.post("/api/rules/draft")
@limiter.limit("20/minute")
def draft_rule(request: Request, body: DraftBody):
    try:
        return custom_rules.draft(body.text)
    except custom_rules.RuleError as e:
        _rule_error(e)


@app.post("/api/rules/test")
@limiter.limit(env("RULE_TEST_RATE_LIMIT", "20/minute"))
def test_rules(request: Request, body: RuleChange):
    if body.change and any(k not in {r["id"] for r in custom_rules.load_rules()["rules"]} for k in body.change):
        err("bad_rule", "Unknown rule in change", 422)
    try:
        with LOCK:
            return custom_rules.backtest(body.model_dump())
    except custom_rules.RuleError as e:
        _rule_error(e)


@app.post("/api/rules/custom")
@limiter.limit("10/minute")
def enable_rule(request: Request, rule: dict):
    try:
        with LOCK:
            return custom_rules.enable(DB, rule)
    except custom_rules.RuleError as e:
        _rule_error(e)


@app.delete("/api/rules/custom/{rule_id}")
def disable_rule(rule_id: str):
    with LOCK:
        if not custom_rules.disable(DB, rule_id):
            err("not_found", "No such rule switched on", 404)
    return {"ok": True}


def _decode_image(data: str) -> bytes:
    """A data-URL or base64 JPEG from the browser, checked."""
    raw = data.split(",", 1)[1] if data.startswith("data:") else data
    try:
        jpeg = base64.b64decode(raw, validate=True)
    except Exception:  # noqa: BLE001
        err("bad_image", "The frame is not valid base64 JPEG", 422)
    if len(jpeg) > MAX_IMAGE_BYTES or jpeg[:2] != b"\xff\xd8":
        err("bad_image", f"Frames must be JPEGs under {MAX_IMAGE_BYTES // 1000} KB", 422)
    return jpeg


# ---------------- live analysis of a playing video, camera or screen ----------------
# The browser plays the source and runs the detector on it; about once a second it sends the
# frame's boxes (and a small JPEG) here, and every few seconds a keyframe for the vision model.
# The agent answers with new log lines and alerts straight away. Stopping saves the session as a
# run, so every console view works on it afterwards.

LIVE: dict[str, dict] = {}
LIVE_MAX = int(env("LIVE_SESSIONS_MAX", "4") or 4)
LIVE_IDLE_S = 600


class LiveStart(BaseModel):
    name: str = Field("Live video", max_length=120)
    source: str = Field("file", pattern="^(file|camera|screen)$")
    detector: str = Field("yolo-coco", pattern="^(yolo-coco|yolo-visdrone|coco-ssd)$")
    start: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")
    width: int = Field(512, ge=64, le=1024)
    height: int = Field(288, ge=64, le=1024)
    areas: list[SceneArea] = Field(default_factory=list, max_length=12)


class LiveFrame(BaseModel):
    t_s: float = Field(ge=0, le=6 * 3600)
    detections: list[dict] = Field(default_factory=list, max_length=300)
    camera: dict | None = None
    quality: dict | None = None
    image: str | None = Field(None, max_length=400_000)


class LiveLook(BaseModel):
    t_s: float = Field(ge=0, le=6 * 3600)
    image: str = Field(min_length=100, max_length=1_200_000)


def _gc_live() -> None:
    now = time.time()
    for sid, st in list(LIVE.items()):
        if now - st["touched"] > LIVE_IDLE_S:
            try:
                _finish_live(sid)
            except Exception:  # noqa: BLE001
                LIVE.pop(sid, None)


def _live(sid: str) -> dict:
    st = LIVE.get(sid)
    if not st:
        err("not_found", "This live session has ended. Start a new one.", 404)
    st["touched"] = time.time()
    return st


def _finish_live(sid: str, save: bool = True) -> dict:
    st = LIVE.pop(sid)
    s = st["session"]
    if not save:
        # watched live from Replay and not kept: drop the session and its frames
        shutil.rmtree(MEDIA / st["jid"], ignore_errors=True)
        index.delete_run(DB, s.run_id)
        DB.commit()
        return {"run_id": None, "frames": len(s.frames_out), "saved": False}
    if not s.frames_out:
        return {"run_id": None, "frames": 0}
    b = s.finish()
    b["scenario"]["blurb"] = f"Analysed live from {st['source']} in the browser."
    b["summaries"] = index.get_summaries(DB, s.run_id)
    DB.commit()
    (MEDIA / st["jid"] / "run.json").write_text(json.dumps(b, default=str))
    return {"run_id": s.run_id, "frames": len(b["frames"]), "one_sentence": b["one_sentence"]}


@app.post("/api/live/sessions")
@limiter.limit(env("LIVE_RATE_LIMIT", "6/minute"))
def live_start(request: Request, body: LiveStart):
    from agent import vision
    from agent.scene import SceneSession
    for a in body.areas:
        x, y, w, h = a.rect
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            err("bad_area", f"Area '{a.name}' must be given as fractions of the frame", 422)
    with LOCK:
        _gc_live()
        if len(LIVE) >= LIVE_MAX:
            err("busy", "Too many live sessions on this free server right now. Try again in a few minutes.", 503)
        jid = uuid.uuid4().hex[:10]
        (MEDIA / jid).mkdir(parents=True, exist_ok=True)
        start = video_agent.parse_start(body.start)
        # no start time given (e.g. a downloaded clip): the recording time is unknown, so no after-hours alerts
        s = SceneSession(f"vid-{jid}", body.name, body.width, body.height, start, conn=DB,
                         areas=[a.model_dump() for a in body.areas], interval_s=1.0, detector=body.detector,
                         clock_known=bool(body.start))
        LIVE[jid] = {"session": s, "jid": jid, "source": body.source, "n": 0, "touched": time.time(), "last_look": 0.0}
    return {"session_id": jid, "run_id": s.run_id, "vision": vision.available(), "vision_per_minute": vision.per_minute()}


@app.post("/api/live/{sid}/frames")
@limiter.limit(env("LIVE_FRAME_RATE_LIMIT", "240/minute"))
def live_frame(request: Request, sid: str, body: LiveFrame):
    with LOCK:
        st = _live(sid)
        s = st["session"]
        if s.frames_out and body.t_s <= s.frames_out[-1]["t_s"]:
            return {"events": [], "alerts": [], "skipped": True}          # out of order or repeated
        url = None
        if body.image and st["n"] < MAX_FRAMES * 10:
            raw = _decode_image(body.image)
            name = f"f{st['n']:05d}.jpg"
            (MEDIA / sid / name).write_bytes(raw)
            url = f"/media/{sid}/{name}"
        out = s.process(st["n"], body.t_s, [dict(d) for d in body.detections], body.camera, url, quality=body.quality)
        st["n"] += 1
        DB.commit()
    for a in out["alerts"]:
        if a.get("change") == "new":
            notify.alert(a, "live video")
    return {"events": out["events"], "alerts": out["alerts"], "frame_id": out["frame"]["frame_id"],
            "no_vehicles": s.vehicles_ok is False}


@app.post("/api/live/{sid}/look")
@limiter.limit(env("LIVE_LOOK_RATE_LIMIT", "20/minute"))
def live_look(request: Request, sid: str, body: LiveLook):
    from agent import vision
    with LOCK:
        _live(sid)
    if not vision.available():
        err("no_vision", "No vision model is configured on this server. Add a free Gemini or Groq key to enable it.", 503)
    wait = vision.take_slot()
    if wait:
        return JSONResponse({"error": {"code": "vision_busy", "message": "Vision model quota for this minute is used up.",
                                       "retry_in": wait}}, status_code=429)
    try:
        seen = vision.look(body.image, f"Frame at {int(body.t_s // 60)}:{int(body.t_s % 60):02d} of a drone video.")
    except vision.VisionWait as w:                     # quotas used up: tell the browser when to look again
        mins = int(w.seconds // 60)
        when = f"in {mins // 60} h {mins % 60} min" if mins >= 60 else f"in {max(1, mins)} min" if mins else f"in {int(w.seconds)} s"
        return JSONResponse({"error": {"code": "vision_quota", "message": f"Vision model resting ({w.why}); it looks again {when}.",
                                       "retry_in": round(w.seconds)}}, status_code=429)
    except Exception as e:  # noqa: BLE001
        err("vision_failed", str(e)[:200], 502)
    with LOCK:
        st = _live(sid)
        out = st["session"].look(body.t_s, seen)
        DB.commit()
    for a in out["alerts"]:
        if a.get("change") == "new":
            notify.alert(a, "live video")
    return {"seen": seen, "events": out["events"], "alerts": out["alerts"], "no_vehicles": st["session"].vehicles_ok is False}


@app.post("/api/live/{sid}/finish")
def live_finish(sid: str, save: bool = True):
    with LOCK:
        _live(sid)
        return _finish_live(sid, save)


# ---------------- uploaded video ----------------
# The browser samples frames and runs COCO-SSD; the server captions key frames (optional,
# free Gemini), then runs the normal agent. One job at a time keeps the free instance responsive.

MEDIA = Path(env("MEDIA_DIR", "/tmp/vigil-media"))
MEDIA.mkdir(parents=True, exist_ok=True)
JOBS: dict[str, dict] = {}
JOB_TTL_S = 2 * 60 * 60
JOB_MAX = 20
VIDEO_WORKER = ThreadPoolExecutor(max_workers=1)
MAX_FRAMES = 180                       # three minutes at one frame a second
MAX_IMAGE_BYTES = 220_000


class UploadFrame(BaseModel):
    t_s: float = Field(ge=0, le=3600)
    image: str = Field(max_length=MAX_IMAGE_BYTES * 2)      # base64 JPEG (data URL prefix allowed)
    detections: list[dict] = Field(default_factory=list, max_length=300)   # busy drone footage holds 100+ objects
    camera: dict | None = None      # how the view moved since the previous frame, estimated in the browser
    quality: dict | None = None     # brightness and contrast, for the poor-visibility rule


class SceneArea(BaseModel):
    name: str = Field("Area", max_length=40)
    kind: str = Field("watch", pattern="^(restricted|no_parking|watch)$")
    rect: list[float] = Field(min_length=4, max_length=4)       # x, y, w, h as fractions of the first frame


class VideoJobBody(BaseModel):
    name: str = Field("Uploaded video", max_length=120)
    detector: str = Field("yolo-visdrone", pattern="^(coco-ssd|yolo-coco|yolo-visdrone)$")
    zone: str = "driveway"                  # kept for old clients; real footage gets its own areas instead
    start: str | None = Field(None, pattern=r"^\d{1,2}:\d{2}$")   # none: recording time not known
    interval_s: float = Field(1.0, ge=0.2, le=30)
    areas: list[SceneArea] = Field(default_factory=list, max_length=12)
    vision: bool = True                     # let the vision model look on events (new object, area change, every 10 s)
    vision_max: int = Field(40, ge=0, le=100)   # at most this many looks for this video
    frames: list[UploadFrame] = Field(min_length=1, max_length=MAX_FRAMES)


def _gc_jobs() -> None:
    """Forget old job records. A finished run stays (its files are cleaned up after RUN_KEEP_HOURS by
    _gc_runs); a failed job leaves nothing worth keeping."""
    now = time.time()
    for jid, j in list(JOBS.items()):
        if now - j["created"] > JOB_TTL_S or (len(JOBS) > JOB_MAX and j["status"] in ("done", "error")):
            if j["status"] == "error":
                with LOCK:
                    index.delete_run(DB, j["run_id"])
                    DB.commit()
                shutil.rmtree(MEDIA / jid, ignore_errors=True)
            JOBS.pop(jid, None)


def _run_job(jid: str) -> None:
    job = JOBS[jid]

    def progress(stage, done, total):
        job.update(stage=stage, done=done, total=total)
    try:
        job["status"] = "running"
        job["feedback"] = _feedback()
        bundle = video_agent.analyze(job, DB, MEDIA / jid, progress, lock=LOCK)
        for a in bundle["alerts"]:
            notify.alert(a, f"video: {job['title']}")
        job.update(status="done", stage="done", summary=bundle["one_sentence"], alerts=len(bundle["alerts"]),
                   entities=len(bundle["entities"]), captions=bundle["stats"].get("captions", 0),
                   alert_list=[{"text": a["text"], "severity": a["severity"], "rule_id": a["rule_id"]} for a in bundle["alerts"]][:20])
        job.pop("frames", None)
    except Exception as e:  # noqa: BLE001
        log.exception("video job %s failed", jid)
        job.update(status="error", error=str(e))
        job.pop("frames", None)


@app.post("/api/video/jobs")
@limiter.limit(env("UPLOAD_RATE_LIMIT", "4/minute"))
def create_video_job(request: Request, body: VideoJobBody):
    _gc_jobs()
    if sum(1 for j in JOBS.values() if j["status"] in ("queued", "running")) >= 3:
        err("busy", "Three videos are already being analysed. Try again in a minute.", 503)
    for a in body.areas:
        x, y, w, h = a.rect
        if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
            err("bad_area", f"Area '{a.name}' must be given as fractions of the frame", 422)
    jid = uuid.uuid4().hex[:10]
    folder = MEDIA / jid
    folder.mkdir(parents=True)
    frames = []
    for i, f in enumerate(sorted(body.frames, key=lambda x: x.t_s)):
        raw = f.image.split(",", 1)[1] if f.image.startswith("data:") else f.image
        try:
            jpeg = base64.b64decode(raw, validate=True)
        except Exception:  # noqa: BLE001
            shutil.rmtree(folder, ignore_errors=True)
            err("bad_image", f"Frame {i + 1} is not valid base64 JPEG", 422)
        if len(jpeg) > MAX_IMAGE_BYTES or jpeg[:2] != b"\xff\xd8":
            shutil.rmtree(folder, ignore_errors=True)
            err("bad_image", f"Frame {i + 1} must be a JPEG under {MAX_IMAGE_BYTES // 1000} KB", 422)
        name = f"frame_{i + 1:04d}.jpg"
        (folder / name).write_bytes(jpeg)
        frames.append({"t_s": f.t_s, "file": name, "camera": f.camera, "quality": f.quality,
                       "detections": [{**d, "source": body.detector} for d in f.detections]})
    JOBS[jid] = {"id": jid, "run_id": f"vid-{jid}", "status": "queued", "stage": "queued", "done": 0,
                 "total": len(frames), "created": time.time(), "zone": body.zone, "title": body.name.strip() or "Uploaded video", "detector": body.detector,
                 "start_dt": video_agent.parse_start(body.start), "frames": frames,
                 "interval_s": body.interval_s, "areas": [a.model_dump() for a in body.areas],
                 "clock_known": bool(body.start), "vision": body.vision, "vision_max": body.vision_max, "looks": 0}
    VIDEO_WORKER.submit(_run_job, jid)
    from agent import vision
    return {"job_id": jid, "run_id": f"vid-{jid}", "frames": len(frames), "vision": body.vision and vision.available()}


@app.get("/api/video/jobs/{jid}")
def video_job(jid: str):
    j = JOBS.get(jid)
    if not j:
        err("not_found", "Video job not found or expired", 404, "Upload the video again")
    return {k: v for k, v in j.items() if k not in ("frames", "start_dt")}


RUN_KEEP_S = int(env("RUN_KEEP_HOURS", "24") or 24) * 3600


def _gc_runs() -> None:
    """Saved live runs live in MEDIA (a temporary disk on the free plan): drop them after RUN_KEEP_HOURS."""
    now = time.time()
    for f in MEDIA.glob("*/run.json"):
        if now - f.stat().st_mtime > RUN_KEEP_S and f.parent.name not in JOBS:
            with LOCK:
                index.delete_run(DB, f"vid-{f.parent.name}")
                DB.commit()
            shutil.rmtree(f.parent, ignore_errors=True)


@app.get("/api/runs/recent")
def recent_runs(limit: int = 12):
    """Footage analysed on this server (live sessions and uploads), newest first, so every console
    view can find them again after you leave the page."""
    _gc_runs()
    out = []
    for f in sorted(MEDIA.glob("*/run.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, min(limit, 30))]:
        try:
            b = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        frames = b.get("frames") or []
        out.append({"id": b["run_id"], "title": (b.get("scenario") or {}).get("title") or b["run_id"],
                    "one_sentence": b.get("one_sentence", ""), "frames": len(frames), "alerts": len(b.get("alerts") or []),
                    "thumb": next((fr.get("image_url") for fr in frames if fr.get("image_url")), None),
                    "saved_at": datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
                    "blurb": (b.get("scenario") or {}).get("blurb", "")})
    return {"runs": out, "keep_hours": RUN_KEEP_S // 3600}


@app.get("/api/runs/{run_id}/bundle")
def run_bundle(run_id: str):
    if run_id.startswith("live-") and run_id[5:].isalnum():
        p = MEDIA / run_id / "run.json"
    elif run_id.startswith("vid-"):
        p = MEDIA / run_id[4:] / "run.json"
    else:
        err("not_found", "Bundles exist only for uploaded videos and live runs; saved runs are under /data/runs", 404)
    if not p.exists():
        err("not_found", "This uploaded video has expired or is still being analysed", 404, "Upload it again")
    return JSONResponse(json.loads(p.read_text()))


app.mount("/media", StaticFiles(directory=MEDIA), name="media")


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
