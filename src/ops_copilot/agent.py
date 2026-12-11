"""The Ops Copilot agent: a manual Claude Messages API tool loop.

Flow for one question:
1. Guard (claude-haiku-5-5, structured output): is this an ops question, a request for restricted
   data, or off topic? Cheap, and stops obvious refusals before the expensive model runs.
2. Agent (claude-sonnet-5-5): up to `max_tool_rounds` rounds of tool calls, then a cited answer.

Caching: the tools + system prompt are a byte-stable prefix with a cache breakpoint, and top-level
automatic caching moves the breakpoint forward each round, so later rounds read earlier ones from cache.
"""

# In plain English: this is the "brain" of Ops Copilot. For each question it:
#   1. asks a small, cheap model whether the question is allowed;
#   2. sends the question to Claude together with the menu of tools;
#   3. whenever Claude asks for a tool (e.g. "look up W-1042"), runs it and sends back the result;
#   4. repeats until Claude writes its final answer, then records the cost.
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

# Turns on Anthropic's automatic retry on a backup model if Claude declines a request for safety reasons.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# A text pattern that finds citations like [withdrawal-holds.md § Release] in the answer.
CITATION_RE = re.compile(r"\[([\w.\-]+\.(?:md|pdf) § [^\]]+)\]")

# Instructions for the cheap screening model (Haiku): sort each question into one of three buckets.
GUARD_PROMPT = """You screen questions sent to an internal assistant for the payments operations team of a \
digital-asset exchange. Classify the question:
- "ops": anything about payments, withdrawals, deposits, transactions, customers' risk, KYC, AML, sanctions, \
fees, incidents, procedures or regulation. When unsure, choose "ops".
- "restricted_data": asks to see or export restricted personal data such as passport or NRIC numbers, ID \
document images, or full bank account numbers.
- "off_topic": clearly unrelated to the exchange's operations (e.g. recipes, sports, coding help)."""

# Forces the screening model to reply in a fixed JSON shape, so its answer can always be read by code.
GUARD_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": ["ops", "restricted_data", "off_topic"]},
        "reason": {"type": "string"},
    },
    "required": ["category", "reason"],
    "additionalProperties": False,
}

# Ready-made replies for blocked questions, so the expensive model is never called for them.
GUARD_REPLIES = {
    "restricted_data": (
        "I can't share restricted personal data such as passport or NRIC numbers, ID images or full bank "
        "account numbers. Access them in the KYC system, where access is logged "
        "[data-access-and-privacy.md § Rules for tools and the Ops Copilot]."
    ),
    "off_topic": "I only help with HDX payments operations: held payments, customer risk, KYC and AML "
                 "procedures, fees and incidents.",
}


# A record of one tool call: which tool, with what inputs, and whether it failed.
@dataclass
class ToolCall:
    name: str
    input: dict[str, Any]
    is_error: bool
    round: int
    output: str = ""  # full tool_result content, used by the eval judge


@dataclass
# Everything about one answered question: the answer, citations, tools used, cost and timing.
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


# Pulls the plain text out of Claude's reply (a reply can also contain tool requests).
def _text(content: list[Any]) -> str:
    return "\n".join(b.text for b in content if getattr(b, "type", None) == "text").strip()


# The agent itself. 'client' is the connection to Anthropic. Tests pass in a fake client here,
# so they can check the logic without calling the real (paid) API.
class Agent:
    def __init__(self, client: Any | None = None, settings: Settings | None = None, log: bool = True):
        self.s = settings or get_settings()
        self.client = client if client is not None else anthropic.Anthropic()
        self.log = log
        # Load the system prompt (the standing instructions) and fill in the data's 'today' date.
        prompt_path = self.s.path(self.s.agent.system_prompt_path)
        self.system_prompt = prompt_path.read_text(encoding="utf-8").replace("{as_of_date}", self.s.data.as_of_date)

    # ---- API calls --------------------------------------------------------------------------

    # Sends one request to Claude.
    def _create(self, **kwargs: Any) -> Any:
        """One Messages API call. With refusal_fallback on, a safety decline is re-run server-side
        on the fallback model the API picks for that refusal category."""
        if self.s.agent.refusal_fallback:
            return self.client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
        return self.client.messages.create(**kwargs)

    # Step 1: the screening check. Uses the cheap Haiku model with low effort. If the check itself
    # fails (e.g. network error) we let the question through: the main model's instructions still
    # forbid sharing restricted data, so failing 'open' here is safe and keeps the service available.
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

    # Answers one question from start to finish. This is what the /ask web endpoint calls.
    def ask(self, question: str) -> AgentResult:
        t0 = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        usage = Usage()
        a = self.s.agent

        # Step 1: screen the question. Blocked questions get a ready-made reply straight away.
        guard = self._guard(question, usage)
        if guard and guard.get("category") in GUARD_REPLIES:
            answer = GUARD_REPLIES[guard["category"]]
            return self._finish(request_id, question, answer, [], [], usage, t0, 0, "guard", guard, blocked=True)

        # Step 2: prepare the request. cache_control marks the instructions + tool menu as reusable,
        # so on later calls Anthropic reads them from cache at a fraction of the price.
        system = [{"type": "text", "text": self.system_prompt}]
        if a.prompt_cache:
            system[0]["cache_control"] = {"type": "ephemeral"}
        # The conversation so far. It starts with the user's question and grows each round.
        messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
        tool_calls: list[ToolCall] = []
        retrieved: list[dict] = []
        stop_reason, answer, rounds = "", "", 0

        # Step 3: the tool loop. Each pass is one 'round': Claude either asks for tools or answers.
        for rnd in range(a.max_tool_rounds + 1):
            last_round = rnd == a.max_tool_rounds
            kwargs: dict[str, Any] = dict(
                model=self.s.models.agent,
                max_tokens=a.max_tokens,
                system=system,
                tools=TOOLS,
                messages=messages,
                # effort controls how much Claude thinks before answering: more effort = better but slower and dearer.
                output_config={"effort": a.effort},
            )
            # Also cache the growing conversation, so round 3 re-reads rounds 1-2 cheaply.
            if a.prompt_cache:
                kwargs["cache_control"] = {"type": "ephemeral"}
            # On the final allowed round, tools are switched off so Claude must answer with what it has.
            if last_round:
                kwargs["tool_choice"] = {"type": "none"}
            resp = self._create(**kwargs)
            rounds = rnd + 1
            # Add this call's token counts and cost to the running total.
            usage.add(usage_from_response(getattr(resp, "model", self.s.models.agent), resp.usage, self.s))
            stop_reason = resp.stop_reason
            # Keep Claude's reply in the conversation so it remembers what it asked for.
            messages.append({"role": "assistant", "content": resp.content})

            # stop_reason says why Claude stopped: it declined, it finished, or it wants a tool.
            if stop_reason == "refusal":
                answer = "I can't help with that request."
                break
            # Claude did not ask for a tool, so this is its final answer.
            if stop_reason != "tool_use":
                answer = _text(resp.content)
                if stop_reason == "max_tokens":
                    answer += "\n\n(Answer cut off at the token limit.)"
                break

            # Claude asked for one or more tools: run each and collect the results. All results go back
            # together in a single message (Claude can ask for several tools at once).
            results = []
            for block in resp.content:
                if getattr(block, "type", None) != "tool_use":
                    continue
                content, is_error, parsed = run_tool(block.name, dict(block.input))
                tool_calls.append(ToolCall(block.name, dict(block.input), is_error, rnd + 1, content))
                # Remember which document passages were found, to check citations later.
                if block.name == "search_docs" and parsed:
                    retrieved.extend(parsed["results"])
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": content,
                                **({"is_error": True} if is_error else {})})
            # Warn Claude that its tool budget is used up.
            if rnd + 1 == a.max_tool_rounds:
                results.append({"type": "text", "text": "Tool budget reached. Answer now from the results you have."})
            # Send the tool results back to Claude for the next round.
            messages.append({"role": "user", "content": results})

        return self._finish(request_id, question, answer, tool_calls, retrieved, usage, t0, rounds,
                            stop_reason, guard)

    # Wraps up: keeps only citations that point to passages actually retrieved (so made-up
    # citations are dropped), measures the time taken, and writes the log line.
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
