# Tests for the MCP server: an in-process MCP client lists and calls the tools, as Claude Code would.
import asyncio
import json

from mcp import Client

from ops_copilot.mcp_server import server


def call(name: str, args: dict):
    async def go():
        async with Client(server) as c:
            return await c.call_tool(name, args)
    return asyncio.run(go())


def payload(result) -> dict:
    if result.structured_content:
        return result.structured_content
    return json.loads(result.content[0].text)


def test_lists_the_four_read_only_tools():
    async def go():
        async with Client(server) as c:
            return (await c.list_tools()).tools
    tools = {t.name: t for t in asyncio.run(go())}
    assert set(tools) == {"search_docs", "query_transactions", "get_risk_summary", "triage_withdrawal"}
    assert all(t.annotations.read_only_hint for t in tools.values())
    # Only the essential inputs are required, so a client's model is not forced to send 13 nulls.
    assert tools["query_transactions"].input_schema.get("required", []) == []
    assert tools["search_docs"].input_schema["required"] == ["query"]


def test_query_transactions_returns_the_planted_case():
    r = call("query_transactions", {"txn_id": "W-1042"})
    assert not r.is_error
    body = payload(r)
    assert body["rows"][0]["customer_id"] == "C-0311"


def test_search_docs_returns_citations():
    body = payload(call("search_docs", {"query": "release a withdrawal held for a new destination"}))
    assert body["results"] and "§" in body["results"][0]["citation"]


def test_triage_matches_the_rules():
    body = payload(call("triage_withdrawal", {"txn_id": "w-1088"}))
    assert body["route"] == "compliance_l2" and body["escalate_to_compliance"] is True


def test_bad_input_is_a_tool_error_not_a_crash():
    assert call("query_transactions", {"txn_id": "DROP TABLE"}).is_error
    assert call("triage_withdrawal", {"txn_id": "W-9999"}).is_error
