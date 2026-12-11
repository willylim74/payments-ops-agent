"""Start the whole demo with one command: the API and the chat page together.

    python -m ops_copilot.demo            # or: make demo
    python -m ops_copilot.demo --no-browser

It creates the demo database if it is missing, starts the API, waits until it answers on
/health, starts the chat page and opens it in the browser. Ctrl+C stops both.
Works the same on Windows, macOS and Linux (no make or bash needed).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from .config import ROOT, get_settings

UI_PORT = 8501


# Ask a URL until it answers, or give up after 'timeout' seconds.
def wait_for(url: str, timeout: float, proc: subprocess.Popen) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:  # the process has already exited: no point waiting
            return False
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


# Warn early about the two things that most often stop a demo: missing keys and missing data.
def preflight(settings) -> None:
    # The chat page needs the optional 'ui' extras; stop early with the fix instead of failing halfway.
    if importlib.util.find_spec("streamlit") is None:
        raise SystemExit('[demo] Streamlit is not installed. Run:  python -m pip install -e ".[dev,ui]"')

    # get_settings() has already loaded .env into the environment.
    keys = ["ANTHROPIC_API_KEY"]
    if settings.retrieval.backend == "pinecone" and os.environ.get("OPS_COPILOT_RETRIEVAL") != "local":
        keys.append("PINECONE_API_KEY")
    for key in keys:
        if not os.environ.get(key, "").strip():
            print(f"[demo] Warning: {key} is not set in .env. Questions will fail until it is.")

    db_path = Path(ROOT, settings.data.db_path)
    if not db_path.exists():
        print("[demo] No demo database yet: generating data/ops.db ...")
        subprocess.run([sys.executable, "-m", "ops_copilot.generate_data"], cwd=ROOT, check=True)


def stop(procs: list[subprocess.Popen]) -> None:
    for p in procs:
        if p.poll() is None:
            p.terminate()
    for p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


def main() -> int:
    ap = argparse.ArgumentParser(description="Start the Ops Copilot API and chat page together.")
    ap.add_argument("--no-browser", action="store_true", help="don't open the chat page automatically")
    args = ap.parse_args()

    settings = get_settings()
    preflight(settings)

    api_url = settings.ui.api_base_url.rstrip("/")
    api_port = str(urlparse(api_url).port or 8000)
    ui_url = f"http://localhost:{UI_PORT}"
    procs: list[subprocess.Popen] = []
    try:
        # Step 1: the API.
        print(f"[demo] Starting the API on {api_url} ...")
        api = subprocess.Popen([sys.executable, "-m", "uvicorn", "ops_copilot.api:app",
                                "--host", "127.0.0.1", "--port", api_port], cwd=ROOT)
        procs.append(api)
        # Ask 127.0.0.1 directly: on Windows 'localhost' can resolve to IPv6 first, which the API is not on.
        if not wait_for(f"http://127.0.0.1:{api_port}/health", 60, api):
            if api.poll() is None:
                print(f"[demo] The API did not answer within 60 s. Is something else using port {api_port}?")
            else:
                print(f"[demo] The API stopped (exit code {api.returncode}). See the error above.")
            return 1
        print("[demo] API is up.")

        # Step 2: the chat page. 'headless' stops Streamlit asking questions or opening its own tab.
        print(f"[demo] Starting the chat page on {ui_url} ...")
        ui = subprocess.Popen([sys.executable, "-m", "streamlit", "run", str(Path(ROOT, "ui", "app.py")),
                               "--server.port", str(UI_PORT), "--server.address", "127.0.0.1",
                               "--server.headless", "true",
                               "--browser.gatherUsageStats", "false"], cwd=ROOT)
        procs.append(ui)
        if not wait_for(f"http://127.0.0.1:{UI_PORT}/_stcore/health", 60, ui):
            print("[demo] The chat page did not start. See the error above.")
            return 1

        print(f"\n[demo] Ready. Chat page: {ui_url}   API docs: {api_url}/docs")
        print("[demo] Press Ctrl+C to stop both.\n")
        if not args.no_browser:
            webbrowser.open(ui_url)

        # Step 3: keep running until Ctrl+C, or until either process stops on its own.
        while all(p.poll() is None for p in procs):
            time.sleep(1)
        print("[demo] One of the processes stopped. Shutting down the other.")
        return 1
    except KeyboardInterrupt:
        print("\n[demo] Stopping ...")
        return 0
    finally:
        stop(procs)


if __name__ == "__main__":
    sys.exit(main())
