"""HTTP client the Streamlit page uses to call the Ops Copilot API (POST /ask, GET /health)."""

# In plain English: the chat page (ui/app.py) does not talk to Claude itself. It sends the
# question to the API over HTTP, the same way curl or n8n would, and this file turns the JSON
# reply into tidy Python objects the page can display. Keeping this out of the page means it
# can be tested without a browser.
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx


# Raised for anything the page should show as an error: API down, bad question, upstream failure.
class CopilotError(RuntimeError):
    pass


# One tool the agent called while answering, e.g. query_transactions with its inputs.
@dataclass(frozen=True)
class ToolCall:
    name: str
    input: dict[str, Any]
    is_error: bool = False
    round: int = 0


# The parts of an /ask reply the page displays.
@dataclass(frozen=True)
class Answer:
    request_id: str
    answer: str
    citations: list[str]
    sources: list[str]
    tool_calls: list[ToolCall]
    cost_usd: float
    input_tokens: int
    output_tokens: int
    cache_hit_rate: float
    latency_ms: int
    rounds: int
    model: str
    blocked: bool


# What GET /health reports: which model answers, which search engine, and whether the database exists.
@dataclass(frozen=True)
class Health:
    ok: bool
    agent_model: str = ""
    retrieval_backend: str = ""
    db_present: bool = False
    error: str = ""


# Turns the JSON from POST /ask into an Answer, failing loudly if a required field is missing.
def parse_answer(body: Any) -> Answer:
    if not isinstance(body, dict):
        raise CopilotError("The API reply is not a JSON object.")
    try:
        usage = body.get("usage") or {}
        return Answer(
            request_id=str(body["request_id"]),
            answer=str(body["answer"]),
            citations=[str(c) for c in body.get("citations") or []],
            sources=[str(s) for s in body.get("sources") or []],
            tool_calls=[ToolCall(name=str(t["name"]), input=dict(t.get("input") or {}),
                                 is_error=bool(t.get("is_error", False)), round=int(t.get("round", 0)))
                        for t in body.get("tool_calls") or []],
            cost_usd=float(body.get("cost_usd", 0.0)),
            input_tokens=int(usage.get("input_tokens", 0)) + int(usage.get("cache_read_input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            cache_hit_rate=float(usage.get("cache_hit_rate", 0.0)),
            latency_ms=int(body.get("latency_ms", 0)),
            rounds=int(body.get("rounds", 0)),
            model=str(body.get("model", "")),
            blocked=bool(body.get("blocked", False)),
        )
    except (KeyError, TypeError, ValueError) as e:
        raise CopilotError(f"The API reply is missing or has a malformed field: {e}") from e


# FastAPI puts error messages in 'detail': a string for 502/503, a list of problems for 422.
def _error_detail(resp: httpx.Response) -> str:
    try:
        detail = resp.json().get("detail")
    except ValueError:
        return resp.text[:300]
    if isinstance(detail, list):
        return "; ".join(str(d.get("msg", d)) for d in detail)
    return str(detail)


# What the page needs from a backend. The real API client and the mock both provide it.
class Copilot(Protocol):
    def health(self) -> Health: ...

    def ask(self, question: str) -> Answer: ...


# Talks to the real API. 'http' can be swapped for FastAPI's TestClient in tests.
class ApiClient:
    def __init__(self, base_url: str, timeout_s: float, http: httpx.Client | None = None):
        self.http = http or httpx.Client(base_url=base_url.rstrip("/"), timeout=timeout_s)

    def health(self) -> Health:
        try:
            resp = self.http.get("/health", timeout=5)
            resp.raise_for_status()
            body = resp.json()
        except (httpx.HTTPError, ValueError) as e:
            return Health(ok=False, error=f"{type(e).__name__}: {e}")
        return Health(ok=body.get("status") == "ok", agent_model=str(body.get("agent_model", "")),
                      retrieval_backend=str(body.get("retrieval_backend", "")),
                      db_present=bool(body.get("db_present", False)))

    def ask(self, question: str) -> Answer:
        try:
            resp = self.http.post("/ask", json={"question": question})
        except httpx.HTTPError as e:
            raise CopilotError(f"Cannot reach the API: {type(e).__name__}: {e}") from e
        if resp.status_code != 200:
            raise CopilotError(f"API returned HTTP {resp.status_code}: {_error_detail(resp)}")
        try:
            body = resp.json()
        except ValueError as e:
            raise CopilotError("The API reply is not JSON.") from e
        return parse_answer(body)


# A stand-in for demos without the API running. Every answer starts with [MOCK] so it is
# never mistaken for a real one.
class MockClient:
    def health(self) -> Health:
        return Health(ok=True, agent_model="mock", retrieval_backend="mock", db_present=True)

    def ask(self, question: str) -> Answer:
        time.sleep(0.3)
        return parse_answer({
            "request_id": "mock",
            "answer": ("[MOCK] The API is not connected, so this is a placeholder. A real answer to "
                       f"“{question}” would quote the procedures, like "
                       "[withdrawal-holds.md § Release], and the data the tools returned."),
            "citations": ["withdrawal-holds.md § Release"],
            "sources": ["withdrawal-holds.md"],
            "tool_calls": [{"name": "query_transactions", "input": {"txn_id": "W-1042"}, "is_error": False, "round": 1}],
            "usage": {"input_tokens": 300, "output_tokens": 180, "cache_read_input_tokens": 2400,
                      "cache_creation_input_tokens": 0, "cache_hit_rate": 0.889},
            "cost_usd": 0.0027, "latency_ms": 300, "rounds": 2, "model": "mock", "blocked": False,
        })


# Picks the real client or the mock, from the 'ui' section of config.yaml.
def build_client(base_url: str, timeout_s: float, use_mock: bool) -> Copilot:
    return MockClient() if use_mock else ApiClient(base_url, timeout_s)
