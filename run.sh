#!/usr/bin/env bash
# Ops Copilot: run the demo from a cold start.
#
#   ./run.sh            set up whatever is missing, then start the API and the chat page
#   ./run.sh --fresh    also rebuild the demo data and the search index
#
# Works in Git Bash on Windows, and on macOS and Linux. Each step is skipped when it is
# already done, so running it again starts in a few seconds.
set -euo pipefail
cd "$(dirname "$0")"

FRESH=0
[[ "${1:-}" == "--fresh" ]] && FRESH=1
say() { printf '\n[run] %s\n' "$*"; }

# 1. Python virtual environment (.venv), created once.
if [[ -f .venv/Scripts/activate ]]; then
  VENV_ACTIVATE=.venv/Scripts/activate            # Windows
elif [[ -f .venv/bin/activate ]]; then
  VENV_ACTIVATE=.venv/bin/activate                # macOS / Linux
else
  say "Creating the virtual environment (.venv) ..."
  if command -v py >/dev/null 2>&1; then
    py -3.12 -m venv .venv || py -3 -m venv .venv
  else
    python3 -m venv .venv
  fi
  if [[ -f .venv/Scripts/activate ]]; then VENV_ACTIVATE=.venv/Scripts/activate; else VENV_ACTIVATE=.venv/bin/activate; fi
fi
# shellcheck disable=SC1090
source "$VENV_ACTIVATE"
say "Using $(command -v python)"

# 2. Packages: install when the project, its chat page or pyproject.toml changed since the last install.
STAMP=.venv/.ops-copilot-installed
if [[ ! -f "$STAMP" || pyproject.toml -nt "$STAMP" ]] || ! python -c "import ops_copilot, streamlit" 2>/dev/null; then
  say "Installing packages (first run takes a few minutes) ..."
  python -m pip install -q --upgrade pip
  python -m pip install -q -e ".[dev,ui]"
  touch "$STAMP"
fi

# 3. API keys. .env is never committed; stop with a clear message if it still has the placeholders.
if [[ ! -f .env ]]; then
  cp .env.example .env
  say "Created .env. Open it, paste your ANTHROPIC_API_KEY and PINECONE_API_KEY, save, then run ./run.sh again."
  exit 1
fi
if grep -Eq '^ANTHROPIC_API_KEY=(sk-ant-\.\.\.)?$' .env; then
  say "ANTHROPIC_API_KEY in .env is still the placeholder. Paste your key, save, then run ./run.sh again."
  exit 1
fi

# 4. Demo data (seeded, so it is the same every time).
if [[ $FRESH == 1 || ! -f data/ops.db ]]; then
  say "Generating the demo data (data/ops.db) ..."
  python -m ops_copilot.generate_data
fi

# 5. Search index: upload the procedures (and MAS PDFs, if downloaded) to Pinecone once.
#    Skipped when the local search backend is selected, or when it was already done.
INDEXED=.venv/.ops-copilot-indexed
BACKEND=$(python -c "from ops_copilot.config import get_settings; print(get_settings().retrieval.backend)")
if [[ "${OPS_COPILOT_RETRIEVAL:-$BACKEND}" == "pinecone" ]]; then
  if [[ $FRESH == 1 || ! -f "$INDEXED" ]]; then
    if grep -Eq '^PINECONE_API_KEY=(pcsk_\.\.\.)?$' .env; then
      say "PINECONE_API_KEY in .env is still the placeholder. Paste it, or set retrieval.backend: local in config.yaml."
      exit 1
    fi
    say "Building the Pinecone search index ..."
    python -m ops_copilot.ingest --reset
    touch "$INDEXED"
  fi
fi

# 6. Start the API and the chat page together. Ctrl+C stops both.
say "Starting the demo ..."
exec python -m ops_copilot.demo
