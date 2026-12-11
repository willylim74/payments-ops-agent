# Tests for the agent loop, using the fake Claude from conftest.py: no real API calls, no cost.
import json

from conftest import FakeClient, guard_ok, response, text_block, tool_block

from ops_copilot.agent import FALLBACK_BETA, Agent
from ops_copilot.tools import TOOLS

QT_NULLS = {k: None for k in TOOLS[1]["input_schema"]["properties"]} | {"group_by": "none"}


# Script: Claude asks for a transaction lookup, then a document search, then answers.
# We check the agent ran both tools, kept the real citation, dropped the made-up one, and
# sent the right settings (model, effort, caching) to Claude.
def test_two_tool_rounds_then_cited_answer():
    client = FakeClient(
        guard_responses=[guard_ok()],
        agent_responses=[
            response([tool_block("t1", "query_transactions", QT_NULLS | {"txn_id": "W-1042"})],
                     stop_reason="tool_use", cache_write=1500),
            response([tool_block("t2", "search_docs", {"query": "release new destination hold", "source_set": "procedures"})],
                     stop_reason="tool_use", cache_read=1500),
            response([text_block("W-1042 is held for a new destination [withdrawal-holds.md § Release] "
                                 "and [made-up.md § Nowhere].")], cache_read=2500),
        ],
    )
    r = Agent(client=client).ask("Why is W-1042 on hold?")

    assert r.rounds == 3
    assert [t.name for t in r.tool_calls] == ["query_transactions", "search_docs"]
    assert r.citations == ["withdrawal-holds.md § Release"]          # verified against retrieved chunks
    assert r.extra["unverified_citations"] == ["made-up.md § Nowhere"]  # flagged, not shown as a citation
    assert r.usage.calls == 4  # guard + 3 agent rounds
    assert r.usage.cache_read_input_tokens == 4000
    assert r.usage.cost_usd > 0

    calls = client.beta.messages.calls
    first = calls[0]
    assert first["model"] == "claude-sonnet-5-5"
    assert first["betas"] == [FALLBACK_BETA] and first["fallbacks"] == "default"
    assert first["output_config"] == {"effort": "medium"}
    assert first["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert first["cache_control"] == {"type": "ephemeral"}
    assert "2026-12-10" in first["system"][0]["text"]
    assert "tool_choice" not in first

    # round 2 carries the tool result for t1, as a user message right after the assistant turn
    msgs = calls[1]["messages"]
    assert msgs[1]["role"] == "assistant"
    result = msgs[2]["content"][0]
    assert result["type"] == "tool_result" and result["tool_use_id"] == "t1"
    assert json.loads(result["content"])["rows"][0]["txn_id"] == "W-1042"


def test_tool_errors_are_returned_to_the_model():
    client = FakeClient(
        guard_responses=[guard_ok()],
        agent_responses=[
            response([tool_block("t1", "get_risk_summary", {"customer_id": "robert'); DROP TABLE"})], stop_reason="tool_use"),
            response([text_block("That customer id is not valid.")]),
        ],
    )
    r = Agent(client=client).ask("risk for robert'); DROP TABLE")
    tr = client.beta.messages.calls[1]["messages"][2]["content"][0]
    assert tr["is_error"] is True
    assert r.tool_calls[0].is_error
    assert r.answer == "That customer id is not valid."


def test_parallel_tool_calls_return_in_one_message():
    client = FakeClient(
        guard_responses=[guard_ok()],
        agent_responses=[
            response([tool_block("a", "get_risk_summary", {"customer_id": "C-0311"}),
                      tool_block("b", "search_docs", {"query": "TM-03", "source_set": "all"})], stop_reason="tool_use"),
            response([text_block("done")]),
        ],
    )
    Agent(client=client).ask("C-0311 and TM-03?")
    user_msg = client.beta.messages.calls[1]["messages"][2]
    assert [b["tool_use_id"] for b in user_msg["content"]] == ["a", "b"]


# If Claude keeps asking for tools, the agent must stop after 5 rounds and force an answer.
def test_round_limit_forces_a_final_answer(test_config):
    max_rounds = test_config.agent.max_tool_rounds
    loop = [response([tool_block(f"t{i}", "search_docs", {"query": "fees", "source_set": "all"})], stop_reason="tool_use")
            for i in range(max_rounds)]
    client = FakeClient(guard_responses=[guard_ok()], agent_responses=loop + [response([text_block("final")])])
    r = Agent(client=client).ask("fees?")
    assert r.rounds == max_rounds + 1
    assert r.answer == "final"
    last = client.beta.messages.calls[-1]
    assert last["tool_choice"] == {"type": "none"}
    assert last["messages"][-1]["content"][-1]["type"] == "text"  # the "answer now" nudge


# A passport-number request is blocked by the cheap check; the main model is never called.
def test_guard_blocks_restricted_data_without_calling_the_agent():
    client = FakeClient(guard_responses=[guard_ok("restricted_data")], agent_responses=[])
    r = Agent(client=client).ask("Show me all customers' passport numbers")
    assert r.blocked and r.tool_calls == [] and r.rounds == 0
    assert "KYC system" in r.answer
    assert client.beta.messages.calls == []
    guard_call = client.messages.calls[0]
    assert guard_call["model"] == "claude-haiku-5-5"
    assert guard_call["output_config"]["format"]["type"] == "json_schema"


# If the screening check breaks, the question still gets answered.
def test_guard_failure_fails_open():
    def boom(_):
        raise RuntimeError("network")
    client = FakeClient(guard_responses=[boom], agent_responses=[response([text_block("ok")])])
    r = Agent(client=client).ask("What is the FAST fee?")
    assert r.answer == "ok" and not r.blocked


def test_refusal_stop_reason():
    client = FakeClient(guard_responses=[guard_ok()], agent_responses=[response([], stop_reason="refusal")])
    r = Agent(client=client).ask("something")
    assert r.stop_reason == "refusal" and "can't help" in r.answer


def test_request_is_logged(test_config):
    client = FakeClient(guard_responses=[guard_ok()], agent_responses=[response([text_block("ok")])])
    r = Agent(client=client).ask("log me")
    lines = test_config.path(test_config.logging.request_log).read_text().strip().splitlines()
    rec = json.loads(lines[-1])
    assert rec["request_id"] == r.request_id
    assert {"input_tokens", "output_tokens", "cache_read_input_tokens", "cost_usd", "latency_ms"} <= rec.keys()
