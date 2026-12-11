# Ops Copilot

A Claude tool-calling agent that answers payments-operations questions for a (fictional) Singapore digital-asset exchange. It combines internal procedures (RAG on a Pinecone integrated index) with live transaction data (SQLite), and every answer comes back with citations, the tools it called, token usage and its cost in US$. An evaluation suite measures retrieval, answer quality, tool choice, latency and cost on 25 fixed questions.

```
$ make ask Q="Why is W-1042 on hold, and what should ops do next?"
```

## Architecture

```mermaid
flowchart LR
    U[Ops analyst / n8n workflow] -->|POST /ask| API[FastAPI]
    API --> G{Guard<br/>claude-haiku-5-5}
    G -->|restricted data / off topic| R[Canned refusal]
    G -->|ops question| A[Agent loop<br/>claude-sonnet-5-5<br/>max 5 tool rounds]
    A -->|search_docs| P[(Pinecone integrated index<br/>llama-text-embed-v2)]
    A -->|query_transactions| DB[(SQLite, read-only<br/>fixed SQL)]
    A -->|get_risk_summary| DB
    A --> L[logs/requests.jsonl<br/>tokens, cache, cost, latency]
    A -->|answer + citations + cost| API
```

- **The model never writes SQL.** It fills typed, strict-mode tool inputs; `db.py` validates them and runs fixed, parameterised statements on a read-only connection.
- **No embedding code in the repo.** `ingest.py` sends raw text to a Pinecone integrated index and `search_docs` sends the query as text; Pinecone embeds both with `llama-text-embed-v2`.
- **Every setting lives in `config.yaml`**: models, effort, top_k, chunk size, index name, prices. Swapping the agent to `claude-opus-5-5` is a one-line change.

## Quick start

Needs Python 3.11+, `make`, an Anthropic API key and a Pinecone API key (the free Starter plan is enough). On Windows, use the PowerShell steps below.

```bash
make setup          # .venv, dependencies, and .env copied from .env.example
# edit .env: ANTHROPIC_API_KEY=..., PINECONE_API_KEY=...
make data           # data/ops.db: 400 customers, 2,000 transactions, risk flags (seeded)
make index          # creates the 'ops-copilot' index in us-east-1 and upserts ~80 chunks
make test           # 54 tests, Claude mocked, costs nothing
make serve          # http://localhost:8000/docs
make ui             # chat page on http://localhost:8501 (in a second terminal)
```

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Why is W-1042 on hold, and what should ops do next?"}' | jq
```

### Windows (PowerShell, no make)

```powershell
git clone https://github.com/willylim74/payments-ops-agent.git
cd payments-ops-agent
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass   # lets this window run the activate script
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,ui]"
Copy-Item .env.example .env; notepad .env   # paste both keys, save
python -m pytest -q
python -m ops_copilot.generate_data
python -m ops_copilot.fetch_mas          # optional: 3 public MAS PDFs into data/mas/
python -m ops_copilot.ingest --reset
python -m ops_copilot.cli "Why is W-1042 on hold, and what should ops do next?"
python eval\run_eval.py
python -m uvicorn ops_copilot.api:app --port 8000
python -m streamlit run ui\app.py          # in a second window
```

No Pinecone key, or no network on the day? Set `retrieval.backend: local` in `config.yaml`: the same chunks are searched with an in-memory BM25 index, and nothing else changes.

## Chat page

`make ui` opens a Streamlit page at http://localhost:8501 that calls `POST /ask`, so start `make serve` first. Under each answer it shows latency, tool rounds, model, tokens, cache-hit rate and US$ cost, with the citations and tool calls (and their inputs) in expandable sections. The sidebar shows API health, offers example questions from `config.yaml` and keeps a running cost for the session.

The page holds no agent logic: it is an HTTP client like curl or n8n (`src/ops_copilot/ui_client.py`), and `tests/test_ui.py` checks it against the real FastAPI app. To show the page without the API, turn on **Use mock backend** in the sidebar (or `ui.use_mock_backend: true`); every mock answer starts with `[MOCK]`.

## The tools

| Tool | What it does | Guard rails |
| --- | --- | --- |
| `search_docs(query, source_set)` | Top 5 chunks from HDX procedures (and MAS guidance PDFs if loaded), each with a citation like `withdrawal-holds.md § Release` | Citations in the answer are checked against what was actually retrieved; unknown ones are dropped |
| `query_transactions(txn_id, customer_id, txn_type, status, hold_reason, asset, min/max_amount_sgd, start/end_date, group_by, limit)` | Rows or grouped counts and SGD totals; linked risk flags when a `txn_id` is given | Enum and regex validation, parameterised SQL, `group_by` from a fixed whitelist, max 25 rows |
| `get_risk_summary(customer_id)` | Profile, open/escalated flags, flags cleared in 12 months, 30-day activity, held payments, new destinations | No restricted fields exist in the data the tool can read |

## The data

Everything is synthetic and seeded (`seed: 42`, as of 2026-12-10), so the eval's reference answers are stable.

- `data/docs/`: 14 procedure documents for the fictional Harbourfront Digital Exchange (HDX): withdrawal holds, AML monitoring rules TM-01 to TM-08, KYC escalation and periodic review, risk rating, sanctions screening, travel rule, STR filing, fees, incidents, reconciliation, account freezes, hot wallets, data access.
- `data/ops.db`: customers, destinations, transactions and risk flags. Planted cases:

| Case | What it shows |
| --- | --- |
| W-1042 / C-0311 | 13,900 USDT (S$18,556.50) to a wallet added 19 hours earlier, same day as a S$19,000 deposit, KYC refresh overdue: TM-01, TM-03, TM-05 |
| C-0127 | Three PayNow deposits of S$9,500-9,800 in five days: TM-04 structuring, escalated |
| W-1088 / C-0088 | Bank wire held for a sanctions name match (TM-07) |
| W-1205 / C-0205 | PEP sending USDC to an unhosted wallet without travel-rule data |
| W-1043 / C-0042 | Dormant account reactivated (TM-08), cleared after a call-back |

- `data/mas/`: public MAS guidance PDFs, fetched with `python -m ops_copilot.fetch_mas` (or `make mas`): MAS Notice PSN02 (AML/CFT for payment service providers, incl. the DPT travel rule), its Guidelines, and the information paper on AML/CFT supervisory expectations for DPT service providers. They are not committed. Re-run `make index` afterwards; they go to the `mas` namespace with page-level citations. Any other MAS PDF dropped in the folder is picked up too.

## Evaluation

`make eval` runs 25 questions from `eval/questions.yaml` (8 procedure, 6 data, 4 risk summary, 5 mixed, 2 refusals) and prints one table:

| Metric | How it is computed | Target |
| --- | --- | --- |
| Recall@5 | Share of expected source files among the chunks the agent's searches returned | 0.85 |
| Faithfulness | Judge (`claude-sonnet-5-5`, structured output) scores 1-5: claims supported by tool evidence | 4.0 |
| Correctness | Judge compares with the reference answer, pass/fail | 80% |
| Tool accuracy | Required tools called and nothing outside the allowed set | 90% |
| Latency | p50 and p95 seconds per question | p95 < 15 s |
| Cost | Mean US$ per question from logged tokens (judge reported separately) | < US$0.02 |

Each run writes `eval/results/<timestamp>.csv` and a summary JSON, so two runs (for example before and after a chunk-size change) can be compared. `make eval-retrieval` checks recall@5 on the raw questions with no Claude calls.

Results: _first live run pending (needs the API keys)._

## Cost control

- **Prompt caching.** Tools and system prompt form a byte-stable prefix with a cache breakpoint; top-level automatic caching moves a second breakpoint forward every round, so later tool rounds read earlier ones from cache. `cache_read_input_tokens` and `cache_creation_input_tokens` are logged per request and the eval reports the cache-hit rate.
- **Right model per step.** `claude-haiku-5-5` (US$0.10 / 0.50 per 1M tokens) screens each question; `claude-sonnet-5-5` runs the agent at `effort: medium`.
- **Hard limits.** Max 5 tool rounds (the last round forces an answer), `max_tokens` in config, top_k 5, rows capped at 25.
- **Per-request log.** `logs/requests.jsonl` has request id, model, input / cache-read / cache-write / output tokens, tool calls, latency and US$ cost. `/ask` returns the cost too.
- **Refusal fallback.** With `refusal_fallback: true`, a safety decline is re-run server-side on the fallback model the API picks (`fallbacks: "default"`).

## Repo layout

```
config.yaml              models, effort, top_k, chunking, index, prices
prompts/system.md        system prompt (cached prefix)
src/ops_copilot/
  config.py              loads and validates config.yaml (pydantic)
  generate_data.py       seeded synthetic data with planted cases
  ingest.py              chunk + upsert text records to the Pinecone integrated index
  retrieval.py           search_docs: Pinecone or local BM25, citations
  db.py                  query_transactions, get_risk_summary: fixed SQL, read-only
  tools.py               strict JSON schemas + dispatch
  agent.py               guard + Claude Messages API tool loop
  cost.py                usage -> US$, JSONL request log
  api.py                 FastAPI: POST /ask, GET /health
  cli.py                 one question from the terminal
  ui_client.py           HTTP client for the chat page
ui/app.py                Streamlit chat page (make ui)
eval/questions.yaml      25 questions with expected sources, tools, reference answers
eval/run_eval.py         the results table
tests/                   pytest with a mocked Anthropic client
```

## Why the agent is in Python, not n8n

n8n is good at wiring systems together, but the agent logic needs tests, evaluation and version control, so it lives here and an n8n workflow calls `/ask` over HTTP (planned: flagged withdrawal webhook -> `/ask` -> Slack).
