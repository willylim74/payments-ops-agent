#!/usr/bin/env sh
# Start the public hosted demo in ONE container: the API on an internal port, the chat page on $PORT.
# Used by render.yaml (Render free web service). Keys come from the host's environment settings.
set -e
PORT="${PORT:-8501}"
export OPS_COPILOT_HOSTED=1
export OPS_COPILOT_API_URL="http://127.0.0.1:8000"
export OPS_COPILOT_DAILY_LIMIT="${OPS_COPILOT_DAILY_LIMIT:-40}"

test -f data/ops.db || python -m ops_copilot.generate_data

# The API listens on localhost only, so visitors reach it through the chat page, not directly.
uvicorn ops_copilot.api:app --host 127.0.0.1 --port 8000 &
python - <<'PY'
import time, urllib.request
for _ in range(60):
    try:
        urllib.request.urlopen("http://127.0.0.1:8000/health", timeout=2); break
    except Exception:
        time.sleep(1)
PY

exec python -m streamlit run ui/app.py --server.address 0.0.0.0 --server.port "$PORT" \
  --server.headless true --browser.gatherUsageStats false --client.toolbarMode minimal
