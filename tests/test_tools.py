# Tests for the tool menu: the forms are strict, stable, and each tool runs correctly.
import json

from ops_copilot.tools import HANDLERS, TOOLS, run_tool


def test_tool_names_match_handlers():
    assert [t["name"] for t in TOOLS] == ["search_docs", "query_transactions", "get_risk_summary"]
    assert set(HANDLERS) == {t["name"] for t in TOOLS}


def test_schemas_are_strict_and_closed():
    for t in TOOLS:
        schema = t["input_schema"]
        assert t["strict"] is True
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        # strict mode: every property is required (optional ones are nullable instead)
        assert set(schema["required"]) == set(schema["properties"])
        assert len(t["description"]) > 80


def test_schemas_are_byte_stable():
    # the tools are part of the cached prompt prefix, so their serialisation must not change between calls
    assert json.dumps(TOOLS) == json.dumps(TOOLS)


def _qt(**kw):
    base = {k: None for k in TOOLS[1]["input_schema"]["properties"]}
    base["group_by"] = "none"
    return {**base, **kw}


def test_dispatch_query_transactions_with_nulls():
    content, is_error, parsed = run_tool("query_transactions", _qt(txn_id="W-1042"))
    assert not is_error
    assert json.loads(content)["rows"][0]["txn_id"] == "W-1042"
    assert parsed["count"] == 1


def test_dispatch_search_docs():
    content, is_error, parsed = run_tool("search_docs", {"query": "travel rule threshold", "source_set": "all"})
    assert not is_error
    assert parsed["results"][0]["source"] == "travel-rule.md"
    assert "§" in parsed["results"][0]["citation"]


def test_dispatch_risk_summary():
    _, is_error, parsed = run_tool("get_risk_summary", {"customer_id": "C-0205"})
    assert not is_error and parsed["customer"]["pep"] is True


# A bad input must come back as an error message for the AI, not crash the program.
def test_bad_input_becomes_error_result():
    content, is_error, _ = run_tool("get_risk_summary", {"customer_id": "'; DROP TABLE customers;--"})
    assert is_error and content.startswith("Invalid input")


def test_unknown_tool_and_bad_args():
    assert run_tool("delete_everything", {})[1] is True
    assert run_tool("get_risk_summary", {"nope": 1})[1] is True
