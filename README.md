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

### How one question is answered

```mermaid
sequenceDiagram
    autonumber
    participant U as Ops analyst
    participant API as FastAPI /ask
    participant H as Guard (Haiku)
    participant S as Agent (Sonnet)
    participant DB as SQLite
    participant PC as Pinecone
    U->>API: Why is W-1042 on hold, and what should ops do next?
    API->>H: Is this an ops question?
    H-->>API: yes
    API->>S: question + cached system prompt and tools
    par facts first
        S->>DB: query_transactions(txn_id=W-1042)
        S->>DB: get_risk_summary(C-0311)
    end
    DB-->>S: 3 hold reasons, flags TM-01/03/05, KYC refresh_due
    S->>PC: search_docs(escalation rules for two high flags)
    PC-->>S: withdrawal-holds.md, aml-transaction-monitoring.md chunks
    S-->>API: answer with numbered steps, owners, deadline, citations
    API-->>U: answer + citations + tokens + US$ cost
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
make test           # 59 tests, Claude mocked, costs nothing
make demo          # API + chat page together; opens http://localhost:8501. Ctrl+C stops both
```

`make demo` (or `python -m ops_copilot.demo` on Windows) creates `data/ops.db` if it is missing, warns about missing API keys, starts the API, waits for `/health`, then starts the chat page and opens it. To run them separately, use `make serve` and `make ui` in two terminals.

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Why is W-1042 on hold, and what should ops do next?"}' | jq
```

### From a cold start: `./run.sh`

In Git Bash on Windows, or on macOS or Linux, one script does every step that is still missing and then starts the demo:

```bash
./run.sh            # first run: creates .venv, installs, asks you to fill in .env, then data, index, demo
./run.sh --fresh    # also rebuilds the demo data and the Pinecone index
```

It creates `.venv` and installs the packages if needed, then creates `.env` and stops until both keys are pasted in. After that it generates `data/ops.db` and builds the Pinecone index once, then runs `python -m ops_copilot.demo`. Steps that are already done are skipped, so later runs start in seconds. If Windows says permission denied, use `bash run.sh`.

### Windows (Git Bash, no make)

Run one line at a time. Every new Git Bash window needs `source .venv/Scripts/activate` again; the prompt shows `(.venv)` when it is active. Without it, pip installs into your main Python and the demo fails.

```bash
git clone https://github.com/willylim74/payments-ops-agent.git
cd payments-ops-agent
py -3.12 -m venv .venv
source .venv/Scripts/activate
which python                             # should end in .venv/Scripts/python
python -m pip install -e ".[dev,ui]"
cp .env.example .env                     # then open .env in an editor and paste both keys
python -m pytest -q
python -m ops_copilot.generate_data
python -m ops_copilot.fetch_mas          # optional: 3 public MAS PDFs into data/mas/
python -m ops_copilot.ingest --reset
python -m ops_copilot.cli "Why is W-1042 on hold, and what should ops do next?"
python eval/run_eval.py
python -m ops_copilot.demo               # API + chat page together; Ctrl+C stops both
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
python -m ops_copilot.demo               # API + chat page together; Ctrl+C stops both
```

No Pinecone key, or no network on the day? Set `retrieval.backend: local` in `config.yaml`: the same chunks are searched with an in-memory BM25 index, and nothing else changes.

## Chat page

`make ui` opens a Streamlit page at http://localhost:8501 that calls `POST /ask`, so start `make serve` first. Under each answer it shows latency, tool rounds, model, tokens, cache-hit rate and US$ cost, with the citations and tool calls (and their inputs) in expandable sections. The sidebar shows API health, offers example questions from `config.yaml` and keeps a running cost for the session.

The page holds no agent logic: it is an HTTP client like curl or n8n (`src/ops_copilot/ui_client.py`), and `tests/test_ui.py` checks it against the real FastAPI app. To show the page without the API, turn on **Use mock backend** in the sidebar (or `ui.use_mock_backend: true`); every mock answer starts with `[MOCK]`.

## The tools

| Tool | What it does | Guard rails |
| --- | --- | --- |
| `search_docs(query, source_set)` | Top 5 chunks from HDX procedures (and MAS guidance PDFs if loaded), each with a citation like `withdrawal-holds.md § Release` | Citations in the answer are checked against what was actually retrieved; unknown ones are dropped |
| `query_transactions(txn_id, customer_id, txn_type, status, hold_reason, asset, min/max_amount_sgd, start/end_date, group_by, order_by, limit)` | Rows (newest or largest first) or grouped counts and SGD totals; linked risk flags when a `txn_id` is given | Enum and regex validation, parameterised SQL, `group_by` and `order_by` from fixed whitelists, max 25 rows |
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

### Results

Live runs on 11 Dec 2026, `claude-sonnet-5-5` at `effort: medium`, Pinecone backend, all 25 questions:

| Metric | First run | After fixes | Target |
| --- | --- | --- | --- |
| Recall@5 | 0.92 | **1.00** | 0.85 |
| Faithfulness | 4.36 | **4.60** | 4.0 |
| Correctness | 92% (23/25) | **96% (24/25)** | 80% |
| Tool accuracy | 96% | **100%** | 90% |
| Latency p50 / p95 | 7.2 s / 13.0 s | 6.9 s / 16.9 s | p95 < 15 s |
| Cost per question | US$0.011 | US$0.014 | < US$0.02 |
| Cache-hit rate | 72% | 72% | |

What the first run found, and what changed:

- **Unsupported advice.** The system prompt's "never tip off" rule leaked into answers as an extra closing line that no procedure supported (P1, P8, R4, M1). The rule now limits what the agent suggests, and tipping off is mentioned only when a retrieved procedure says so.
- **Missed escalation.** M1 missed that two open high-severity flags go to Compliance L2 within 1 business day, and M2/M5 skipped the sanctions and monitoring procedures. The prompt now tells the agent to search each open flag, the escalation rules and the specific procedure (sanctions, PEP, travel rule) after looking up a hold.
- **Sorting by the model.** P4 listed amounts out of order. `query_transactions` gained `order_by: largest`, so sorting happens in SQL.
- **An eval bug.** The judge saw only the first 20,000 characters of tool output, so a correct citation in M1 looked unsupported. Each tool result is now capped separately.

Still open: P3 leaves out the unhosted-wallet ownership proof, and p95 latency is just over target. The slowest questions need three tool rounds; streaming the answer is the planned fix.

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
  demo.py                starts the API and the chat page together (make demo)
  ui_client.py           HTTP client for the chat page
ui/app.py                Streamlit chat page (make ui)
eval/questions.yaml      25 questions with expected sources, tools, reference answers
eval/run_eval.py         the results table
tests/                   pytest with a mocked Anthropic client
```

## Why the agent is in Python, not n8n

n8n is good at wiring systems together, but the agent logic needs tests, evaluation and version control, so it lives here and an n8n workflow calls `/ask` over HTTP.

Planned workflow (in progress):

```mermaid
flowchart LR
    M[Monitoring system<br/>holds a withdrawal] -->|webhook| W[n8n workflow]
    W -->|POST /ask<br/>Why is this held, what next?| API[Ops Copilot API]
    API -->|answer + citations| W
    W --> C{Escalation to<br/>Compliance?}
    C -->|yes| SL[Slack: compliance channel]
    C -->|no| SO[Slack: ops queue]
    SL -.->|Slack down| GM[Gmail fallback]
    SO -.->|Slack down| GM
```
