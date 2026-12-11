"""Load and validate config.yaml. Every tunable in the project comes from here."""

# In plain English: this file reads config.yaml (the project's settings file) and checks
# that every setting is present and has the right type before the rest of the program uses it.
# If a setting is missing or misspelled, the program stops early with a clear error.
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# ROOT is the top folder of the project, so file paths in config.yaml can be written relative to it.
ROOT = Path(__file__).resolve().parents[2]


# Each class below describes one section of config.yaml. Pydantic (the library behind
# BaseModel) checks the types: for example, max_tokens must be a whole number.
class Models(BaseModel):
    agent: str
    guard: str
    judge: str


# Settings for the main agent: how hard the model thinks (effort), the answer length limit and loop limits.
class AgentCfg(BaseModel):
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = 8000
    # le=10 means 'at most 10': a safety cap so a confused model cannot loop forever.
    max_tool_rounds: int = Field(5, ge=1, le=10)
    refusal_fallback: bool = True
    prompt_cache: bool = True
    system_prompt_path: str = "prompts/system.md"


# Settings for the cheap 'is this question allowed?' check that runs before the agent.
class GuardCfg(BaseModel):
    enabled: bool = True
    effort: Literal["low", "medium", "high"] = "low"
    max_tokens: int = 1000


# Where the data lives, and how the fake (synthetic) data set is generated.
class DataCfg(BaseModel):
    db_path: str
    docs_dir: str
    mas_dir: str
    as_of_date: str
    seed: int = 42
    n_customers: int = 400
    n_transactions: int = 2000
    max_rows_returned: int = 25


# Settings for document search: which search engine to use, and how documents are cut into pieces.
class RetrievalCfg(BaseModel):
    backend: Literal["pinecone", "local"] = "pinecone"
    index_name: str
    cloud: str = "aws"
    region: str = "us-east-1"
    embed_model: str = "llama-text-embed-v2"
    text_field: str = "chunk_text"
    namespaces: dict[str, str]
    top_k: int = 5
    chunk_tokens: int = 500
    chunk_overlap: int = 50


# Prices in US$ per 1 million tokens (a token is roughly 3/4 of a word), used to work out cost.
class Price(BaseModel):
    input: float
    output: float
    cache_write: float
    cache_read: float


class LoggingCfg(BaseModel):
    request_log: str = "logs/requests.jsonl"


class EvalCfg(BaseModel):
    questions_path: str = "eval/questions.yaml"
    results_dir: str = "eval/results"


# Settings for the Streamlit chat page (ui/app.py): where the API is and which examples to offer.
class UiCfg(BaseModel):
    api_base_url: str = "http://localhost:8000"
    request_timeout_s: float = Field(120, gt=0)
    use_mock_backend: bool = False
    example_questions: list[str] = []


# Settings bundles every section above into one object the rest of the code reads from.
class Settings(BaseModel):
    models: Models
    agent: AgentCfg
    guard: GuardCfg
    data: DataCfg
    retrieval: RetrievalCfg
    prices: dict[str, Price]
    logging: LoggingCfg = LoggingCfg()
    eval: EvalCfg = EvalCfg()
    ui: UiCfg = UiCfg()

    # Turns a relative path such as 'data/ops.db' into a full path on this computer.
    def path(self, rel: str) -> Path:
        """Resolve a config path relative to the repo root."""
        p = Path(rel)
        return p if p.is_absolute() else ROOT / p


# Reads the settings file. It also loads secret keys from the .env file into the environment,
# so the Anthropic and Pinecone libraries can find them without the keys ever appearing in the code.
def load_settings(path: str | Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    cfg_path = Path(path or os.environ.get("OPS_COPILOT_CONFIG", ROOT / "config.yaml"))
    with open(cfg_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    settings = Settings.model_validate(raw)
    # Lets you switch to offline search for one run without editing config.yaml.
    if backend := os.environ.get("OPS_COPILOT_RETRIEVAL"):  # e.g. OPS_COPILOT_RETRIEVAL=local for CI or offline demos
        settings.retrieval.backend = backend  # type: ignore[assignment]
    return settings


# lru_cache means the file is read once and the result is reused, instead of re-reading it on every call.
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
