# Tests for the chat page's "Flag to n8n" panel: the held-withdrawals list and the webhook client.
import httpx
import pytest
from fastapi.testclient import TestClient

from ops_copilot import api, triage
from ops_copilot.n8n_client import N8nClient, N8nError, parse_run

REPLY = {
    "execution_id": "7",
    "delivered_via": "n8n only (no channel configured)",
    "message": "Compliance L2: W-1042",
    "triage": {"txn_id": "W-1042", "customer_id": "C-0311", "amount_sgd": 18556.5, "asset": "USDT",
               "route": "compliance_l2", "escalate_to_compliance": True,
               "route_reasons": ["2 open high-severity flags"], "answer": None, "citations": [], "cost_usd": 0.0},
}


def n8n_with(handler) -> N8nClient:
    http = httpx.Client(base_url="http://n8n:5678", transport=httpx.MockTransport(handler))
    return N8nClient("http://n8n:5678", "http://localhost:5678", "http://api:8000", http=http,
                     api_http=TestClient(api.app))


def test_held_withdrawals_endpoint_lists_routes():
    rows = TestClient(api.app).get("/events/held-withdrawals").json()["withdrawals"]
    by_id = {r["txn_id"]: r for r in rows}
    assert by_id["W-1042"]["route"] == triage.COMPLIANCE
    assert by_id["W-1205"]["route"] == triage.OPS
    assert all(r["route"] in (triage.COMPLIANCE, triage.KYC, triage.OPS) for r in rows)


def test_client_lists_held_withdrawals_from_the_api():
    held = n8n_with(lambda req: httpx.Response(200)).held_withdrawals()
    assert "W-1042" in {w.txn_id for w in held}
    assert held[0].label.startswith(held[0].txn_id)


def test_flag_posts_to_the_webhook_and_parses_the_reply():
    seen = {}

    def handler(req):
        seen["path"], seen["body"] = req.url.path, req.content
        return httpx.Response(200, json=REPLY)

    client = n8n_with(handler)
    run = client.flag("W-1042", explain=False)
    assert seen["path"] == "/webhook/flagged-withdrawal"
    assert b'"explain":false' in seen["body"].replace(b" ", b"")
    assert run.route == "compliance_l2" and run.escalate_to_compliance and run.alert
    assert client.execution_link(run) == "http://localhost:5678/workflow/OpsCopilotTriage/executions/7"


def test_flag_errors_are_readable():
    with pytest.raises(N8nError, match="HTTP 500"):
        n8n_with(lambda req: httpx.Response(500, json={"message": "Workflow failed"})).flag("W-1042", True)

    def down(req):
        raise httpx.ConnectError("refused")

    with pytest.raises(N8nError, match="Cannot reach n8n"):
        n8n_with(down).flag("W-1042", True)
    assert n8n_with(down).ready() is False


def test_parse_run_rejects_a_reply_without_triage():
    with pytest.raises(N8nError):
        parse_run({"message": "Workflow was started"})
