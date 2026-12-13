# Tests for the web service: the replies have the agreed fields and errors map to the right HTTP codes.
from fastapi.testclient import TestClient

from conftest import FakeClient, guard_ok, response, text_block

from ops_copilot import api
from ops_copilot.agent import Agent


# Swap the real agent for one wired to the fake Claude, then talk to the API without starting a server.
def make_client(agent):
    api.app.dependency_overrides[api.get_agent] = lambda: agent
    return TestClient(api.app)


def teardown_function():
    api.app.dependency_overrides.clear()


def test_health():
    r = TestClient(api.app).get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["db_present"] is True and body["retrieval_backend"] == "local"


def test_ask_contract():
    fake = FakeClient(guard_responses=[guard_ok()], agent_responses=[response([text_block("The FAST fee is S$1.00.")])])
    c = make_client(Agent(client=fake))
    r = c.post("/ask", json={"question": "What is the FAST withdrawal fee?"})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"] == "The FAST fee is S$1.00."
    for key in ("request_id", "citations", "sources", "tool_calls", "cost_usd", "usage", "latency_ms", "model"):
        assert key in body
    assert body["usage"]["calls"] == 2
    assert body["cost_usd"] > 0


def test_ask_validates_input():
    c = make_client(Agent(client=FakeClient([], [])))
    assert c.post("/ask", json={"question": ""}).status_code == 422
    assert c.post("/ask", json={}).status_code == 422


def test_ask_upstream_error_is_502():
    def boom(_):
        raise RuntimeError("upstream down")
    fake = FakeClient(guard_responses=[guard_ok()], agent_responses=[boom])
    r = make_client(Agent(client=fake)).post("/ask", json={"question": "anything at all"})
    assert r.status_code == 502


# The public demo caps how many questions per day may call Claude; local runs have no cap.
def test_daily_limit_returns_429(monkeypatch):
    monkeypatch.setenv("OPS_COPILOT_DAILY_LIMIT", "1")
    monkeypatch.setitem(api._quota, "day", None)
    fake = FakeClient(guard_responses=[guard_ok()], agent_responses=[response([text_block("The FAST fee is S$1.00.")])])
    c = make_client(Agent(client=fake))
    assert c.post("/ask", json={"question": "What is the FAST withdrawal fee?"}).status_code == 200
    r = c.post("/ask", json={"question": "What is the FAST withdrawal fee?"})
    assert r.status_code == 429 and "1 questions for today" in r.json()["detail"]
    assert c.get("/health").json()["daily_quota"] == {"limit": 1, "used": 1}


def test_no_limit_by_default(monkeypatch):
    monkeypatch.delenv("OPS_COPILOT_DAILY_LIMIT", raising=False)
    assert api.daily_limit() == 0 and api.quota_status() is None
