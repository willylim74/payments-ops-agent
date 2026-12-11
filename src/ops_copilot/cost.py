"""Token usage to US$ cost, and the JSONL request log."""

# In plain English: this file turns token counts into money, and writes one line per
# question to a log file so every request's cost can be audited later.
from __future__ import annotations

import json
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from .config import Settings, get_settings

# A lock stops two requests that finish at the same moment from writing to the log file at once.
_lock = threading.Lock()


# Usage is a running tally for one question: how many tokens went in and out, how many were
# read from the prompt cache (much cheaper), and the total cost in US$.
@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cost_usd: float = 0.0
    calls: int = 0
    by_model: dict[str, float] = field(default_factory=dict)

    @property
    # Share of the prompt that was served from cache. Higher is cheaper: cached tokens cost
    # about 1/20 of normal input tokens on the Sonnet model.
    def cache_hit_rate(self) -> float:
        """Share of prompt tokens served from cache."""
        total = self.input_tokens + self.cache_read_input_tokens + self.cache_creation_input_tokens
        return self.cache_read_input_tokens / total if total else 0.0

    # Adds another call's usage to this tally (one question can make several API calls).
    def add(self, other: "Usage") -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_input_tokens += other.cache_read_input_tokens
        self.cache_creation_input_tokens += other.cache_creation_input_tokens
        self.cost_usd += other.cost_usd
        self.calls += other.calls
        for m, c in other.by_model.items():
            self.by_model[m] = self.by_model.get(m, 0.0) + c

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["cost_usd"] = round(self.cost_usd, 6)
        d["by_model"] = {k: round(v, 6) for k, v in self.by_model.items()}
        d["cache_hit_rate"] = round(self.cache_hit_rate, 3)
        return d


# Works out the cost of one API reply from the token counts Anthropic sends back.
# cost = tokens x price per million / 1,000,000, for each kind of token.
def usage_from_response(model: str, usage: Any, settings: Settings | None = None) -> Usage:
    """Price one API response. `usage` is the SDK's response.usage object."""
    s = settings or get_settings()
    u = Usage(
        input_tokens=getattr(usage, "input_tokens", 0) or 0,
        output_tokens=getattr(usage, "output_tokens", 0) or 0,
        cache_read_input_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
        cache_creation_input_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        calls=1,
    )
    price = s.prices.get(model)
    # If the model is not in the price table, assume the most expensive price so costs are never under-reported.
    if price is None:  # unknown model (e.g. a fallback): price at the most expensive configured rate
        price = max(s.prices.values(), key=lambda p: p.output)
    cost = (u.input_tokens * price.input + u.output_tokens * price.output
            + u.cache_read_input_tokens * price.cache_read
            + u.cache_creation_input_tokens * price.cache_write) / 1_000_000
    u.cost_usd = cost
    u.by_model = {model: cost}
    return u


# Appends one line of JSON (a structured text record) to logs/requests.jsonl.
def log_request(record: dict[str, Any], settings: Settings | None = None) -> None:
    s = settings or get_settings()
    path = s.path(s.logging.request_log)
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record},
                      default=str, ensure_ascii=False)
    with _lock, open(path, "a", encoding="utf-8") as f:
        f.write(line + "\n")
