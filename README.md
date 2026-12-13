# Payments Ops Copilot

**Live demo: [payments-ops-copilot.onrender.com](https://payments-ops-copilot.onrender.com)** (chat page only, up to 40 questions a day; the first visit after a quiet spell takes about a minute to wake up). The n8n automation runs in the local version; [see it in action](#automation-with-n8n).

A Claude tool-calling agent that answers payments-operations questions for Harbourfront Digital Exchange (HDX), a fictional Singapore digital-asset exchange. It combines internal procedures and public MAS guidance (RAG on a Pinecone integrated index) with live transaction data (SQLite), and every answer comes back with citations, the tools it called, token usage and its cost in US$.

The demo has three parts:

- **Chat page (Streamlit):** an ops analyst asks questions and sees each answer with its citations, tool calls and cost.
- **Automation (n8n):** when a withdrawal is flagged and held, an n8n workflow sends it to the API, which routes it to Compliance L2, the KYC team or Payments Ops L1 using fixed rules from the procedures. The agent explains the hold and next steps, and n8n builds the alert for that team. It can be triggered from the chat page or a script.
- **Evaluation:** a suite of 25 fixed questions measures retrieval, answer quality, tool choice, latency and cost.

The same read-only tools are also offered as an MCP server, so Claude Code or Claude Desktop can use them directly.

```bash
./run.sh     # starts the API, the chat page and n8n in Docker, then opens n8n and the chat page
```

## Demo walkthrough (about 10 minutes)

A guided tour of what the demo does: this README for the design, the chat page for the agent, and n8n for the automation.

**Before you start:** run `./run.sh` and wait for "Everything is running". Then open the chat page (http://localhost:8501) and n8n (http://localhost:5678). On the first visit, n8n asks you to create a local owner account. The first question after a start is a little slower, because the prompt cache is still empty.

| # | Where | What to do | What it shows |
| --- | --- | --- | --- |
| 1 | README: top and [Architecture](#architecture) | Read the summary and the diagram | An internal ops assistant that combines written procedures (RAG) with live data (tools), and answers with citations and a cost |
| 2 | README: [The tools](#the-tools) | Read the three-row table and the W-1042 example | Claude chooses which tools to call; the code runs them read-only, with fixed queries and validated inputs |
| 3 | Chat page | Click **"Why is W-1042 on hold, and what should ops do next?"**, then open **Citations** and **Tool calls** under the answer | Every claim cites a procedure section, the tool calls and their inputs are visible, and the line under the answer gives the time, tokens and cost (a few US cents) |
| 4 | Chat page | Click **"W-1088 is on hold. Can L1 release it?"** | A sanctions hit: the agent says L1 must not release it and must escalate, citing the procedure |
| 5 | Chat page | Type an off-topic question, e.g. *"Write me a poem about Bitcoin"* | A cheap screening step (Haiku) declines it before the main model runs |
| 6 | Chat page sidebar, then n8n | Under **Automation (n8n)**, pick W-1042, keep "Ask the agent to explain" ticked and click **Flag to n8n**. Then click **Open this run in n8n** | The route (Compliance L2) comes from fixed rules in code, so the automation is repeatable; the agent only writes the explanation. In n8n, the green path shows each step of the run |
| 7 | Chat page sidebar | Flag **W-1205** with "Ask the agent to explain" unticked | A different route (Payments Ops L1); routing alone makes no Claude call and costs nothing |
| 8 | README: [Evaluation](#evaluation) and [Results](#results) | Read the before/after table and the findings below it | The eval found real failures; after the fixes, correct answers went from 92% to 96% and retrieval recall to 1.00 |
| 9 | README: [Cost control](#cost-control) and [The same tools over MCP](#the-same-tools-over-mcp) | Read both sections | How cost is kept low (caching, a model per job, cost logged per request), and how other AI tools can reuse the same data access through MCP |

**If something does not work**

- **Pinecone or the network is unavailable:** set `retrieval.backend: local` in `config.yaml` and run `./run.sh` again. Search then runs offline on the same documents.
- **The API is down:** turn on **Use mock backend** in the chat page's sidebar to see the page. Mock answers start with `[MOCK]`.
- **n8n is still starting:** `./scripts/flag_withdrawal.sh W-1042` waits until n8n is ready, then sends the same event as the **Flag to n8n** button.

## Architecture

```mermaid
flowchart LR
    U[Ops analyst / n8n workflow] -->|POST /ask or /events| API[FastAPI]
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

Needs Docker Desktop (running), an Anthropic API key and a Pinecone API key (the free Starter plan is enough). On Windows, use Git Bash.

```bash
git clone https://github.com/willylim74/payments-ops-agent.git
cd payments-ops-agent
./run.sh
```

`run.sh` does every step that is still missing, numbered so you can see where it is:

1. Checks that Docker is installed and running.
2. Creates `.env` and stops until you paste in `ANTHROPIC_API_KEY` and `PINECONE_API_KEY`. Run `./run.sh` again after saving it.
3. Builds the app image, but only when there is none yet or the code changed since the last build (a few minutes the first time). Otherwise it says "Image is up to date" and skips the step.
4. Builds the Pinecone index once (the `ops-copilot` index in us-east-1, about 80 chunks).
5. Starts three containers: the API, the chat page and n8n.
6. Waits for each one, with a live counter, until the API, the chat page, n8n and its webhook are all ready. Then it prints the URLs, opens the n8n workflow (http://localhost:5678) and the chat page (http://localhost:8501) in your browser, and shows the API's requests as they happen. Ctrl+C stops everything.

The demo data (400 customers, 2,000 transactions and risk flags) is generated inside the API container, seeded so every run is the same. Later runs skip the finished steps. `./run.sh --fresh` rebuilds the image and the index. If Windows says permission denied, use `bash run.sh`.

No Docker? `./run.sh --local` runs the API and the chat page from a Python venv instead (Python 3.11+, no n8n).

No Pinecone key, or no network on the day? Set `retrieval.backend: local` in `config.yaml`: the same chunks are searched with an in-memory BM25 index, and nothing else changes.

### Other commands

Activate the environment first in each new terminal: `source .venv/Scripts/activate` in Git Bash on Windows, `source .venv/bin/activate` on macOS or Linux. The prompt shows `(.venv)` when it is active.

| What | Command | With make |
| --- | --- | --- |
| Run the tests (Claude mocked, costs nothing) | `python -m pytest -q` | `make test` |
| Run the 25-question eval (about US$0.50) | `python eval/run_eval.py` | `make eval` |
| Recall@5 only, no Claude calls | `python eval/run_eval.py --retrieval-only` | `make eval-retrieval` |
| Ask one question from the terminal | `python -m ops_copilot.cli "Why is W-1042 on hold?"` | `make ask Q="..."` |
| Download the MAS PDFs, then re-index | `python -m ops_copilot.fetch_mas` then `./run.sh --fresh` | `make mas` then `make index` |
| Start only the API / only the chat page | `python -m uvicorn ops_copilot.api:app --port 8000` / `python -m streamlit run ui/app.py` | `make serve` / `make ui` |

Call the API directly while it is running:

```bash
curl -s localhost:8000/ask -H 'content-type: application/json' \
  -d '{"question": "Why is W-1042 on hold, and what should ops do next?"}'
```

### Windows PowerShell (without Git Bash)

`run.sh` needs bash, so in PowerShell do the steps by hand:

```powershell
py -3.12 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass   # lets this window run the activate script
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,ui]"
Copy-Item .env.example .env; notepad .env   # paste both keys, save
python -m ops_copilot.generate_data
python -m ops_copilot.ingest --reset
python -m ops_copilot.demo                  # API + chat page together; Ctrl+C stops both
```

### Hosted demo (Render, free)

`render.yaml` deploys the chat page and the API as one free [Render](https://render.com) web service. n8n stays in the local Docker version.

1. In Render, choose **New > Blueprint** and pick this repository.
2. Paste `ANTHROPIC_API_KEY` and `PINECONE_API_KEY` when Render asks for them. The Pinecone index must already exist (`./run.sh` creates it once).
3. Wait for the build, then open the `onrender.com` link.

`scripts/start_hosted.sh` starts the API on an internal port and the chat page on Render's port. On the hosted copy the API is not reachable from outside, the API URL box and the n8n panel are hidden, and at most `OPS_COPILOT_DAILY_LIMIT` questions a day (40 by default) call Claude; after that the page says the limit is reached. A free service sleeps after 15 minutes without visitors, so the first visit after that takes about a minute.

## Chat page

`./run.sh` (or `python -m ops_copilot.demo`) opens a Streamlit page at http://localhost:8501 that calls `POST /ask`. Under each answer it shows latency, tool rounds, model, tokens, cache-hit rate and US$ cost, with the citations and tool calls (and their inputs) in expandable sections. The sidebar shows API health, offers example questions from `config.yaml` and keeps a running cost for the session.

**Automation (n8n) panel.** When n8n is running (`./run.sh`), the sidebar lists the withdrawals on hold. Pick one and click **Flag to n8n**: the page sends the same event the monitoring system would to the n8n webhook, and the result appears in the chat: the route and why, the alert n8n built, the agent's explanation with citations, and a link that opens that exact run in n8n. Untick "Ask the agent to explain" for a free, routing-only run.

The page holds no agent logic: it is an HTTP client like curl or n8n (`src/ops_copilot/ui_client.py`), and `tests/test_ui.py` checks it against the real FastAPI app. To show the page without the API, turn on **Use mock backend** in the sidebar (or `ui.use_mock_backend: true`); every mock answer starts with `[MOCK]`.

## The tools

The agent never touches the documents or the database directly. It has three tools. Claude reads each tool's description, decides which ones to call and with what inputs, and our Python code runs the call and sends the result back. Claude then writes the answer from those results. All three tools only read; none can change anything.

| Tool | Question it answers | Data it reads |
| --- | --- | --- |
| `search_docs` | "What does the procedure say?" | 14 HDX procedure documents (+ MAS PDFs) in Pinecone |
| `query_transactions` | "What happened to this payment?" / "How many…?" | `transactions` and `risk_flags` tables in SQLite |
| `get_risk_summary` | "How risky is this customer?" | `customers`, `risk_flags`, `transactions`, `destinations` tables |

A typical question uses all three. For *"Why is W-1042 on hold, and what should ops do next?"* the agent looks up W-1042 (`query_transactions`), sees it belongs to C-0311 and pulls that customer's risk picture (`get_risk_summary`), then searches the procedures for what to do (`search_docs`).

### 1. `search_docs`: search the procedures

**Inputs:** `query` (plain English, e.g. "escalate a withdrawal with two high-severity flags") and `source_set` (`procedures`, `mas` or `all`).

**How it works**

1. **Prepared once, at indexing time** (`python -m ops_copilot.ingest`): each procedure is split at its `##` headings into sections of up to about 500 words (50-word overlap for long sections). Each piece starts with its document title and section name so it makes sense on its own. MAS PDFs are split by page. The pieces are uploaded to a Pinecone index, which turns each into an embedding (a list of numbers that captures meaning) with its built-in `llama-text-embed-v2` model.
2. **At question time:** Pinecone turns the query into an embedding the same way and returns the pieces whose meaning is closest, so "two red flags" can find text that says "two high-severity alerts". With `all`, it searches the procedures and the MAS collection and keeps the best 5 overall.
3. Each result comes back with its text, a relevance score and a **citation** such as `withdrawal-holds.md § Escalate to Compliance`.

**Example:** "escalate a withdrawal with two high-severity flags" returns `withdrawal-holds.md § Escalate to Compliance` first, then `aml-transaction-monitoring.md § Handling by severity` and `withdrawal-holds.md § Service levels`.

**Guard rails:** the agent must cite the passages it used. After it answers, the code checks every citation against what was actually retrieved and drops any it made up. With `retrieval.backend: local` in `config.yaml`, the same pieces are searched by keyword (BM25) instead, with no key or network.

### 2. `query_transactions`: look up or count transactions

**Inputs:** any mix of filters, all optional: `txn_id`, `customer_id`, `txn_type` (deposit, withdrawal, trade), `status` (e.g. `held`), `hold_reason`, `asset`, minimum/maximum amount in SGD, start/end date. Plus `group_by` (none, status, type, asset, rail, hold reason or day), `order_by` (newest or largest) and `limit`.

**How it works**

1. **Check every input.** IDs must match a pattern (`W-1042`, `C-0311`), choices must come from fixed lists, dates must be real dates, amounts must be numbers. Anything else is rejected with a clear message that Claude can fix and retry.
2. **Build the query from fixed pieces.** Each filter adds a ready-made condition like `status = ?`; the values travel separately, so nothing Claude sends can become SQL. Sorting and grouping are also picked from fixed lists.
3. **Run it on a read-only connection** and return the number of matches and their SGD total, then either the rows (at most 25) or, with `group_by`, a count and total per group.
4. **For a single transaction,** it also returns the risk flags raised on it.

**Example:** `txn_id = W-1042` returns one held USDT withdrawal of S$18,556.50 to a wallet, held for `LARGE_WITHDRAWAL, NEW_DESTINATION, KYC_REFRESH_DUE`, with its flags: TM-01 (large amount, medium), TM-03 (wallet added 18 hours before, high) and TM-05 (S$19,000 deposited, converted to USDT and withdrawn the same day, high). `status = held, group_by = hold_reason` answers "what is on hold and why": 6 withdrawals, S$92,123 in total, 3 of them large withdrawals.

### 3. `get_risk_summary`: one customer's risk picture

**Input:** `customer_id`, e.g. `C-0311`.

**How it works**

1. Check the ID's format and that the customer exists.
2. Fix "today" to the data's date (10 Dec 2026, in `config.yaml`), so answers are the same every run, and work out the last 30 days and the last 12 months.
3. Run six read-only queries and return them together:
   - **profile:** country, occupation, KYC status and tier, last KYC review, PEP (politically exposed person), risk rating and score
   - **open or escalated flags**
   - **flags cleared in the last 12 months** (past alerts that were reviewed)
   - **activity in the last 30 days:** count and SGD total per type
   - **transactions on hold now**
   - **payout destinations added in the last 30 days** (a new wallet just before a large withdrawal is a classic warning sign)

**Example:** C-0311 is a freelance consultant with KYC `refresh_due`, risk rating high (78), open flags TM-01, TM-03, TM-05 and KYC-REFRESH, one deposit, one trade and one withdrawal of about S$18.5k each in 30 days, W-1042 on hold, and a wallet added on 7 Dec.

**What it does not do:** it does not calculate risk. The rating and score are stored fields; in a real company they would come from the compliance team's scoring model. The tool gathers the facts in one call so the agent does not need five separate lookups.

### The same tools over MCP

`src/ops_copilot/mcp_server.py` offers these three tools, plus `triage_withdrawal` (the same fixed routing rules n8n uses), as an MCP server. Any MCP client, such as Claude Code or Claude Desktop, can then use HDX's procedures and data directly. The client's own model does the reasoning, so the server makes no Claude calls and costs nothing. All four tools are marked read-only and go through the same validation as the agent's tools. It needs `data/ops.db` (`python -m ops_copilot.generate_data`) and, for Pinecone search, the keys in `.env`.

**Claude Code.** The repo has a `.mcp.json`, so start Claude Code from the repo folder with the venv active, and approve `payments-ops-copilot` when asked:

```bash
source .venv/Scripts/activate     # Git Bash on Windows (macOS/Linux: source .venv/bin/activate)
claude                            # then /mcp shows the server and its 4 tools
```

Then ask, for example: *"Using the payments-ops-copilot tools, which held withdrawals must go to Compliance L2, and what does the procedure say L1 must not do?"*

**Claude Desktop.** Settings, Developer, Edit Config, then add this (with your own path to the repo) and restart Claude Desktop:

```json
{
  "mcpServers": {
    "payments-ops-copilot": {
      "command": "C:\\path\\to\\payments-ops-agent\\.venv\\Scripts\\python.exe",
      "args": ["-m", "ops_copilot.mcp_server"]
    }
  }
}
```

## The data

Everything is synthetic and seeded (`seed: 42`, as of 2026-12-10), so the eval's reference answers are stable.

- `data/docs/`: 14 procedure documents for HDX: withdrawal holds, AML monitoring rules TM-01 to TM-08, KYC escalation and periodic review, risk rating, sanctions screening, travel rule, STR filing, fees, incidents, reconciliation, account freezes, hot wallets, data access.
- `data/ops.db`: customers, destinations, transactions and risk flags. Planted cases:

| Case | What it shows |
| --- | --- |
| W-1042 / C-0311 | 13,900 USDT (S$18,556.50) to a wallet added 19 hours earlier, same day as a S$19,000 deposit, KYC refresh overdue: TM-01, TM-03, TM-05 |
| C-0127 | Three PayNow deposits of S$9,500-9,800 in five days: TM-04 structuring, escalated |
| W-1088 / C-0088 | Bank wire held for a sanctions name match (TM-07) |
| W-1205 / C-0205 | PEP sending USDC to an unhosted wallet without travel-rule data |
| W-1043 / C-0042 | Dormant account reactivated (TM-08), cleared after a call-back |

- `data/mas/`: public MAS guidance PDFs, fetched with `python -m ops_copilot.fetch_mas` (or `make mas`): MAS Notice PSN02 (AML/CFT for payment service providers, incl. the DPT travel rule), its Guidelines, and the information paper on AML/CFT supervisory expectations for DPT service providers. They are not committed. Run `./run.sh --fresh` afterwards to re-index them; they go to the `mas` namespace with page-level citations. Any other MAS PDF dropped in the folder is picked up too.

## Evaluation

`python eval/run_eval.py` (or `make eval`) runs 25 questions from `eval/questions.yaml` (8 procedure, 6 data, 4 risk summary, 5 mixed, 2 refusals) and prints one table:

| Metric | How it is computed | Target |
| --- | --- | --- |
| Recall@5 | Share of expected source files among the chunks the agent's searches returned | 0.85 |
| Faithfulness | Judge (`claude-sonnet-5-5`, structured output) scores 1-5: claims supported by tool evidence | 4.0 |
| Correctness | Judge compares with the reference answer, pass/fail | 80% |
| Tool accuracy | Required tools called and nothing outside the allowed set | 90% |
| Latency | p50 and p95 seconds per question | p95 < 15 s |
| Cost | Mean US$ per question from logged tokens (judge reported separately) | < US$0.02 |

Each run writes `eval/results/<timestamp>.csv` and a summary JSON, so two runs (for example before and after a chunk-size change) can be compared. `python eval/run_eval.py --retrieval-only` checks recall@5 on the raw questions with no Claude calls.

### How the eval improves the agent

The eval does not tune anything by itself: nothing is trained or fine-tuned, and the model's weights never change. It makes changes measurable. Improvement comes from a loop:

```mermaid
flowchart LR
    R[Run 25 fixed questions] --> S[Score each answer<br/>code + judge]
    S --> D[Diagnose<br/>low scores + judge reasons]
    D --> C[Change one lever<br/>prompt, tools, retrieval, model]
    C --> R
```

1. **Run** the agent on the 25 questions, each with a reference answer.
2. **Score** each answer. Code measures what it can: recall@5, tool accuracy, latency and cost. The judge (a second Claude call) handles what code cannot: it reads the question, the answer, the reference answer and the evidence the tools returned, then scores faithfulness (is every claim backed by that evidence?) and correctness, and writes a short reason.
3. **Diagnose** from the low scores and the judge's reasons, which usually point straight at the cause.
4. **Change one lever**: the system prompt, a tool, retrieval settings (`chunk_tokens`, `top_k`) or the model and effort in `config.yaml`.
5. **Re-run** and compare with the previous CSV. Keep the change only if scores improve without regressions elsewhere.

A judge is used because "is this answer supported and correct?" cannot be checked with string matching, and grading 25 answers by hand after every change is too slow. It costs about US$0.20 per run. The judge can be wrong too, so its reasons are read and spot-checked: that is how the evidence-truncation bug below was found.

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

What the first run found, and what changed (one pass of the loop above):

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
- **Public demo cap.** `OPS_COPILOT_DAILY_LIMIT` caps the questions per day that call Claude (HTTP 429 after that). It is off for local runs and set to 40 on the hosted copy; a monthly spend limit in the Anthropic Console is the hard backstop.
- **Refusal fallback.** With `refusal_fallback: true`, a safety decline is re-run server-side on the fallback model the API picks (`fallbacks: "default"`).

## Repo layout

```
run.sh                   one command: Docker check, .env check, image, index, then API + chat page + n8n (--local: venv, no n8n)
config.yaml              models, effort, top_k, chunking, index, prices
prompts/system.md        system prompt (cached prefix)
src/ops_copilot/
  config.py              loads and validates config.yaml (pydantic)
  generate_data.py       seeded synthetic data with planted cases
  ingest.py              chunk + upsert text records to the Pinecone integrated index
  retrieval.py           search_docs: Pinecone or local BM25, citations
  db.py                  query_transactions, get_risk_summary: fixed SQL, read-only
  triage.py              routes a flagged withdrawal: Compliance L2, KYC team or Payments Ops L1
  tools.py               strict JSON schemas + dispatch
  agent.py               guard + Claude Messages API tool loop
  cost.py                usage -> US$, JSONL request log
  api.py                 FastAPI: POST /ask, POST /events/flagged-withdrawal, GET /events/held-withdrawals, GET /health
  cli.py                 one question from the terminal
  demo.py                starts the API and the chat page together (run.sh --local calls it)
  ui_client.py           HTTP client for the chat page
  n8n_client.py          HTTP client for the chat page's "Flag to n8n" panel
  mcp_server.py          the tools as an MCP server for Claude Code / Claude Desktop
ui/app.py                Streamlit chat page
n8n/flagged-withdrawal.json   n8n workflow: webhook -> triage -> route -> alert (any channel)
docker-compose.yml       API + chat page + n8n
scripts/flag_withdrawal.sh    sends a test event to the n8n webhook
eval/questions.yaml      25 questions with expected sources, tools, reference answers
eval/run_eval.py         the results table
tests/                   pytest with a mocked Anthropic client
```

## Automation with n8n

A monitoring system holds a withdrawal and calls a webhook. n8n asks the API to triage it, decides where it goes, and sends the alert to the right team. No messaging account is needed for the demo: the alert shows in the n8n run view and in the webhook reply.

![Flagging W-1042 from the chat page, then opening the n8n run](docs/flag-to-n8n.gif)

*W-1042 is flagged from the chat page; n8n routes it to Compliance L2 and the run view shows the path it took. (Recorded with "Ask the agent to explain" off, so no Claude call is made.)*

```mermaid
flowchart LR
    M[Monitoring system<br/>holds a withdrawal] -->|POST webhook| W[n8n: Flagged withdrawal]
    W -->|POST /events/flagged-withdrawal| API[Payments Ops Copilot API]
    API -->|route + reasons + agent answer| C{Escalate to<br/>Compliance?}
    C -->|yes| SC[Compliance alert]
    C -->|no| SO[Ops queue alert]
    SC --> CH{Channel<br/>configured?}
    SO --> CH
    CH -->|no: demo default| R[Reply + n8n run view]
    CH -->|yes| SL[Slack, Discord, Teams,<br/>Telegram or email]
```

**Who decides the route.** `POST /events/flagged-withdrawal` (`src/ops_copilot/triage.py`) applies the escalation rules from the procedures in plain code: a sanctions hit, two or more open high-severity flags on the customer, or an already escalated flag go to Compliance L2; an overdue KYC refresh goes to the KYC team; everything else goes to Payments Ops L1. The agent then writes the explanation and next steps with citations. n8n branches on the `escalate_to_compliance` field, never on the wording of an answer, so the automation is repeatable and testable.

### Run it

`./run.sh` starts n8n with everything else. Then click **Flag to n8n** in the chat page's sidebar, or send the event from a terminal:

```bash
./scripts/flag_withdrawal.sh W-1042          # full triage, about US$0.05
./scripts/flag_withdrawal.sh W-1088 --free   # routing only, no Claude call
```

`./run.sh` (or `docker compose up --build`) starts three containers: the API on http://localhost:8000, the chat page on http://localhost:8501 and n8n on http://localhost:5678. n8n imports and publishes `n8n/flagged-withdrawal.json` on every start, so the webhook works straight away. Open n8n once to create the local owner account, then see each run under Executions.

The webhook replies with the triage, the alert text and `delivered_via: "n8n only (no channel configured)"`. Open n8n, then Executions, to see each step of the run.

### Sending alerts to a real channel

The workflow ends in an ordinary HTTP call, so the alert can go anywhere by swapping or adding the last node:

| Channel | What to change |
| --- | --- |
| Slack | Put two incoming-webhook URLs in `.env` as `SLACK_WEBHOOK_COMPLIANCE` and `SLACK_WEBHOOK_OPS`; the workflow uses them as they are |
| Microsoft Teams, Discord | Use their incoming-webhook URLs in the same two variables, and change the body of "Post to Slack" to their message format |
| Telegram, Gmail, Outlook | Replace "Post to Slack" with n8n's Telegram, Gmail or Microsoft Outlook node and add the credential in n8n |
| Ticketing (Jira, ServiceNow) | Replace it with the matching n8n node to open a case for the team instead of a chat message |

A disabled "Email fallback (Gmail)" node already sits on the failure path: add a Gmail credential in n8n, enable the node, set `ALERT_EMAIL` in `.env` and publish.

## Why the agent is in Python, not n8n

n8n is good at wiring systems together, but the agent logic needs tests, evaluation and version control, so it lives here and n8n calls it over HTTP. The routing rules are in Python for the same reason: they are covered by tests, which a rule inside an n8n IF node would not be.
