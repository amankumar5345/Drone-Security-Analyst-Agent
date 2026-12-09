"""API tests (no LLM keys needed: Q&A uses the deterministic fallback)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    if not (ROOT / "db" / "seed.sqlite").exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build.py")], check=True)
    os.environ["DB_LIVE_PATH"] = str(tmp_path_factory.mktemp("db") / "live.sqlite")
    for k in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        os.environ[k] = ""
    from fastapi.testclient import TestClient

    from api.main import app
    return TestClient(app)


def test_health(client):
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["frames_indexed"] > 50


def test_show_all_truck_events(client):
    r = client.get("/api/runs/02_repeat_visitor/frames", params={"object": "truck"}).json()
    assert r["total"] >= 4


def test_query_by_time(client):
    r = client.get("/api/runs/03_night_loiter/frames", params={"from": "00:00", "to": "00:03"}).json()
    assert r["total"] == 4


def test_unknown_run_is_404_with_hint(client):
    r = client.get("/api/runs/nope/frames")
    assert r.status_code == 404 and r.json()["error"]["hint"]


def test_ask_what_objects_with_citations(client):
    r = client.post("/api/ask", json={"run_id": "02_repeat_visitor", "question": "What objects were in the video?"}).json()
    assert "F150" in r["answer"] and r["citations"] and r["answered_by"] == "fallback"


def test_ask_when_did_truck_return(client):
    r = client.post("/api/ask", json={"run_id": "02_repeat_visitor", "question": "When did the blue truck come back?"}).json()
    assert "13:52" in r["answer"]


def test_ask_alerts(client):
    r = client.post("/api/ask", json={"run_id": "03_night_loiter", "question": "Any alerts?"}).json()
    assert "loitering" in r["answer"]


def test_sandbox_injection_raises_alert(client):
    s = client.post("/api/sandbox", json={"scenario_id": "03_night_loiter"}).json()
    r = client.post(f"/api/sandbox/{s['session_id']}/frames",
                    json={"description": "Person climbing the perimeter fence near the shed", "time": "01:30",
                          "zone": "perimeter_fence"}).json()
    rules = {a["rule_id"] for a in r["alerts"]}
    assert "SEC_CLIMB" in rules and r["frame"]["ts"][11:16] == "01:30"
    q = client.get(f"/api/runs/{s['run_id']}/frames", params={"q": "climbing"}).json()
    assert q["total"] == 1


def test_bad_zone_rejected(client):
    s = client.post("/api/sandbox", json={"scenario_id": "01_normal_day"}).json()
    r = client.post(f"/api/sandbox/{s['session_id']}/frames", json={"description": "person", "zone": "moon"})
    assert r.status_code == 422
