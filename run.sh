#!/usr/bin/env bash
# Payments Ops Copilot: start everything from a cold start with one command.
#
#   ./run.sh              API + chat page + n8n in Docker, with progress, then opens n8n and the chat page
#   ./run.sh --fresh      also rebuild the image from scratch, the demo data and the search index
#   ./run.sh --local      no Docker: API + chat page from a Python venv (no n8n)
#
# Works in Git Bash on Windows, and on macOS and Linux. Each step is skipped when it is
# already done, so running it again starts in well under a minute. Ctrl+C stops everything.
set -euo pipefail
cd "$(dirname "$0")"

FRESH=0
LOCAL=0
for arg in "$@"; do
  case "$arg" in
    --fresh) FRESH=1 ;;
    --local) LOCAL=1 ;;
    *) echo "Unknown option: $arg (use --fresh and/or --local)"; exit 2 ;;
  esac
done

STEPS=6
STEP=0
step() { STEP=$((STEP + 1)); printf '\n[run %d/%d] %s\n' "$STEP" "$STEPS" "$*"; }
say()  { printf '[run] %s\n' "$*"; }

# API keys. .env is never committed; stop with a clear message if it still has the placeholders.
check_env() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    say "Created .env. Open it, paste your ANTHROPIC_API_KEY and PINECONE_API_KEY, save, then run ./run.sh again."
    exit 1
  fi
  if grep -Eq '^ANTHROPIC_API_KEY=(sk-ant-\.\.\.)?[[:space:]]*$' .env; then
    say "ANTHROPIC_API_KEY in .env is still the placeholder. Paste your key, save, then run ./run.sh again."
    exit 1
  fi
}

# Retrieval backend from config.yaml (pinecone or local); OPS_COPILOT_RETRIEVAL overrides it.
backend() {
  if [[ -n "${OPS_COPILOT_RETRIEVAL:-}" ]]; then echo "$OPS_COPILOT_RETRIEVAL"; return; fi
  awk '/^retrieval:/{r=1;next} r&&/^[^ #]/{r=0} r&&/^ +backend:/{print $2; exit}' config.yaml
}

open_browser() {
  if command -v start >/dev/null 2>&1; then start "" "$1" 2>/dev/null || true       # Git Bash
  elif command -v open >/dev/null 2>&1; then open "$1" 2>/dev/null || true          # macOS
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$1" >/dev/null 2>&1 || true
  fi
}

# Waits for one service to answer on its health URL, showing the seconds as they pass.
wait_for() {
  local name=$1 url=$2 service=$3 limit=${4:-180} t=0
  while ! curl -sf -o /dev/null --max-time 3 "$url"; do
    if (( t >= limit )); then
      printf '\r  %-10s not ready after %ds. Last log lines:\n' "$name" "$t"
      docker compose logs --tail 25 "$service"
      say "Fix the error above, then run ./run.sh again. Stopping the containers."
      docker compose down >/dev/null 2>&1 || true
      exit 1
    fi
    printf '\r  %-10s starting... %3ds' "$name" "$t"
    sleep 2
    t=$((t + 2))
  done
  printf '\r  %-10s ready (%ds)        %s\n' "$name" "$t" "$url"
}

# ---------------------------------------------------------------------------------------------
# --local: the earlier path, without Docker or n8n.
# ---------------------------------------------------------------------------------------------
if [[ $LOCAL == 1 ]]; then
  STEPS=5
  step "Python virtual environment (.venv)"
  if [[ -f .venv/Scripts/activate ]]; then
    VENV_ACTIVATE=.venv/Scripts/activate            # Windows
  elif [[ -f .venv/bin/activate ]]; then
    VENV_ACTIVATE=.venv/bin/activate                # macOS / Linux
  else
    say "Creating .venv ..."
    if command -v py >/dev/null 2>&1; then py -3.12 -m venv .venv || py -3 -m venv .venv; else python3 -m venv .venv; fi
    if [[ -f .venv/Scripts/activate ]]; then VENV_ACTIVATE=.venv/Scripts/activate; else VENV_ACTIVATE=.venv/bin/activate; fi
  fi
  # shellcheck disable=SC1090
  source "$VENV_ACTIVATE"
  say "Using $(command -v python)"

  step "Packages"
  STAMP=.venv/.ops-copilot-installed
  if [[ ! -f "$STAMP" || pyproject.toml -nt "$STAMP" ]] || ! python -c "import ops_copilot, streamlit" 2>/dev/null; then
    say "Installing (first run takes a few minutes) ..."
    python -m pip install -q --upgrade pip
    python -m pip install -q -e ".[dev,ui]"
    touch "$STAMP"
  else
    say "Already installed."
  fi

  step "API keys (.env)"
  check_env
  say "OK."

  step "Demo data and search index"
  if [[ $FRESH == 1 || ! -f data/ops.db ]]; then python -m ops_copilot.generate_data; fi
  if [[ "$(backend)" == "pinecone" ]]; then
    if [[ $FRESH == 1 || ! -f .venv/.ops-copilot-indexed ]]; then
      say "Building the Pinecone search index ..."
      python -m ops_copilot.ingest --reset
      touch .venv/.ops-copilot-indexed
    else
      say "Search index already built."
    fi
  fi

  step "Starting the API and the chat page (Ctrl+C stops both)"
  exec python -m ops_copilot.demo
fi

# ---------------------------------------------------------------------------------------------
# Default: everything in Docker (API, chat page, n8n).
# ---------------------------------------------------------------------------------------------
step "Checking Docker"
if ! command -v docker >/dev/null 2>&1; then
  say "Docker is not installed. Install Docker Desktop, or run ./run.sh --local for the chat page without n8n."
  exit 1
fi
if ! docker info >/dev/null 2>&1; then
  say "Docker is installed but not running. Start Docker Desktop, wait until it says it is running, then try again."
  exit 1
fi
say "Docker is running."

step "API keys (.env)"
check_env
say "OK."

# The image is rebuilt only when the code inside it changed. A fingerprint of those files is
# stored on the image as a label, and compared on every run.
step "App image"
IMAGE=payments-ops-copilot:local
hash_cmd() { if command -v sha1sum >/dev/null 2>&1; then sha1sum; else shasum; fi; }
SRC_HASH=$(find Dockerfile pyproject.toml config.yaml src ui prompts data/docs -type f \
             ! -path '*__pycache__*' ! -name '*.pyc' 2>/dev/null | LC_ALL=C sort \
           | while IFS= read -r f; do printf '%s\n' "$f"; cat "$f"; done | hash_cmd | cut -c1-12)
export SRC_HASH
BUILT_HASH=$(docker image inspect -f '{{ index .Config.Labels "ops-copilot.src-hash" }}' "$IMAGE" 2>/dev/null || true)
if [[ $FRESH == 1 ]]; then
  say "Rebuilding from scratch (--fresh) ..."
  docker compose build --no-cache api
elif [[ -z "$BUILT_HASH" ]]; then
  say "No image yet. Building it (the first time takes a few minutes) ..."
  docker compose build api
elif [[ "$BUILT_HASH" == "$SRC_HASH" ]]; then
  say "Image is up to date ($IMAGE, code $SRC_HASH). Skipping the build."
else
  say "The code changed since the last build. Rebuilding (only the changed layers) ..."
  docker compose build api
fi

# The index lives in Pinecone, so it is built once and remembered with a stamp file.
step "Search index"
INDEXED=.ops-copilot-indexed
if [[ "$(backend)" != "pinecone" ]]; then
  say "Local search selected: nothing to build."
elif [[ $FRESH == 0 && ( -f $INDEXED || -f .venv/.ops-copilot-indexed ) ]]; then
  say "Already built. (./run.sh --fresh rebuilds it.)"
else
  if grep -Eq '^PINECONE_API_KEY=(pcsk_\.\.\.)?[[:space:]]*$' .env; then
    say "PINECONE_API_KEY in .env is still the placeholder. Paste it, or set retrieval.backend: local in config.yaml."
    exit 1
  fi
  say "Uploading the procedures to Pinecone ..."
  docker compose run --rm --no-deps api python -m ops_copilot.ingest --reset
  touch "$INDEXED"
fi

step "Starting the containers"
UP_ARGS=(-d)
[[ $FRESH == 1 ]] && UP_ARGS+=(--force-recreate)
docker compose up "${UP_ARGS[@]}"

step "Waiting for each service"
wait_for "API" "http://localhost:8000/health" api
wait_for "Chat page" "http://localhost:8501/_stcore/health" ui
wait_for "n8n" "http://localhost:5678/healthz" n8n
# The workflow's webhook is registered when n8n says it only takes POST there.
t=0
until curl -s --max-time 3 http://localhost:5678/webhook/flagged-withdrawal | grep -q "not registered for GET"; do
  (( t >= 60 )) && { say "The n8n webhook is not live yet. Check: docker compose logs n8n --tail 50"; break; }
  printf '\r  %-10s registering... %3ds' "Webhook" "$t"
  sleep 2; t=$((t + 2))
done
printf '\r  %-10s live          http://localhost:5678/webhook/flagged-withdrawal\n' "Webhook"


cat <<'EOF'

  Everything is running:
    Chat page   http://localhost:8501   (sidebar: "Automation (n8n)" > Flag to n8n)
    n8n         http://localhost:5678   (first visit: create the local owner account)
    API docs    http://localhost:8000/docs

  From another terminal:  ./scripts/flag_withdrawal.sh W-1042
  Press Ctrl+C here to stop everything. API requests are shown below.

EOF
# n8n opens on the triage workflow (or its sign-in page); the chat page opens last so it is in front.
open_browser "http://localhost:5678/workflow/OpsCopilotTriage"
sleep 1
open_browser "http://localhost:8501"

stop_all() {
  printf '\n[run] Stopping the containers ...\n'
  docker compose down
  exit 0
}
trap stop_all INT TERM
# Show the API's requests, without the health checks Docker makes every few seconds.
docker compose logs -f --tail 0 --no-log-prefix api | grep --line-buffered -vE 'GET /(health|events/held-withdrawals)' &
wait $!
