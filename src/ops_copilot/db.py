"""Data tools: query_transactions and get_risk_summary.

The model never writes SQL. It fills in typed filters; this module validates them and
runs fixed, parameterised statements on a read-only SQLite connection.
"""

# This file answers questions about transactions and customers from the
# SQLite database. The AI never writes database queries itself. It can only fill in a fixed form
# (customer id, date range, status...) and this code checks every value before using it.
# That design blocks "SQL injection", where someone smuggles database commands into an input.
from __future__ import annotations

import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .config import Settings, get_settings

# The only values each filter is allowed to take. Anything else is rejected.
TXN_TYPES = ("deposit", "withdrawal", "trade")
STATUSES = ("completed", "pending", "held", "rejected", "reversed")
ASSETS = ("SGD", "USDT", "USDC", "BTC", "ETH")
HOLD_REASONS = ("LARGE_WITHDRAWAL", "NEW_DESTINATION", "VELOCITY", "DORMANT_REACTIVATION",
                "SANCTIONS_HIT", "TRAVEL_RULE_MISSING", "KYC_REFRESH_DUE", "ANY")
GROUP_BY = ("none", "status", "txn_type", "asset", "rail", "hold_reason", "day")
# Row orders the agent may ask for. Only these fixed pieces of SQL are ever used.
ORDER_BY = {"newest": "created_at DESC", "largest": "amount_sgd DESC, created_at DESC"}

# Patterns that ids must match, e.g. C-0311 for a customer and W-1042 for a withdrawal.
CUSTOMER_RE = re.compile(r"^C-\d{4}$")
TXN_RE = re.compile(r"^[DWT]-\d{4,5}$")

TXN_COLUMNS = ("txn_id, customer_id, txn_type, asset, amount, amount_sgd, rail, destination, status, "
               "hold_reason, created_at, updated_at")
# The only ways results can be grouped. The AI picks a name from this list; it can never send
# its own text into the query.
GROUP_EXPR = {  # fixed whitelist: user input never reaches the SQL text
    "status": "status",
    "txn_type": "txn_type",
    "asset": "asset",
    "rail": "rail",
    "hold_reason": "COALESCE(hold_reason, 'none')",
    "day": "substr(created_at, 1, 10)",
}


# A special error for bad input. It is sent back to the AI so it can correct itself.
class ToolInputError(ValueError):
    """Raised when the model passes an invalid filter. Returned to it as an is_error tool result."""


# Opens the database in read-only mode: even if something went wrong, nothing can be changed
# or deleted. 'query_only' is a second lock on top of that.
@contextmanager
def connect(settings: Settings | None = None, db_path: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    s = settings or get_settings()
    path = Path(db_path) if db_path else s.path(s.data.db_path)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found. Run `make data` first.")
    con = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)  # as_uri: Windows paths and spaces
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA query_only = ON")
    try:
        yield con
    finally:
        con.close()


# Small checkers: each one accepts a value only if it is on the allowed list or in the right format.
def _check_enum(name: str, value: Any, allowed: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    if value not in allowed:
        raise ToolInputError(f"{name} must be one of {list(allowed)}, got {value!r}")
    return value


def _check_date(name: str, value: Any) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value)).isoformat()
    except ValueError as e:
        raise ToolInputError(f"{name} must be a date in YYYY-MM-DD format, got {value!r}") from e


def _check_id(name: str, value: Any, pattern: re.Pattern) -> str | None:
    if value is None:
        return None
    v = str(value).strip().upper()
    if not pattern.match(v):
        raise ToolInputError(f"{name} {value!r} is not a valid id (expected e.g. "
                             f"{'C-0311' if pattern is CUSTOMER_RE else 'W-1042'})")
    return v


def _check_amount(name: str, value: Any) -> float | None:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError) as e:
        raise ToolInputError(f"{name} must be a number") from e
    if v < 0:
        raise ToolInputError(f"{name} must be zero or more")
    return v


# Look up transactions using only the filters given (any filter left as None is ignored).
# Returns how many matched, their total value in SGD, and either the rows or grouped counts.
def query_transactions(
    txn_id: str | None = None,
    customer_id: str | None = None,
    txn_type: str | None = None,
    status: str | None = None,
    hold_reason: str | None = None,
    asset: str | None = None,
    min_amount_sgd: float | None = None,
    max_amount_sgd: float | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    group_by: str | None = "none",
    limit: int | None = None,
    order_by: str | None = None,
    *,
    settings: Settings | None = None,
    db_path: str | Path | None = None,
) -> dict[str, Any]:
    s = settings or get_settings()
    # Step 1: validate every input. Any bad value stops here with a clear error.
    txn_id = _check_id("txn_id", txn_id, TXN_RE)
    customer_id = _check_id("customer_id", customer_id, CUSTOMER_RE)
    txn_type = _check_enum("txn_type", txn_type, TXN_TYPES)
    status = _check_enum("status", status, STATUSES)
    hold_reason = _check_enum("hold_reason", hold_reason, HOLD_REASONS)
    asset = _check_enum("asset", asset, ASSETS)
    group_by = _check_enum("group_by", group_by or "none", GROUP_BY)
    order_by = _check_enum("order_by", order_by or "newest", tuple(ORDER_BY))
    min_amt = _check_amount("min_amount_sgd", min_amount_sgd)
    max_amt = _check_amount("max_amount_sgd", max_amount_sgd)
    start = _check_date("start_date", start_date)
    end = _check_date("end_date", end_date)
    cap = s.data.max_rows_returned
    n = cap if limit is None else max(1, min(int(limit), cap))

    # Step 2: build the query. The text of the query only ever contains fixed pieces like
    # "status = ?"; the actual values go separately in 'params'. The database treats them as plain
    # data, never as commands. This is what makes injection impossible.
    where, params = [], []
    for col, val in (("txn_id", txn_id), ("customer_id", customer_id), ("txn_type", txn_type),
                     ("status", status), ("asset", asset)):
        if val is not None:
            where.append(f"{col} = ?")
            params.append(val)
    # A payment can have several hold reasons stored as 'A,B,C'; this matches one reason inside that list.
    if hold_reason == "ANY":
        where.append("hold_reason IS NOT NULL")
    elif hold_reason is not None:
        where.append("(',' || hold_reason || ',') LIKE ?")
        params.append(f"%,{hold_reason},%")
    if min_amt is not None:
        where.append("amount_sgd >= ?")
        params.append(min_amt)
    if max_amt is not None:
        where.append("amount_sgd <= ?")
        params.append(max_amt)
    if start is not None:
        where.append("created_at >= ?")
        params.append(start)
    # End date is inclusive: 'before the start of the next day' covers the whole end date.
    if end is not None:
        where.append("created_at < ?")
        params.append((date.fromisoformat(end) + timedelta(days=1)).isoformat())
    where_sql = ("WHERE " + " AND ".join(where)) if where else ""

    filters = {k: v for k, v in {
        "txn_id": txn_id, "customer_id": customer_id, "txn_type": txn_type, "status": status,
        "hold_reason": hold_reason, "asset": asset, "min_amount_sgd": min_amt, "max_amount_sgd": max_amt,
        "start_date": start, "end_date": end}.items() if v is not None}

    # Step 3: run the queries on the read-only connection.
    with connect(s, db_path) as con:
        total = con.execute(
            f"SELECT COUNT(*) AS n, ROUND(COALESCE(SUM(amount_sgd), 0), 2) AS total FROM transactions {where_sql}",
            params).fetchone()
        out: dict[str, Any] = {"filters": filters, "count": total["n"], "total_amount_sgd": total["total"]}
        # Grouped mode: counts and totals per group (e.g. per status) instead of individual rows.
        if group_by != "none":
            expr = GROUP_EXPR[group_by]
            rows = con.execute(
                f"SELECT {expr} AS key, COUNT(*) AS count, ROUND(SUM(amount_sgd), 2) AS total_amount_sgd "
                f"FROM transactions {where_sql} GROUP BY key ORDER BY count DESC LIMIT ?",
                [*params, 100]).fetchall()
            out["group_by"] = group_by
            out["groups"] = [dict(r) for r in rows]
        else:
            rows = con.execute(
                f"SELECT {TXN_COLUMNS} FROM transactions {where_sql} ORDER BY {ORDER_BY[order_by]} LIMIT ?",
                [*params, n]).fetchall()
            out["order_by"] = order_by
            out["rows"] = [dict(r) for r in rows]
            out["truncated"] = total["n"] > len(rows)
        # For a single transaction, also return the risk alerts (flags) raised on it.
        if txn_id is not None:
            flags = con.execute(
                "SELECT flag_id, rule_code, severity, status, created_at, note FROM risk_flags "
                "WHERE txn_id = ? ORDER BY created_at", [txn_id]).fetchall()
            out["risk_flags"] = [dict(r) for r in flags]
    return out


# One customer's full risk picture in a single call: profile, open alerts, recent activity,
# payments on hold and newly added withdrawal destinations.
def get_risk_summary(customer_id: str, *, settings: Settings | None = None,
                     db_path: str | Path | None = None) -> dict[str, Any]:
    s = settings or get_settings()
    cid = _check_id("customer_id", customer_id, CUSTOMER_RE)
    if cid is None:
        raise ToolInputError("customer_id is required")
    as_of = datetime.fromisoformat(s.data.as_of_date)
    # Date windows relative to the data's 'today': last 30 days and last 12 months.
    d30 = (as_of - timedelta(days=29)).date().isoformat()
    d365 = (as_of - timedelta(days=365)).date().isoformat()

    with connect(s, db_path) as con:
        c = con.execute(
            "SELECT customer_id, full_name, country, occupation, onboarded_at, kyc_status, kyc_tier, "
            "last_kyc_review, pep, risk_rating, risk_score FROM customers WHERE customer_id = ?", [cid]).fetchone()
        if c is None:
            raise ToolInputError(f"customer {cid} not found")
        open_flags = con.execute(
            "SELECT flag_id, txn_id, rule_code, severity, status, created_at, note FROM risk_flags "
            "WHERE customer_id = ? AND status IN ('open', 'escalated') ORDER BY created_at DESC", [cid]).fetchall()
        cleared = con.execute(
            "SELECT rule_code, severity, created_at, note FROM risk_flags WHERE customer_id = ? "
            "AND status = 'cleared' AND created_at >= ? ORDER BY created_at DESC", [cid, d365]).fetchall()
        activity = con.execute(
            "SELECT txn_type, COUNT(*) AS count, ROUND(SUM(amount_sgd), 2) AS total_amount_sgd "
            "FROM transactions WHERE customer_id = ? AND created_at >= ? GROUP BY txn_type", [cid, d30]).fetchall()
        held = con.execute(
            f"SELECT {TXN_COLUMNS} FROM transactions WHERE customer_id = ? AND status = 'held' "
            "ORDER BY created_at DESC", [cid]).fetchall()
        new_dest = con.execute(
            "SELECT destination, kind, added_at FROM destinations WHERE customer_id = ? AND added_at >= ? "
            "ORDER BY added_at DESC", [cid, d30]).fetchall()

    profile = dict(c)
    # PEP = politically exposed person (e.g. a senior public official), which raises AML risk.
    profile["pep"] = bool(profile["pep"])
    return {
        "as_of": s.data.as_of_date,
        "customer": profile,
        "open_flags": [dict(r) for r in open_flags],
        "cleared_flags_last_12m": [dict(r) for r in cleared],
        "activity_last_30d": [dict(r) for r in activity],
        "held_transactions": [dict(r) for r in held],
        "destinations_added_last_30d": [dict(r) for r in new_dest],
    }
