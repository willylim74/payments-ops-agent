"""HTTP client the chat page uses for the "Flag to n8n" panel.

The panel plays the part of the monitoring system: it sends a flagged-withdrawal event to the
n8n webhook, exactly like scripts/flag_withdrawal.sh, and shows what came back. n8n then calls
the API, branches on the route and builds the alert, so the page shows the whole automation
without needing Slack.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import httpx


class N8nError(RuntimeError):
    pass


# One held withdrawal in the panel's list, with the route the rules would pick.
@dataclass(frozen=True)
class HeldWithdrawal:
    txn_id: str
    customer_id: str
    amount_sgd: float
    asset: str
    hold_reasons: list[str]
    route: str

    @property
    def label(self) -> str:
        return f"{self.txn_id} · SGD {self.amount_sgd:,.0f} {self.asset}"


# What the n8n webhook replied: the triage from the API plus what n8n did with it.
@dataclass(frozen=True)
class TriageRun:
    txn_id: str
    customer_id: str
    route: str
    escalate_to_compliance: bool
    route_reasons: list[str]
    delivered_via: str
    alert: str = ""
    answer: str | None = None
    citations: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    execution_id: str | None = None
    amount_sgd: float = 0.0
    asset: str = ""


ROUTE_LABELS = {
    "compliance_l2": "Compliance L2",
    "kyc_team": "KYC team",
    "payments_ops_l1": "Payments Ops L1",
}


def parse_run(body: Any) -> TriageRun:
    if not isinstance(body, dict) or not isinstance(body.get("triage"), dict):
        raise N8nError(f"n8n replied, but not with a triage result: {str(body)[:300]}")
    t = body["triage"]
    try:
        return TriageRun(
            txn_id=str(t["txn_id"]),
            customer_id=str(t["customer_id"]),
            route=str(t["route"]),
            escalate_to_compliance=bool(t["escalate_to_compliance"]),
            route_reasons=[str(r) for r in t.get("route_reasons") or []],
            delivered_via=str(body.get("delivered_via", "")),
            alert=str(body.get("message") or ""),
            answer=t.get("answer"),
            citations=[str(c) for c in t.get("citations") or []],
            cost_usd=float(t.get("cost_usd") or 0.0),
            execution_id=str(body["execution_id"]) if body.get("execution_id") else None,
            amount_sgd=float(t.get("amount_sgd") or 0.0),
            asset=str(t.get("asset") or ""),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise N8nError(f"The triage result is missing or has a malformed field: {e}") from e


def _detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:300]
    if isinstance(body, dict):
        return str(body.get("detail") or body.get("message") or body)[:300]
    return str(body)[:300]


class N8nClient:
    """n8n_url is where this process reaches n8n (http://n8n:5678 inside Docker);
    public_url is where the person's browser reaches it, for the links on the page."""

    WORKFLOW_ID = "OpsCopilotTriage"

    def __init__(self, n8n_url: str, public_url: str, api_url: str, timeout_s: float = 180,
                 http: httpx.Client | None = None, api_http: httpx.Client | None = None):
        self.n8n_url = n8n_url.rstrip("/")
        self.public_url = public_url.rstrip("/")
        self.http = http or httpx.Client(base_url=self.n8n_url, timeout=timeout_s)
        self.api_http = api_http or httpx.Client(base_url=api_url.rstrip("/"), timeout=15)

    def ready(self) -> bool:
        try:
            return self.http.get("/healthz", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def held_withdrawals(self) -> list[HeldWithdrawal]:
        try:
            resp = self.api_http.get("/events/held-withdrawals")
        except httpx.HTTPError as e:
            raise N8nError(f"Cannot reach the API: {type(e).__name__}: {e}") from e
        if resp.status_code != 200:
            raise N8nError(f"API returned HTTP {resp.status_code}: {_detail(resp)}")
        return [HeldWithdrawal(txn_id=w["txn_id"], customer_id=w["customer_id"], amount_sgd=float(w["amount_sgd"]),
                               asset=w["asset"], hold_reasons=list(w.get("hold_reasons") or []), route=w["route"])
                for w in resp.json().get("withdrawals", [])]

    def flag(self, txn_id: str, explain: bool) -> TriageRun:
        try:
            resp = self.http.post("/webhook/flagged-withdrawal", json={"txn_id": txn_id, "explain": explain})
        except httpx.HTTPError as e:
            raise N8nError(f"Cannot reach n8n at {self.n8n_url}: {type(e).__name__}: {e}") from e
        if resp.status_code != 200:
            raise N8nError(f"n8n returned HTTP {resp.status_code}: {_detail(resp)}")
        try:
            body = resp.json()
        except ValueError as e:
            raise N8nError(f"n8n did not reply with JSON: {resp.text[:300]}") from e
        return parse_run(body)

    def execution_link(self, run: TriageRun) -> str:
        base = f"{self.public_url}/workflow/{self.WORKFLOW_ID}/executions"
        return f"{base}/{run.execution_id}" if run.execution_id else base
