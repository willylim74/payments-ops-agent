"""FastAPI service: POST /ask and GET /health.

Run: uvicorn ops_copilot.api:app --reload  (or `make serve`)
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from .agent import Agent
from .config import get_settings

app = FastAPI(title="Ops Copilot", version="0.1.0",
              description="Claude tool-calling agent for payments-exchange operations questions.")


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=2000,
                          examples=["Why is W-1042 on hold, and what should ops do next?"])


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


@lru_cache(maxsize=1)
def get_agent() -> Agent:
    return Agent()


@app.get("/health")
def health() -> dict[str, Any]:
    s = get_settings()
    return {
        "status": "ok",
        "agent_model": s.models.agent,
        "retrieval_backend": s.retrieval.backend,
        "db_present": s.path(s.data.db_path).exists(),
    }


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, agent: Agent = Depends(get_agent)) -> dict[str, Any]:
    try:
        result = agent.ask(req.question)
    except FileNotFoundError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e
    except Exception as e:  # surface API/auth errors as 502 rather than a bare 500
        raise HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}") from e
    return result.to_dict()
