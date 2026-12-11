#!/usr/bin/env bash
# Pretend to be the monitoring system: tell n8n that a withdrawal was flagged and held.
#   ./scripts/flag_withdrawal.sh W-1042          full triage with the agent's explanation
#   ./scripts/flag_withdrawal.sh W-1088 --free   routing only, no Claude call
#   RAW=1 ./scripts/flag_withdrawal.sh W-1042    print the raw JSON reply
set -euo pipefail
TXN=${1:-W-1042}
EXPLAIN=true
[[ "${2:-}" == "--free" ]] && EXPLAIN=false
N8N=${N8N_URL:-http://localhost:5678}

# n8n takes a while to start. Until it is ready, Docker accepts the connection and
# drops it, which curl reports as "Empty reply from server". So wait for /healthz.
for i in $(seq 1 60); do
  curl -sf -o /dev/null "$N8N/healthz" && break
  [[ $i == 1 ]] && echo "[flag] Waiting for n8n at $N8N to be ready..."
  [[ $i == 60 ]] && { echo "[flag] n8n is not ready after 2 minutes. Check: docker compose logs n8n --tail 50"; exit 1; }
  sleep 2
done

echo "[flag] Sending flagged withdrawal $TXN to n8n (explain=$EXPLAIN)..."
REPLY=$(curl -sS -X POST "$N8N/webhook/flagged-withdrawal" \
  -H 'content-type: application/json' \
  -d "{\"txn_id\": \"$TXN\", \"explain\": $EXPLAIN}")

# Print it readably if Python is around (it is, inside the venv); otherwise raw JSON.
PY=$(command -v python || command -v python3 || true)
if [[ -n "${RAW:-}" || -z "$PY" ]]; then
  echo "$REPLY"
  exit 0
fi
REPLY="$REPLY" "$PY" - <<'PYEOF'
import json, os
raw = os.environ["REPLY"]
try:
    r = json.loads(raw)
except ValueError:
    print(raw); raise SystemExit
t = r.get("triage") or {}
if not t:
    print(json.dumps(r, indent=2)); raise SystemExit
print()
print(f"Transaction : {t.get('txn_id')}  customer {t.get('customer_id')}  {t.get('amount_sgd')} SGD  {t.get('asset')}")
print(f"Route       : {t.get('route')}  (escalate to Compliance: {t.get('escalate_to_compliance')})")
for reason in t.get("route_reasons") or []:
    print(f"  - {reason}")
print(f"Delivered   : {r.get('delivered_via')}")
if t.get("answer"):
    print("\n--- Ops Copilot explanation ---\n")
    print(t["answer"])
    print(f"\nCost US${t.get('cost_usd') or 0:.3f}   request {t.get('request_id')}")
PYEOF
