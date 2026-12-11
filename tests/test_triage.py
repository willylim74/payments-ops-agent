# Tests for flagged-withdrawal triage: the routing rules and the /events endpoint n8n calls.
import pytest
from fastapi.testclient import TestClient

from conftest import FakeClient, guard_ok, response, text_block

from ops_copilot import api, triage
from ops_copilot.agent import Agent


def teardown_function():
    api.app.dependency_overrides.clear()


# The planted cases go where the procedures say they should.
@pytest.mark.parametrize("txn_id, expected", [
    ("W-1042", triage.COMPLIANCE),   # two open high flags (TM-03 + TM-05)
    ("W-1088", triage.COMPLIANCE),   # sanctions hit
    ("W-1205", triage.OPS),          # travel-rule data missing, medium flag
])
def test_route_planted_cases(txn_id, expected):
    r = triage.route(txn_id)
    assert r["route"] == expected
    assert r["escalate_to_compliance"] == (expected == triage.COMPLIANCE)
    assert r["route_reasons"]


def test_route_explains_why():
    reasons = " ".join(triage.route("W-1042")["route_reasons"])
    assert "TM-03" in reasons and "TM-05" in reasons and "KYC" in reasons


def test_unknown_transaction():
    with pytest.raises(LookupError):
        triage.route("W-9999")


# explain=false never calls Claude, so n8n can be tested for free.
def test_event_without_explanation_makes_no_claude_call():
    fake = FakeClient([], [])
    api.app.dependency_overrides[api.get_agent] = lambda: Agent(client=fake)
    r = TestClient(api.app).post("/events/flagged-withdrawal", json={"txn_id": "w-1088", "explain": False})
    assert r.status_code == 200
    body = r.json()
    assert body["txn_id"] == "W-1088" and body["escalate_to_compliance"] is True
    assert body["answer"] is None and body["cost_usd"] == 0.0


def test_event_with_explanation():
    fake = FakeClient(guard_responses=[guard_ok()], agent_responses=[response([text_block("Held for a sanctions hit.")])])
    api.app.dependency_overrides[api.get_agent] = lambda: Agent(client=fake)
    r = TestClient(api.app).post("/events/flagged-withdrawal", json={"txn_id": "W-1088"})
    assert r.status_code == 200
    assert r.json()["answer"] == "Held for a sanctions hit."


def test_event_errors():
    c = TestClient(api.app)
    assert c.post("/events/flagged-withdrawal", json={"txn_id": "W-9999", "explain": False}).status_code == 404
    assert c.post("/events/flagged-withdrawal", json={"txn_id": "DROP TABLE"}).status_code == 422
