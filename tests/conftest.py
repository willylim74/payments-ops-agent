"""Test fixtures. Tests never touch the network: Claude is mocked and retrieval uses the local backend."""

# In plain English: shared setup for all tests. Tests never touch the internet: Claude is
# replaced by a fake that returns pre-written replies, and search runs offline.
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


# Before any test runs: write a test copy of config.yaml pointing at a temporary folder,
# switch search to offline mode, and build a fresh test database there.
@pytest.fixture(scope="session", autouse=True)
def test_config(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("ops")
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text())
    cfg["data"]["db_path"] = str(tmp / "ops.db")
    cfg["retrieval"]["backend"] = "local"
    cfg["logging"]["request_log"] = str(tmp / "requests.jsonl")
    path = tmp / "config.yaml"
    path.write_text(yaml.safe_dump(cfg))

    mp = pytest.MonkeyPatch()
    mp.setenv("OPS_COPILOT_CONFIG", str(path))
    from ops_copilot import config, retrieval
    config.get_settings.cache_clear()
    retrieval.get_retriever.cache_clear()

    from ops_copilot.generate_data import build
    build(config.get_settings())
    yield config.get_settings()
    mp.undo()
    config.get_settings.cache_clear()
    retrieval.get_retriever.cache_clear()


# ---- a minimal fake of the Anthropic client -------------------------------------------------

# Helpers that build pretend Claude replies: a text answer, a tool request, a full response.
def text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def tool_block(id_: str, name: str, input_: dict):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


def response(content, stop_reason="end_turn", model="claude-sonnet-5-5", input_tokens=1000, output_tokens=200,
             cache_read=0, cache_write=0):
    return SimpleNamespace(
        content=content, stop_reason=stop_reason, model=model,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                              cache_read_input_tokens=cache_read, cache_creation_input_tokens=cache_write),
    )


# The fake Claude. Each test gives it a script of replies. Every time the agent 'calls Claude',
# the fake records exactly what was sent and hands back the next scripted reply.
class FakeMessages:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        if "messages" in kwargs:  # snapshot: the agent keeps appending to the same list
            kwargs = {**kwargs, "messages": list(kwargs["messages"])}
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("FakeMessages ran out of scripted responses")
        r = self.responses.pop(0)
        return r(kwargs) if callable(r) else r


# Looks like the real Anthropic client from the agent's point of view.
class FakeClient:
    """`messages` serves the guard; `beta.messages` serves the agent (refusal fallback is on by default)."""

    def __init__(self, agent_responses, guard_responses=None):
        self.messages = FakeMessages(guard_responses or [])
        self.beta = SimpleNamespace(messages=FakeMessages(agent_responses))


# A pre-written reply from the screening model saying the question is allowed.
def guard_ok(category: str = "ops"):
    return response([text_block(f'{{"category": "{category}", "reason": "test"}}')],
                    model="claude-haiku-5-5", input_tokens=150, output_tokens=20)
