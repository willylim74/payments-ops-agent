"""FastAPI service: POST /ask, POST /events/flagged-withdrawal and GET /health.

Run: uvicorn ops_copilot.api:app --reload  (or `make serve`)
"""

# This file turns the agent into a small web service. Other systems (a
# web page, n8n, curl) send a question over HTTP to /ask and get a JSON answer back.
# FastAPI also generates an interactive test page at http://localhost:8000/docs.
from __future__ import annotations

import os
import threading
from datetime import date
from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import db, triage
from .agent import Agent
from .config import get_settings

app = FastAPI(title="Ops Copilot", version="0.1.0",
              description="Claude tool-calling agent for payments-exchange operations questions.")


# The shape of an incoming request: just a question of 3 to 2,000 characters. Anything else is rejected.
class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000,
                          examples=["Why is W-1042 on hold, and what should ops do next?"])


# The shapes of the reply, so callers always get the same fields.
class ToolCallOut(BaseModel):
    name: str
    input: dict[str, Any]
    is_error: bool
    round: int


class AskResponse(BaseModel):
    request_id: str
    answer: str
    citations: list[str]
    sources: list[str]
    tool_calls: list[ToolCallOut]
    cost_usd: float
    usage: dict[str, Any]
    latency_ms: int
    rounds: int
    model: str
    blocked: bool


# Create the agent once and reuse it for every request.
@lru_cache(maxsize=1)
def get_agent() -> Agent:
    return Agent()


# Spend guard for a public copy of the demo. OPS_COPILOT_DAILY_LIMIT caps how many questions per
# day may call Claude (unset or 0 = no cap, the default for local runs). The count lives in memory
# and resets at midnight UTC or on restart; the Anthropic Console spend limit is the hard backstop.
_quota_lock = threading.Lock()
_quota: dict[str, Any] = {"day": None, "used": 0}


def daily_limit() -> int:
    try:
        return max(int(os.environ.get("OPS_COPILOT_DAILY_LIMIT", "0")), 0)
    except ValueError:
        return 0


def take_quota() -> None:
    limit = daily_limit()
    if not limit:
        return
    with _quota_lock:
        today = date.today().isoformat()
        if _quota["day"] != today:
            _quota.update(day=today, used=0)
        if _quota["used"] >= limit:
            raise HTTPException(status_code=429, detail=(
                f"This public demo has used its {limit} questions for today. "
                "Please try again tomorrow, or run it locally with ./run.sh."))
        _quota["used"] += 1


def quota_status() -> dict[str, Any] | None:
    limit = daily_limit()
    if not limit:
        return None
    with _quota_lock:
        used = _quota["used"] if _quota["day"] == date.today().isoformat() else 0
    return {"limit": limit, "used": used}


# A quick 'are you alive?' check for monitoring: no AI call, no cost.
@app.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "agent_model": s.models.agent,
        "retrieval_backend": s.retrieval.backend,
        "db_present": s.path(s.data.db_path).exists(),
        "daily_quota": quota_status(),
    }


# The main endpoint. 'Depends(get_agent)' lets tests swap in an agent with a fake Claude client.
@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, agent: Agent = Depends(get_agent)) -> dict[str, Any]:
    take_quota()
    try:
        result = agent.ask(req.question)
    # Missing database -> 503 'service unavailable'; any upstream API problem -> 502 'bad gateway'.
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:  # surface API/auth errors as 502 rather than a bare 500
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}") from e
    return result.to_dict()


# An event from a monitoring system (or n8n): a withdrawal was flagged and held.
class FlaggedWithdrawal(BaseModel):
    txn_id: str = Field(..., pattern=r"^\s*[WwDdTt]-\d{4}\s*$", examples=["W-1042"])
    explain: bool = Field(True, description="Ask the agent to explain the hold. False skips the Claude call (free).")


# The withdrawals currently on hold, each with the route the triage rules would pick. The chat
# page uses this to fill its "Flag to n8n" list; it reads the database only, so it costs nothing.
@app.get("/events/held-withdrawals")
def held_withdrawals() -> dict[str, Any]:
    try:
        found = db.query_transactions(txn_type="withdrawal", status="held", order_by="newest")
        rows = []
        for t in found["rows"]:
            r = triage.route(t["txn_id"])
            rows.append({k: r[k] for k in ("txn_id", "customer_id", "amount_sgd", "asset", "hold_reasons", "route")})
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    return {"withdrawals": rows}


# Triage one held withdrawal. The route comes from fixed rules over the database (see triage.py),
# so automation can branch on it safely; the agent adds the explanation and next steps with citations.
@app.post("/events/flagged-withdrawal")
def flagged_withdrawal(event: FlaggedWithdrawal, agent: Agent = Depends(get_agent)) -> dict[str, Any]:
    txn_id = event.txn_id.strip().upper()
    try:
        out = triage.route(txn_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    out.update(answer=None, citations=[], cost_usd=0.0, request_id=None)
    if event.explain:
        take_quota()
        try:
            result = agent.ask(f"Why is {txn_id} on hold, and what should ops do next?").to_dict()
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}") from e
        out.update(answer=result["answer"], citations=result["citations"],
                   cost_usd=result["cost_usd"], request_id=result["request_id"])
    return out
