"""FastAPI service: POST /ask and GET /health.

Run: uvicorn ops_copilot.api:app --reload  (or `make serve`)
"""

# In plain English: this file turns the agent into a small web service. Other systems (a
# web page, n8n, curl) send a question over HTTP to /ask and get a JSON answer back.
# FastAPI also generates an interactive test page at http://localhost:8000/docs.
from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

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


# A quick 'are you alive?' check for monitoring: no AI call, no cost.
@app.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "agent_model": s.models.agent,
        "retrieval_backend": s.retrieval.backend,
        "db_present": s.path(s.data.db_path).exists(),
    }


# The main endpoint. 'Depends(get_agent)' lets tests swap in an agent with a fake Claude client.
@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, agent: Agent = Depends(get_agent)) -> dict[str, Any]:
    try:
        result = agent.ask(req.question)
    # Missing database -> 503 'service unavailable'; any upstream API problem -> 502 'bad gateway'.
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:  # surface API/auth errors as 502 rather than a bare 500
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}") from e
    return result.to_dict()
