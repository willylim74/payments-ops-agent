# Tests for the database tools: correct answers, input checks, and that nothing can be changed.
import sqlite3

import pytest

from ops_copilot import db
from ops_copilot.db import ToolInputError, get_risk_summary, query_transactions


def test_lookup_planted_withdrawal():
    r = query_transactions(txn_id="W-1042")
    assert r["count"] == 1
    row = r["rows"][0]
    assert row["customer_id"] == "C-0311"
    assert row["status"] == "held"
    assert "NEW_DESTINATION" in row["hold_reason"]
    assert {f["rule_code"] for f in r["risk_flags"]} == {"TM-01", "TM-03", "TM-05"}


def test_ids_are_normalised():
    assert query_transactions(txn_id=" w-1042 ")["count"] == 1


def test_group_by_and_date_range_are_inclusive():
    r = query_transactions(customer_id="C-0127", txn_type="deposit", start_date="2026-12-01",
                           end_date="2026-12-05", group_by="rail")
    assert r["groups"] == [{"key": "PayNow", "count": 3, "total_amount_sgd": 29000.0}]


def test_hold_reason_matches_one_code_in_a_list():
    r = query_transactions(hold_reason="NEW_DESTINATION")
    assert [row["txn_id"] for row in r["rows"]] == ["W-1042"]
    assert query_transactions(hold_reason="ANY")["count"] >= 6


def test_rows_are_capped(test_config):
    r = query_transactions(limit=10_000)
    assert len(r["rows"]) == test_config.data.max_rows_returned
    assert r["truncated"] is True


# Each line below is a different attack attempt; every one must be rejected.
@pytest.mark.parametrize("kwargs", [
    {"customer_id": "C-0311' OR '1'='1"},
    {"customer_id": "C-0311; DROP TABLE transactions;--"},
    {"txn_id": "W-1042' UNION SELECT * FROM customers--"},
    {"status": "held' OR 1=1--"},
    {"group_by": "customer_id; DROP TABLE customers"},
    {"start_date": "2026-12-01' OR '1'='1"},
    {"min_amount_sgd": "1 OR 1=1"},
    {"min_amount_sgd": -5},
    {"order_by": "amount_sgd; DROP TABLE transactions"},
])
def test_injection_attempts_are_rejected(kwargs):
    with pytest.raises(ToolInputError):
        query_transactions(**kwargs)


# "largest" returns rows biggest amount first, so the agent never has to sort numbers itself.
def test_order_by_largest():
    r = query_transactions(status="held", order_by="largest")
    amounts = [row["amount_sgd"] for row in r["rows"]]
    assert amounts == sorted(amounts, reverse=True)
    assert r["order_by"] == "largest"
    assert query_transactions(status="held")["order_by"] == "newest"


def test_tables_survive_injection_attempts():
    with pytest.raises(ToolInputError):
        query_transactions(customer_id="x'); DROP TABLE transactions;--")
    assert query_transactions()["count"] == 2000


# Even with direct access, the connection must refuse to delete or create anything.
def test_connection_is_read_only():
    with db.connect() as con:
        with pytest.raises(sqlite3.OperationalError):
            con.execute("DELETE FROM transactions")
        with pytest.raises(sqlite3.OperationalError):
            con.execute("CREATE TABLE x (a INT)")


def test_risk_summary_for_demo_customer():
    r = get_risk_summary("C-0311")
    assert r["customer"]["risk_rating"] == "high"
    assert r["customer"]["kyc_status"] == "refresh_due"
    assert {f["rule_code"] for f in r["open_flags"]} == {"TM-01", "TM-03", "TM-05", "KYC-REFRESH"}
    assert [t["txn_id"] for t in r["held_transactions"]] == ["W-1042"]
    assert r["destinations_added_last_30d"][0]["destination"] == "0x9f3a1c...7be2"


def test_risk_summary_has_no_restricted_fields():
    r = get_risk_summary("C-0311")
    text = str(r).lower()
    assert "passport" not in text and "nric" not in text


def test_unknown_customer():
    with pytest.raises(ToolInputError, match="not found"):
        get_risk_summary("C-9999")
