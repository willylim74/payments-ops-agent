"""Load and validate config.yaml. Every tunable in the project comes from here."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]


class Models(BaseModel):
    agent: str
    guard: str
    judge: str


class AgentCfg(BaseModel):
    effort: Literal["low", "medium", "high", "xhigh", "max"] = "medium"
    max_tokens: int = 8000
    max_tool_rounds: int = Field(5, ge=1, le=10)
    refusal_fallback: bool = True
    prompt_cache: bool = True
    system_prompt_path: str = "prompts/system.md"


class GuardCfg(BaseModel):
    enabled: bool = True
    effort: Literal["low", "medium", "high"] = "low"
    max_tokens: int = 1000


class DataCfg(BaseModel):
    db_path: str
    docs_dir: str
    mas_dir: str
    as_of_date: str
    seed: int = 42
    n_customers: int = 400
    n_transactions: int = 2000
    max_rows_returned: int = 25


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


class Settings(BaseModel):
    models: Models
    agent: AgentCfg
    guard: GuardCfg
    data: DataCfg
    retrieval: RetrievalCfg
    prices: dict[str, Price]
    logging: LoggingCfg = LoggingCfg()
    eval: EvalCfg = EvalCfg()

    def path(self, rel: str) -> Path:
        """Resolve a config path relative to the repo root."""
        p = Path(rel)
        return p if p.is_absolute() else ROOT / p


def load_settings(path: str | Path | None = None) -> Settings:
    load_dotenv(ROOT / ".env")
    cfg_path = Path(path or os.environ.get("OPS_COPILOT_CONFIG", ROOT / "config.yaml"))
    with open(cfg_path, encoding="utf-8") as f:
        raw = yaml.safe_load(f)
    settings = Settings.model_validate(raw)
    if backend := os.environ.get("OPS_COPILOT_RETRIEVAL"):  # e.g. OPS_COPILOT_RETRIEVAL=local for CI or offline demos
        settings.retrieval.backend = backend  # type: ignore[assignment]
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
