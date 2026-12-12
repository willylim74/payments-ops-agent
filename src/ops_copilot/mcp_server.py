"""MCP server: the copilot's tools for any MCP client (Claude Code, Claude Desktop, Cursor, ...).

    python -m ops_copilot.mcp_server        # stdio; the client starts it, you don't

The same read-only functions the agent calls (search_docs, query_transactions, get_risk_summary)
plus the deterministic triage, exposed over the Model Context Protocol. The client's own model
does the reasoning, so this server makes no Claude calls and costs nothing to run. Every tool is
read-only and goes through the same input validation as the agent's tools.
"""

# In plain English: MCP is a standard plug, like USB for AI tools. Our agent already has three
# tools; this file offers the same tools through that plug, so Claude Code or Claude Desktop can
# use HDX's procedures and transaction data directly, without going through our API.
from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import Field

from . import db, retrieval, triage

READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

server = MCPServer(
    name="payments-ops-copilot",
    title="Payments Ops Copilot",
    instructions=(
        "Tools over the operations data of HDX (Harbourfront Digital Exchange), a fictional Singapore "
        "digital-asset exchange: its written ops procedures, MAS guidance, transactions and customer risk. "
        "All data is synthetic. Cite passages by their `citation` field, e.g. 'withdrawal-holds.md § Release'. "
        "Never suggest telling a customer that a suspicious transaction report is being considered."
    ),
)


# The functions in db.py and retrieval.py raise ToolInputError for bad input. ValueError becomes
# an MCP tool error with the message, so the client's model can correct itself.
def _run(fn, **kwargs) -> dict[str, Any]:
    try:
        return fn(**kwargs)
    except db.ToolInputError as e:
        raise ValueError(f"Invalid input: {e}") from e


@server.tool(annotations=READ_ONLY)
def search_docs(
    query: Annotated[str, Field(description="Plain-English search, e.g. 'release a withdrawal held for a new destination'.")],
    source_set: Annotated[Literal["procedures", "mas", "all"],
                          Field(description="'procedures' for HDX procedures, 'mas' for MAS guidance, 'all' for both.")] = "all",
) -> dict[str, Any]:
    """Search HDX's operations procedures (and MAS guidance, when loaded). Returns up to 5 passages,
    each with a citation. Use it for policy, process, thresholds, escalation paths, fees and timelines."""
    return _run(retrieval.search_docs, query=query, source_set=source_set)


@server.tool(annotations=READ_ONLY)
def query_transactions(
    txn_id: Annotated[str | None, Field(description="Exact transaction id, e.g. 'W-1042'.")] = None,
    customer_id: Annotated[str | None, Field(description="Customer id, e.g. 'C-0311'.")] = None,
    txn_type: Literal[db.TXN_TYPES] | None = None,  # type: ignore[valid-type]
    status: Annotated[Literal[db.STATUSES] | None,  # type: ignore[valid-type]
                      Field(description="'held' means currently on hold.")] = None,
    hold_reason: Annotated[Literal[db.HOLD_REASONS] | None,  # type: ignore[valid-type]
                           Field(description="Ever held for this reason (any current status). 'ANY' = any reason.")] = None,
    asset: Literal[db.ASSETS] | None = None,  # type: ignore[valid-type]
    min_amount_sgd: Annotated[float | None, Field(description="Minimum amount in SGD, inclusive.")] = None,
    max_amount_sgd: Annotated[float | None, Field(description="Maximum amount in SGD, inclusive.")] = None,
    start_date: Annotated[str | None, Field(description="Created on or after, YYYY-MM-DD.")] = None,
    end_date: Annotated[str | None, Field(description="Created on or before, YYYY-MM-DD.")] = None,
    group_by: Annotated[Literal[db.GROUP_BY],  # type: ignore[valid-type]
                        Field(description="'none' returns rows; anything else returns counts and SGD totals per group.")] = "none",
    limit: Annotated[int | None, Field(description="Max rows (capped at 25).")] = None,
    order_by: Annotated[Literal[tuple(db.ORDER_BY)] | None,  # type: ignore[valid-type]
                        Field(description="'newest' first (default) or 'largest' amount first.")] = None,
) -> dict[str, Any]:
    """Look up or aggregate transactions (deposits D-xxxx, withdrawals W-xxxx, trades T-xxxx).
    Filters combine with AND. Returns the match count, the SGD total, and rows or grouped counts.
    With txn_id, the risk flags on that transaction are included. Read-only, fixed queries."""
    return _run(db.query_transactions, txn_id=txn_id, customer_id=customer_id, txn_type=txn_type, status=status,
                hold_reason=hold_reason, asset=asset, min_amount_sgd=min_amount_sgd, max_amount_sgd=max_amount_sgd,
                start_date=start_date, end_date=end_date, group_by=group_by, limit=limit, order_by=order_by)


@server.tool(annotations=READ_ONLY)
def get_risk_summary(
    customer_id: Annotated[str, Field(description="Customer id, e.g. 'C-0311'.")],
) -> dict[str, Any]:
    """One customer's risk picture: KYC status, PEP, risk rating, open and escalated flags, recent
    activity, held transactions and new destinations."""
    return _run(db.get_risk_summary, customer_id=customer_id)


@server.tool(annotations=READ_ONLY)
def triage_withdrawal(
    txn_id: Annotated[str, Field(description="Held transaction id, e.g. 'W-1042'.")],
) -> dict[str, Any]:
    """Where a held withdrawal must go (Compliance L2, KYC team or Payments Ops L1) and why. Decided by
    fixed rules from the procedures, the same ones the n8n automation uses, so the result is repeatable."""
    try:
        return triage.route(txn_id.strip().upper())
    except LookupError as e:
        raise ValueError(str(e)) from e


def main() -> None:
    server.run()  # stdio: the client launches this process and talks over stdin/stdout


if __name__ == "__main__":
    main()
