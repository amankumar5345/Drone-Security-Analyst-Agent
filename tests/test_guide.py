"""Ask answers questions about Vigil itself from the built-in guide (config/guide.md)."""
import pytest

from agent import index
from agent.qa import fallback, guide


@pytest.mark.parametrize("q, title", [
    ("How do I upload a video?", "How do I analyse a drone video?"),
    ("how to use this app", "How do I get started?"),
    ("What models are used?", "What models does Vigil use?"),
    ("Can it detect fire?", "Can it detect fire and smoke?"),
    ("what is the watch list", "What is the watch list?"),
    ("How do I add a new object to detect?", "How do I add things to the watch list?"),
    ("why are there no boxes on my video", "Why don't I see boxes on the video?"),
    ("is my video private?", "Where is my footage kept, and for how long?"),
    ("Can I connect my DJI drone live?", "Can it analyse a live drone feed or a camera?"),
    ("how does the app decide alerts", "How does Vigil decide to raise an alert?"),
    ("do I need an api key", "Which API keys do I need, and are they free?"),
    ("what does false alarm here do", "What does the Alerts page show, and what do the feedback buttons do?"),
    ("how accurate is the detector", "What is the drone-trained detector?"),
    ("what is vigil", "What is Vigil?"),
])
def test_app_questions_find_the_right_guide_section(q, title):
    assert guide.is_app_question(q)
    assert guide.answer(q)["guide"][0]["title"] == title


@pytest.mark.parametrize("q", ["How many trucks?", "When did the blue truck come back?", "Summarise this run", "Any alerts?",
                               "Who was at the gate at midnight?", "Why was the alert raised?", "anything unusual?"])
def test_questions_about_the_run_stay_with_the_run(q):
    assert not guide.is_app_question(q)


def test_router_answers_both_kinds_in_the_same_run():
    from agent.pipeline import load_scenario, run_scenario
    conn = index.init_db(":memory:")
    run_scenario(load_scenario("scenarios/02_repeat_visitor.yaml"), conn=conn)
    rid = conn.execute("SELECT run_id FROM runs").fetchone()[0]
    a = fallback.answer(conn, rid, "How do I analyse a drone video?")
    assert a["tools"] == ["search_guide"] and "Live video" in a["answer"] and not a["citations"]
    b = fallback.answer(conn, rid, "How many trucks?")
    assert "Blue Ford F150" in b["answer"] and "guide" not in b


def test_every_guide_section_has_keywords_and_a_short_answer():
    secs = guide.sections()
    assert len(secs) >= 30
    for s in secs:
        assert s["keywords"], s["title"]
        assert 80 < len(s["text"]) < 1400, s["title"]


def test_ask_api_returns_guide_sections(client):
    r = client.post("/api/ask", json={"run_id": "03_night_loiter.agent", "question": "What models does Vigil use?"})
    if r.status_code == 404:                                  # run ids in the seed DB
        rid = client.get("/api/scenarios").json()["scenarios"][0]["run_id"]
        r = client.post("/api/ask", json={"run_id": rid, "question": "What models does Vigil use?"})
    j = r.json()
    assert r.status_code == 200 and j["guide"][0]["title"] == "What models does Vigil use?" and "YOLOv8n" in j["answer"]


def test_llm_path_can_use_the_guide_tool(monkeypatch):
    """A stand-in model that calls search_guide, then answers: the sections come back with the answer."""
    import json
    from types import SimpleNamespace as NS
    from agent.qa import agent as qa_agent

    class Chain:
        available = True
        def __init__(self):
            self.n = 0
        def chat(self, messages, **kw):
            self.n += 1
            if self.n == 1:
                call = NS(id="c1", function=NS(name="search_guide", arguments=json.dumps({"query": "what is the watch list"})))
                return NS(choices=[NS(message=NS(tool_calls=[call], content=""))]), "stub"
            assert "watch list" in messages[-1]["content"]                     # the tool's sections reached the model
            return NS(choices=[NS(message=NS(tool_calls=None, content="It is an open-vocabulary detector."))]), "stub"

    monkeypatch.setattr(qa_agent, "get_chain", lambda: Chain())
    conn = index.init_db(":memory:")
    r = qa_agent.ask(conn, "x", "What is the watch list, really?")
    assert r["answered_by"] == "stub" and r["guide"][0]["title"] == "What is the watch list?" and r["tools"] == ["search_guide"]
