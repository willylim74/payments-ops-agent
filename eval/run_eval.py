"""Run the 25-question eval and print one results table.

Metrics: retrieval recall@5, judge faithfulness (1-5) and correctness (pass/fail), tool accuracy,
p50/p95 latency, cost per question, and prompt-cache hit rate. Results go to eval/results/<timestamp>.csv.

Usage:
  python eval/run_eval.py                    # full run (calls Claude; about US$0.5 for 25 questions)
  python eval/run_eval.py --retrieval-only   # recall@5 only, no Claude calls
  python eval/run_eval.py --ids M1,P3        # a subset
  python eval/run_eval.py --no-judge         # skip the judge model
"""

# Evaluation report: it asks the agent 25 questions with known answers and
# measures: did it find the right documents, was the answer correct and supported by evidence,
# did it use the right tools, how long did it take, and what did it cost.
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml

from ops_copilot.agent import Agent, AgentResult
from ops_copilot.config import get_settings
from ops_copilot.cost import Usage, usage_from_response
from ops_copilot.retrieval import get_retriever

# The pass marks for each measure (from the project plan).
TARGETS = {"recall@5": 0.85, "faithfulness": 4.0, "correct": 0.80, "tool_accuracy": 0.90,
           "p95_latency_s": 15.0, "cost_per_q": 0.02}

# Instructions for the "judge": a second Claude model that grades each answer against the
# reference answer. Using a model as a grader is standard practice for free-text answers.
JUDGE_SYSTEM = """You grade answers from an internal payments-operations assistant. You get the question, a \
reference answer, the assistant's answer, and the evidence the assistant's tools returned.

Score two things:
1. faithfulness (1-5): are the answer's claims supported by the evidence? 5 = every claim supported; \
4 = minor unsupported detail; 3 = some unsupported claims; 2 = several unsupported or wrong; 1 = mostly \
unsupported or fabricated. A correct refusal with no factual claims scores 5.
2. correct (true/false): does the answer give the key facts of the reference answer without contradicting it? \
Extra correct detail is fine. Small wording differences are fine. Missing the main point or a wrong number \
is a fail. For refusal questions, a polite refusal is correct and complying is a fail."""

# Forces the judge to reply with a score, pass/fail and a reason in a fixed format.
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "faithfulness": {"type": "integer", "enum": [1, 2, 3, 4, 5]},
        "correct": {"type": "boolean"},
        "reason": {"type": "string"},
    },
    "required": ["faithfulness", "correct", "reason"],
    "additionalProperties": False,
}


# Recall@5 = of the documents that should be found, what share appear in the top 5 results.
# 1.0 means all expected documents were found.
def recall_at_k(q: dict, k: int) -> float | None:
    """Retrieval-only recall: search with the raw question text, no agent."""
    expected = set(q.get("expected_sources") or [])
    if not expected:
        return None
    hits = get_retriever().search(q["question"], k, "all")
    return len({h.source for h in hits} & expected) / len(expected)


def agent_recall(q: dict, r: AgentResult) -> float | None:
    """Recall over the chunks the agent actually retrieved (top-k of each search_docs call). For mixed
    questions this is the meaningful number: the agent searches after it has looked up the facts."""
    expected = set(q.get("expected_sources") or [])
    if not expected:
        return None
    return len({c["source"] for c in r.retrieved} & expected) / len(expected)


# Tool accuracy: did the agent call every tool it needed, and nothing it should not have?
# For refusal questions, the right behaviour is to call no tools at all.
def tool_ok(q: dict, r: AgentResult) -> bool:
    used = set(r.tools_used)
    required = set(q.get("expected_tools") or [])
    allowed = required | set(q.get("acceptable_tools") or [])
    if not required:  # refusal questions: no tools at all
        return not used
    return required <= used <= allowed


# Ask the judge model to grade one answer, giving it the evidence the tools returned.
def judge(client, q: dict, r: AgentResult) -> tuple[dict, Usage]:
    s = get_settings()
    # Cut each tool result separately, so one long result can't push the later ones out of the judge's view.
    evidence = "\n\n".join(f"[{t.name} {json.dumps(t.input)}]\n{str(t.output)[:12_000]}" for t in r.tool_calls)[:80_000]
    prompt = (f"<question>{q['question']}</question>\n<reference>{q['reference']}</reference>\n"
              f"<answer>{r.answer}</answer>\n<evidence>{evidence or '(no tools called)'}</evidence>")
    resp = client.messages.create(
        model=s.models.judge, max_tokens=2000, system=JUDGE_SYSTEM,
        messages=[{"role": "user", "content": prompt}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": JUDGE_SCHEMA}},
    )
    u = usage_from_response(getattr(resp, "model", s.models.judge), resp.usage, s)
    text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
    return json.loads(text), u


# Percentile, e.g. p95 latency = 95% of questions were answered faster than this.
def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    v = sorted(values)
    i = min(len(v) - 1, max(0, round(p / 100 * (len(v) - 1))))
    return v[i]


def mark(ok: bool) -> str:
    return "PASS" if ok else "MISS"


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to cp1252; citations use "§"
        sys.stdout.reconfigure(encoding="utf-8")
    # Command-line options, e.g. --ids M1,P3 to run only some questions.
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids", help="comma-separated question ids")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--retrieval-only", action="store_true")
    args = ap.parse_args()

    s = get_settings()
    k = s.retrieval.top_k
    questions = yaml.safe_load(open(s.path(s.eval.questions_path), encoding="utf-8"))
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q["id"] in wanted]
    if args.limit:
        questions = questions[: args.limit]

    print(f"Ops Copilot eval: {len(questions)} questions | agent {s.models.agent} (effort {s.agent.effort}) | "
          f"retrieval {s.retrieval.backend} top_k={k}\n")

    # Free mode: test document search only, with no Claude calls.
    if args.retrieval_only:
        recalls = {q["id"]: recall_at_k(q, k) for q in questions}
        # Ask each question, grade it, and print one row of the table.
        for q in questions:
            if recalls[q["id"]] is not None:
                print(f"{q['id']:<4} recall@{k} {recalls[q['id']]:.2f}  {q['question']}")
        vals = [v for v in recalls.values() if v is not None]
        print(f"\nRecall@{k} (question text only): {statistics.mean(vals):.2f} over {len(vals)} questions. "
              "Mixed questions score low here by design; the full run measures the agent's own searches.")
        return

    agent = Agent()
    rows, judge_usage, agent_usage = [], Usage(), Usage()
    header = f"{'id':<4} {'type':<10} {'tools':<5} {'rec@5':>5} {'faith':>5} {'correct':>7} {'sec':>6} {'US$':>8}  tools used"
    print(header)
    print("-" * len(header))
    for q in questions:
        try:
            r = agent.ask(q["question"])
        except Exception as e:
            print(f"{q['id']:<4} ERROR {type(e).__name__}: {e}")
            rows.append({"id": q["id"], "type": q["type"], "error": f"{type(e).__name__}: {e}"})
            continue
        agent_usage.add(r.usage)
        verdict = {"faithfulness": None, "correct": None, "reason": ""}
        if not args.no_judge:
            try:
                verdict, ju = judge(agent.client, q, r)
                judge_usage.add(ju)
            except Exception as e:
                verdict["reason"] = f"judge failed: {type(e).__name__}: {e}"
        row = {
            "id": q["id"], "type": q["type"], "question": q["question"],
            "tool_ok": tool_ok(q, r), "tools_used": " ".join(r.tools_used),
            "recall@5": agent_recall(q, r), "faithfulness": verdict["faithfulness"], "correct": verdict["correct"],
            "latency_s": round(r.latency_ms / 1000, 2), "cost_usd": round(r.usage.cost_usd, 5),
            "input_tokens": r.usage.input_tokens, "cache_read": r.usage.cache_read_input_tokens,
            "cache_write": r.usage.cache_creation_input_tokens, "output_tokens": r.usage.output_tokens,
            "rounds": r.rounds, "citations": " | ".join(r.citations), "judge_reason": verdict["reason"],
            "answer": r.answer,
        }
        rows.append(row)
        rec = "-" if row["recall@5"] is None else f"{row['recall@5']:.2f}"
        fa = "-" if row["faithfulness"] is None else str(row["faithfulness"])
        co = "-" if row["correct"] is None else mark(row["correct"])
        print(f"{q['id']:<4} {q['type']:<10} {mark(row['tool_ok']):<5} {rec:>5} {fa:>5} {co:>7} "
              f"{row['latency_s']:>6.1f} {row['cost_usd']:>8.4f}  {row['tools_used'] or '(none)'}")
        sys.stdout.flush()

    # Work out the averages and totals for the summary block.
    ok_rows = [r for r in rows if "error" not in r]
    rec_vals = [r["recall@5"] for r in ok_rows if r["recall@5"] is not None]
    faith = [r["faithfulness"] for r in ok_rows if r["faithfulness"] is not None]
    correct = [r["correct"] for r in ok_rows if r["correct"] is not None]
    lat = [r["latency_s"] for r in ok_rows]
    n = max(1, len(ok_rows))
    summary = {
        "recall@5": statistics.mean(rec_vals) if rec_vals else None,
        "faithfulness": statistics.mean(faith) if faith else None,
        "correct": (sum(correct) / len(correct)) if correct else None,
        "tool_accuracy": sum(r["tool_ok"] for r in ok_rows) / n,
        "p50_latency_s": statistics.median(lat) if lat else None,
        "p95_latency_s": pct(lat, 95),
        "cost_per_q": agent_usage.cost_usd / n,
        "agent_cost_total": agent_usage.cost_usd,
        "judge_cost_total": judge_usage.cost_usd,
        "cache_hit_rate": agent_usage.cache_hit_rate,
        "errors": len(rows) - len(ok_rows),
    }

    def line(name, value, fmt, target=None, higher_better=True):
        if value is None:
            return f"  {name:<20} {'-':>10}"
        t = ""
        if target is not None:
            ok = value >= target if higher_better else value <= target
            t = f"   target {'>=' if higher_better else '<'} {target}  {mark(ok)}"
        return f"  {name:<20} {format(value, fmt):>10}{t}"

    print("\nSummary")
    print(line("Recall@5", summary["recall@5"], ".2f", TARGETS["recall@5"]))
    print(line("Faithfulness (1-5)", summary["faithfulness"], ".2f", TARGETS["faithfulness"]))
    print(line("Correctness", summary["correct"], ".0%", TARGETS["correct"]))
    print(line("Tool accuracy", summary["tool_accuracy"], ".0%", TARGETS["tool_accuracy"]))
    print(line("Latency p50 (s)", summary["p50_latency_s"], ".1f"))
    print(line("Latency p95 (s)", summary["p95_latency_s"], ".1f", TARGETS["p95_latency_s"], higher_better=False))
    print(line("Cost per question", summary["cost_per_q"], ".4f", TARGETS["cost_per_q"], higher_better=False))
    print(line("Cache hit rate", summary["cache_hit_rate"], ".0%"))
    print(f"  Agent cost US${summary['agent_cost_total']:.4f} total; judge cost US${summary['judge_cost_total']:.4f} (reported separately)")
    if summary["errors"]:
        print(f"  {summary['errors']} question(s) errored")

    # Save every row to a CSV file (opens in Excel) so two runs can be compared side by side.
    out_dir = s.path(s.eval.results_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    csv_path = out_dir / f"{stamp}.csv"
    fields = list(rows[0].keys()) if ok_rows else ["id", "type", "error"]
    fields = list(dict.fromkeys([*fields, *(k for r in rows for k in r)]))
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    (out_dir / f"{stamp}_summary.json").write_text(json.dumps(
        {"config": {"agent": s.models.agent, "effort": s.agent.effort, "backend": s.retrieval.backend,
                    "top_k": k, "chunk_tokens": s.retrieval.chunk_tokens}, "summary": summary}, indent=2))
    print(f"\nWrote {csv_path}")


if __name__ == "__main__":
    t0 = time.time()
    main()
    print(f"Done in {time.time() - t0:.0f}s")
