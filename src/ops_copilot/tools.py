"""Tool schemas the agent sees, and the dispatch table that runs them.

Schemas use strict mode, so every tool_use input matches its schema exactly. Optional
filters are expressed as required-but-nullable fields, which strict mode requires.
Values are validated again in db.py / retrieval.py before anything runs.
"""

# This file is the menu of actions the AI may take. Each entry has a name,
# a description the AI reads to decide when to use it, and a strict form (schema) for its inputs.
# The bottom of the file connects each menu item to the Python function that actually runs it.
from __future__ import annotations

import json
from typing import Any, Callable

from . import db, retrieval


# Helpers: 'nullable' means the AI may leave this field empty (None) when it does not need it.
def _nullable(schema: dict) -> dict:
    return {"anyOf": [schema, {"type": "null"}]}


def _nullable_enum(values: tuple[str, ...], description: str) -> dict:
    return {**_nullable({"type": "string", "enum": list(values)}), "description": description}


# Tool 1: search the written procedures, like a smart search box over the policy manual.
SEARCH_DOCS = {
    "name": "search_docs",
    "description": (
        "Search HDX's internal operations procedures (and MAS guidance, when loaded) and return the most "
        "relevant passages with citations. Use it for any question about policy, process, thresholds, "
        "escalation paths, fees, timelines or what ops should do next. Returns up to 5 passages, each with "
        "a `citation` like 'withdrawal-holds.md § Release' that you must cite."
    ),
    # strict = the API guarantees the AI's inputs exactly match this form, no extra or missing fields.
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string",
                      "description": "A focused search query in plain English, e.g. 'release a withdrawal held for a new destination'."},
            "source_set": {"type": "string", "enum": list(retrieval.SOURCE_SETS),
                           "description": "'procedures' for HDX procedures, 'mas' for MAS regulatory guidance, 'all' for both."},
        },
        "required": ["query", "source_set"],
        "additionalProperties": False,
    },
}

# Tool 2: look up or count transactions using the fixed filters defined in db.py.
QUERY_TRANSACTIONS = {
    "name": "query_transactions",
    "description": (
        "Look up or aggregate transactions in the ops database (deposits D-xxxx, withdrawals W-xxxx, trades "
        "T-xxxx). Filters are combined with AND; pass null for filters you do not need. Returns the match "
        "count, the total in SGD, and either the newest matching rows or grouped counts. When txn_id is "
        "given, the risk flags linked to that transaction are included. Amounts are in SGD. Dates are "
        "inclusive YYYY-MM-DD. This tool cannot return identity documents or full account numbers."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {
            "txn_id": {**_nullable({"type": "string"}), "description": "Exact transaction id, e.g. 'W-1042'."},
            "customer_id": {**_nullable({"type": "string"}), "description": "Customer id, e.g. 'C-0311'."},
            "txn_type": _nullable_enum(db.TXN_TYPES, "Transaction type."),
            "status": _nullable_enum(db.STATUSES, "Current status. 'held' means currently on hold."),
            "hold_reason": _nullable_enum(
                db.HOLD_REASONS,
                "Transactions that were ever held for this reason (any current status). 'ANY' = held for any reason."),
            "asset": _nullable_enum(db.ASSETS, "Asset."),
            "min_amount_sgd": {**_nullable({"type": "number"}), "description": "Minimum amount in SGD, inclusive."},
            "max_amount_sgd": {**_nullable({"type": "number"}), "description": "Maximum amount in SGD, inclusive."},
            "start_date": {**_nullable({"type": "string"}), "description": "Created on or after this date, YYYY-MM-DD."},
            "end_date": {**_nullable({"type": "string"}), "description": "Created on or before this date, YYYY-MM-DD."},
            "group_by": {"type": "string", "enum": list(db.GROUP_BY),
                         "description": "'none' returns rows; any other value returns counts and SGD totals per group."},
            "limit": {**_nullable({"type": "integer"}), "description": "Max rows to return (capped at 25). Null for the default."},
            "order_by": _nullable_enum(tuple(db.ORDER_BY),
                                       "Row order: 'newest' first (default) or 'largest' amount first."),
        },
        "required": ["txn_id", "customer_id", "txn_type", "status", "hold_reason", "asset", "min_amount_sgd",
                     "max_amount_sgd", "start_date", "end_date", "group_by", "limit", "order_by"],
        "additionalProperties": False,
    },
}

# Tool 3: a one-call summary of a single customer's risk.
GET_RISK_SUMMARY = {
    "name": "get_risk_summary",
    "description": (
        "Return one customer's risk picture: profile (KYC status and tier, last KYC review, PEP, risk rating "
        "and score), open and escalated risk flags, flags cleared in the last 12 months, activity in the last "
        "30 days, currently held transactions and destinations added in the last 30 days. Use it for "
        "'risk profile', 'is this customer risky', or before recommending what to do with a held payment."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"customer_id": {"type": "string", "description": "Customer id, e.g. 'C-0311'."}},
        "required": ["customer_id"],
        "additionalProperties": False,
    },
}

# The list sent to Claude with every request. Its order and text never change, so Anthropic
# can cache it and charge much less for it on repeat requests.
TOOLS: list[dict] = [SEARCH_DOCS, QUERY_TRANSACTIONS, GET_RISK_SUMMARY]  # order is fixed: it is part of the cache prefix

# Maps each tool name to the Python function that does the work.
HANDLERS: dict[str, Callable[..., dict]] = {
    "search_docs": lambda **kw: retrieval.search_docs(**kw),
    "query_transactions": lambda **kw: db.query_transactions(**kw),
    "get_risk_summary": lambda **kw: db.get_risk_summary(**kw),
}


# Runs one tool the AI asked for. Any problem (bad input, unknown tool, crash) becomes an error
# message for the AI instead of crashing the whole program, so it can try again or explain.
def run_tool(name: str, tool_input: dict[str, Any]) -> tuple[str, bool, dict | None]:
    """Run a tool. Returns (content for the tool_result, is_error, parsed result or None)."""
    handler = HANDLERS.get(name)
    if handler is None:
        return f"Unknown tool: {name}", True, None
    try:
        result = handler(**tool_input)
    except db.ToolInputError as e:
        return f"Invalid input: {e}", True, None
    except TypeError as e:  # unexpected or missing arguments
        return f"Invalid arguments for {name}: {e}", True, None
    except Exception as e:  # keep the loop alive; the model can recover or report the failure
        return f"{name} failed: {type(e).__name__}: {e}", True, None
    return json.dumps(result, default=str, ensure_ascii=False), False, result
