"""Triage for one flagged withdrawal: who should handle it, and why.

The routing decision is made by plain code from the database, using the escalation rules in
data/docs/withdrawal-holds.md and sanctions-screening.md. The agent only writes the explanation.
Keeping the decision deterministic means it is testable, repeatable and never depends on how a
model phrased its answer; the n8n workflow branches on `escalate_to_compliance`.
"""
from __future__ import annotations

from typing import Any

from . import db

# Where a held withdrawal goes, in priority order.
COMPLIANCE, KYC, OPS = "compliance_l2", "kyc_team", "payments_ops_l1"


def route(txn_id: str, *, settings=None, db_path=None) -> dict[str, Any]:
    """Return the facts about one transaction and where it should be routed."""
    found = db.query_transactions(txn_id=txn_id, settings=settings, db_path=db_path)
    if not found["rows"]:
        raise LookupError(f"Transaction {txn_id} not found")
    txn = found["rows"][0]
    summary = db.get_risk_summary(txn["customer_id"], settings=settings, db_path=db_path)

    hold_reasons = [r for r in (txn.get("hold_reason") or "").split(",") if r]
    txn_flags = found.get("risk_flags", [])
    open_customer_flags = summary["open_flags"]
    open_high = [f for f in open_customer_flags if f["severity"] == "high" and f["status"] == "open"]

    # Each rule that fires adds a reason. The first matching group decides the route.
    compliance_reasons: list[str] = []
    if "SANCTIONS_HIT" in hold_reasons or any(f["rule_code"] == "TM-07" and f["status"] != "cleared" for f in txn_flags):
        compliance_reasons.append("Sanctions screening hit: only Compliance L2 screening can decide.")
    if len(open_high) >= 2:
        codes = ", ".join(sorted({f["rule_code"] for f in open_high}))
        compliance_reasons.append(f"{len(open_high)} open high-severity flags on the customer ({codes}).")
    if any(f["status"] == "escalated" for f in open_customer_flags):
        compliance_reasons.append("A flag on this customer is already escalated to Compliance.")

    kyc_reasons: list[str] = []
    kyc_status = summary["customer"].get("kyc_status")
    if "KYC_REFRESH_DUE" in hold_reasons or kyc_status == "refresh_due":
        kyc_reasons.append("KYC refresh is overdue: L1 cannot release, route to the KYC team.")

    if compliance_reasons:
        destination = COMPLIANCE
    elif kyc_reasons:
        destination = KYC
    else:
        destination = OPS

    return {
        "txn_id": txn["txn_id"],
        "customer_id": txn["customer_id"],
        "status": txn["status"],
        "amount_sgd": txn["amount_sgd"],
        "asset": txn["asset"],
        "hold_reasons": hold_reasons,
        "flags": [f"{f['rule_code']} ({f['severity']}, {f['status']})" for f in txn_flags],
        "route": destination,
        "escalate_to_compliance": destination == COMPLIANCE,
        "route_reasons": compliance_reasons + kyc_reasons or ["No escalation rule applies: Payments Ops L1 reviews."],
    }
