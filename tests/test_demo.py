# Tests for the one-command demo launcher.
import subprocess
import sys

from ops_copilot import demo


# If the server process has already crashed, the launcher stops waiting at once instead of
# hanging for the full timeout.
def test_wait_for_gives_up_when_process_exits():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert demo.wait_for("http://127.0.0.1:9/health", timeout=30, proc=proc) is False


def test_stop_terminates_running_processes():
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    demo.stop([proc])
    assert proc.poll() is not None


# Without Streamlit the launcher stops before starting anything, and says how to install it.
def test_preflight_stops_when_streamlit_missing(monkeypatch):
    import importlib.util

    import pytest

    from ops_copilot.config import get_settings

    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "streamlit" else real(name, *a))
    with pytest.raises(SystemExit, match=r"pip install -e"):
        demo.preflight(get_settings())
