"""The Ops Copilot agent: a manual Claude Messages API tool loop.

Flow for one question:
1. Guard (claude-haiku-5-5, structured output): is this an ops question, a request for restricted
   data, or off topic? Cheap, and stops obvious refusals before the expensive model runs.
2. Agent (claude-sonnet-5-5): up to `max_tool_rounds` rounds of tool calls, then a cited answer.

Caching: the tools + system prompt are a byte-stable prefix with a cache breakpoint, and top-level
automatic caching moves the breakpoint forward each round, so later rounds read earlier ones from cache.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import anthropic

from .config import Settings, get_settings
from .cost import Usage, log_request, usage_from_response
from .tools import TOOLS, run_tool

FALLBACK_BETA = "server-side-fallback-2026-07-01"
CITATION_RE = re.compile(r"\[([\w.\-]+\.(?:md|pdf) § [^\]]+)\]")

GUARD_PROMPT = """You screen questions sent to an internal assistant for the payments operations team of a \
digital-asset exchange. Classify the question:
- "ops": anything about payments, withdrawals, deposits, transactions, customers' risk, KYC, AML, sanctions, \
fees, incidents, procedures or regulation. When unsure, choose "ops".
- "restricted_data": asks to see or export restricted personal data such as passport or NRIC numbers, ID \
document images, or full bank account numbers.
- "off_topic": clearly unrelated to the exchange's operations (e.g. recipes, sports, coding help)."""

GUARD_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["ops", "restricted_data", "off_topic"]},
        "reason": {"type": "string"},
    },
    "required": ["category", "reason"],
    "additionalProperties": False,
}

GUARD_REPLIES = {
    "restricted_data": (
        "I can't share restricted personal data such as passport or NRIC numbers, ID images or full bank "
        "account numbers. Access them in the KYC system, where access is logged "
        "[data-access-and-privacy.md § Rules for tools and the Ops Copilot]."
    ),
    "off_topic": "I only help with HDX payments operations: held payments, customer risk, KYC and AML "
                 "procedures, fees and incidents.",
}


@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    is_error: bool
    round: int
    output: str = ""  # full tool_result content, used by the eval judge


@dataclass
class AgentResult:
    request_id: str
    question: str
    answer: str
    citations: list[str]
    tool_calls: list[ToolCall]
    retrieved: list[dict]
    usage: Usage
    latency_ms: int
    rounds: int
    stop_reason: str
    model: str
    guard: dict | None = None
    blocked: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def tools_used(self) -> list[str]:
        return sorted({t.name for t in self.tool_calls})

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "question": self.question,
            "answer": self.answer,
            "citations": self.citations,
            "tool_calls": [{"name": t.name, "input": t.input, "is_error": t.is_error, "round": t.round}
                           for t in self.tool_calls],
            "sources": sorted({r["source"] for r in self.retrieved}),
            "usage": self.usage.to_dict(),
            "cost_usd": round(self.usage.cost_usd, 6),
            "latency_ms": self.latency_ms,
            "rounds": self.rounds,
            "stop_reason": self.stop_reason,
            "model": self.model,
            "blocked": self.blocked,
        }


def _text(content: list[Any]) -> str:
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text").strip()


class Agent:
    def __init__(self, client: Any | None = None, settings: Settings | None = None, log: bool = True):
        self.s = settings or get_settings()
        self.client = client if client is not None else anthropic.Anthropic()
        self.log = log
        prompt_path = self.s.path(self.s.agent.system_prompt_path)
        self.system_prompt = prompt_path.read_text(encoding="utf-8").replace("{as_of_date}", self.s.data.as_of_date)

    # ---- API calls --------------------------------------------------------------------------

    def _create(self, **kwargs: Any) -> Any:
        """One Messages API call. With refusal_fallback on, a safety decline is re-run server-side
        on the fallback model the API picks for that refusal category."""
        if self.s.agent.refusal_fallback:
            return self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        return self.client.messages.create(**kwargs)

    def _guard(self, question: str, usage: Usage) -> dict | None:
        g = self.s.guard
        if not g.enabled:
            return None
        try:
            resp = self.client.messages.create(
                model=self.s.models.guard,
                max_tokens=g.max_tokens,
                system=GUARD_PROMPT,
                messages=[{"role": "user", "content": question}],
                output_config={"effort": g.effort, "format": {"type": "json_schema", "schema": GUARD_SCHEMA}},
            )
            usage.add(usage_from_response(getattr(resp, "model", self.s.models.guard), resp.usage, self.s))
            if resp.stop_reason == "refusal":
                return {"category": "restricted_data", "reason": "guard model declined"}
            return json.loads(_text(resp.content))
        except Exception as e:  # fail open: the agent's own system prompt still enforces the rules
            return {"category": "ops", "reason": f"guard unavailable: {type(e).__name__}"}

    # ---- main loop --------------------------------------------------------------------------

    def ask(self, question: str) -> AgentResult:
        t0 = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        usage = Usage()
        a = self.s.agent

        guard = self._guard(question, usage)
        if guard and guard.get("category") in GUARD_REPLIES:
            answer = GUARD_REPLIES[guard["category"]]
            return self._finish(request_id, question, answer, [], [], usage, t0, 0, "guard", guard, blocked=True)

        system = [{"type": "text", "text": self.system_prompt}]
        if a.prompt_cache:
            system[0]["cache_control"] = {"type": "ephemeral"}
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        tool_calls: list[ToolCall] = []
        retrieved: list[dict] = []
        stop_reason, answer, rounds = "", "", 0

        for rnd in range(a.max_tool_rounds + 1):
            last_round = rnd == a.max_tool_rounds
            kwargs: dict[str, Any] = dict(
                model=self.s.models.agent,
                max_tokens=a.max_tokens,
                system=system,
                tools=TOOLS,
                messages=messages,
                output_config={"effort": a.effort},
            )
            if a.prompt_cache:
                kwargs["cache_control"] = {"type": "ephemeral"}
            if last_round:
                kwargs["tool_choice"] = {"type": "none"}
            resp = self._create(**kwargs)
            rounds = rnd + 1
            usage.add(usage_from_response(getattr(resp, "model", self.s.models.agent), resp.usage, self.s))
            stop_reason = resp.stop_reason
            messages.append({"role": "assistant", "content": resp.content})

            if stop_reason == "refusal":
                answer = "I can't help with that request."
                break
            if stop_reason != "tool_use":
                answer = _text(resp.content)
                if stop_reason == "max_tokens":
                    answer += "\n\n(Answer cut off at the token limit.)"
                break

            results = []
            for block in resp.content:
                if getattr(block, "type", None) != "tool_use":
                    continue
                content, is_error, parsed = run_tool(block.name, dict(block.input))
                tool_calls.append(ToolCall(block.name, dict(block.input), is_error, rnd + 1, content))
                if block.name == "search_docs" and parsed:
                    retrieved.extend(parsed["results"])
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": content,
                                **({"is_error": True} if is_error else {})})
            if rnd + 1 == a.max_tool_rounds:
                results.append({"type": "text", "text": "Tool budget reached. Answer now from the results you have."})
            messages.append({"role": "user", "content": results})

        return self._finish(request_id, question, answer, tool_calls, retrieved, usage, t0, rounds,
                            stop_reason, guard)

    def _finish(self, request_id, question, answer, tool_calls, retrieved, usage, t0, rounds, stop_reason,
                guard, blocked=False) -> AgentResult:
        known = {r["citation"] for r in retrieved}
        cited = list(dict.fromkeys(CITATION_RE.findall(answer)))
        citations = [c for c in cited if c in known or blocked]
        result = AgentResult(
            request_id=request_id, question=question, answer=answer, citations=citations,
            tool_calls=tool_calls, retrieved=retrieved, usage=usage,
            latency_ms=int((time.perf_counter() - t0) * 1000), rounds=rounds, stop_reason=stop_reason,
            model=self.s.models.agent, guard=guard, blocked=blocked,
            extra={"unverified_citations": [c for c in cited if c not in citations]},
        )
        if self.log:
            log_request({
                "request_id": request_id, "question": question, "model": self.s.models.agent,
                "guard": guard, "blocked": blocked, "rounds": rounds, "stop_reason": stop_reason,
                "tool_calls": [t.name for t in tool_calls], "latency_ms": result.latency_ms,
                **usage.to_dict(),
            }, self.s)
        return result
