# Tests for the Streamlit chat page and its HTTP client. The client is tested against the real
# FastAPI app (with the fake Claude), so if the API's reply changes shape, these tests fail.
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import FakeClient, guard_ok, response, text_block, tool_block

from ops_copilot import api
from ops_copilot.agent import Agent
from ops_copilot.ui_client import ApiClient, CopilotError, MockClient, parse_answer

# TestClient warns about the 5 s health-check timeout; the real httpx client honours it.
pytestmark = pytest.mark.filterwarnings("ignore:You should not use the 'timeout' argument")

APP = Path(__file__).resolve().parents[1] / "ui" / "app.py"


def teardown_function():
    api.app.dependency_overrides.clear()


# An ApiClient whose HTTP calls go straight into the FastAPI app, no server needed.
def client_for(agent) -> ApiClient:
    api.app.dependency_overrides[api.get_agent] = lambda: agent
    return ApiClient("http://testserver", 5, http=TestClient(api.app))


def test_ask_parses_the_real_api_reply():
    fake = FakeClient(
        guard_responses=[guard_ok()],
        agent_responses=[
            response([tool_block("t1", "search_docs", {"query": "FAST fee", "source_set": "procedures"})],
                     stop_reason="tool_use"),
            response([text_block("The FAST fee is S$1.00.")], cache_read=1200),
        ],
    )
    a = client_for(Agent(client=fake)).ask("What is the FAST withdrawal fee?")
    assert a.answer == "The FAST fee is S$1.00."
    assert [t.name for t in a.tool_calls] == ["search_docs"] and a.tool_calls[0].round == 1
    assert a.rounds == 2 and a.cost_usd > 0 and not a.blocked
    assert a.input_tokens > a.output_tokens > 0
    assert 0 < a.cache_hit_rate <= 1
    assert a.sources  # the search returned at least one procedure file


def test_health_reports_backend_details():
    h = client_for(Agent(client=FakeClient([]))).health()
    assert h.ok and h.db_present and h.retrieval_backend == "local"


def test_validation_error_is_readable():
    with pytest.raises(CopilotError, match="HTTP 422"):
        client_for(Agent(client=FakeClient([]))).ask("hi")


def test_upstream_error_is_readable():
    def boom(_):
        raise RuntimeError("upstream down")
    fake = FakeClient(guard_responses=[guard_ok()], agent_responses=[boom])
    with pytest.raises(CopilotError, match="HTTP 502.*upstream down"):
        client_for(Agent(client=fake)).ask("anything at all")


# With nothing listening, health says so and asking raises a clear error instead of crashing the page.
def test_api_down():
    def refuse(request):
        raise httpx.ConnectError("connection refused", request=request)
    c = ApiClient("http://x", 5, http=httpx.Client(base_url="http://x", transport=httpx.MockTransport(refuse)))
    assert c.health().ok is False
    with pytest.raises(CopilotError, match="Cannot reach the API"):
        c.ask("Why is W-1042 on hold?")


def test_parse_rejects_a_reply_without_an_answer():
    with pytest.raises(CopilotError):
        parse_answer({"request_id": "x"})
    with pytest.raises(CopilotError):
        parse_answer(["not", "a", "dict"])


def test_mock_answers_are_labelled():
    assert MockClient().ask("test question").answer.startswith("[MOCK]")


# Runs the page itself headlessly in mock mode: ask a question, then clear the chat.
def test_page_in_mock_mode():
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=30)
    at.session_state["use_mock"] = True
    at.run()
    assert not at.exception
    assert any("Mock mode" in w.value for w in at.sidebar.warning)

    at.chat_input[0].set_value("Why is W-1042 on hold?").run()
    assert not at.exception
    assert any(m.value.startswith("[MOCK]") for m in at.markdown)
    assert at.sidebar.metric[0].value == "1"

    at.sidebar.button[0].click().run()          # first example question
    assert at.sidebar.metric[0].value == "2"
    at.sidebar.button[-1].click().run()         # clear chat
    assert at.sidebar.metric[0].value == "0"
