"""Ask one question from the terminal: python -m ops_copilot.cli "Why is W-1042 on hold?" """

# In plain English: ask one question from the terminal and print the answer, tools used and cost.
from __future__ import annotations

import json
import sys

from .agent import Agent


def main() -> None:
    # Windows terminals may not print the '§' character in citations without this.
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to cp1252; citations use "§"
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        raise SystemExit('usage: python -m ops_copilot.cli "your question"')
    r = Agent().ask(" ".join(sys.argv[1:]))
    print(r.answer)
    print("\n---")
    print("tools:", ", ".join(f"{t.name}({json.dumps({k: v for k, v in t.input.items() if v is not None})})"
                              for t in r.tool_calls) or "none")
    print("citations:", ", ".join(r.citations) or "none")
    u = r.usage
    print(f"cost: US${u.cost_usd:.4f} | tokens in {u.input_tokens}, cache read {u.cache_read_input_tokens}, "
          f"cache write {u.cache_creation_input_tokens}, out {u.output_tokens} | {r.latency_ms} ms, {r.rounds} rounds")


if __name__ == "__main__":
    main()
