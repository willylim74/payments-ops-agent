#!/usr/bin/env bash
# Pretend to be the monitoring system: tell n8n that a withdrawal was flagged and held.
#   ./scripts/flag_withdrawal.sh W-1042          full triage with the agent's explanation
#   ./scripts/flag_withdrawal.sh W-1088 --free   routing only, no Claude call
set -euo pipefail
TXN=${1:-W-1042}
EXPLAIN=true
[[ "${2:-}" == "--free" ]] && EXPLAIN=false
curl -sS -X POST "${N8N_URL:-http://localhost:5678}/webhook/flagged-withdrawal" \
  -H 'content-type: application/json' \
  -d "{\"txn_id\": \"$TXN\", \"explain\": $EXPLAIN}"
echo
