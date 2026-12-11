# Checks on the n8n workflow file, so a broken edit is caught before anyone imports it.
import json
from pathlib import Path

WF = json.loads((Path(__file__).resolve().parents[1] / "n8n" / "flagged-withdrawal.json").read_text())


def test_every_connection_points_at_a_real_node():
    names = {n["name"] for n in WF["nodes"]}
    for source, outputs in WF["connections"].items():
        assert source in names
        for branch in outputs["main"]:
            for target in branch:
                assert target["node"] in names


def test_webhook_and_api_call():
    by_type = {n["type"]: n for n in WF["nodes"]}
    hook = by_type["n8n-nodes-base.webhook"]["parameters"]
    assert hook["path"] == "flagged-withdrawal" and hook["httpMethod"] == "POST"
    assert any("/events/flagged-withdrawal" in n["parameters"].get("url", "") for n in WF["nodes"])


def test_branches_on_the_deterministic_route():
    cond = next(n for n in WF["nodes"] if n["type"] == "n8n-nodes-base.if")
    assert "escalate_to_compliance" in json.dumps(cond["parameters"])


def test_workflow_id_matches_docker_compose():
    compose = (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text()
    assert len(WF["id"]) == 16 and f"--id={WF['id']}" in compose


def test_no_secrets_in_workflow():
    text = json.dumps(WF)
    assert "hooks.slack.com" not in text and "sk-ant" not in text


def test_replies_include_the_execution_id_for_the_chat_page_link():
    replies = [n for n in WF["nodes"] if n["type"] == "n8n-nodes-base.respondToWebhook"]
    assert replies and all("execution_id: $execution.id" in n["parameters"]["responseBody"] for n in replies)
