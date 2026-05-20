"""Typed TOML configuration and secret env-file loading for the narrator agent."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal, Self

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt, model_validator

from narraitor.retrieval import (
    DEFAULT_QWEN_DEVICE,
    DEFAULT_QWEN_EMBEDDING_MODEL,
    DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    DEFAULT_QWEN_RERANKER_MODEL,
    QWEN_EMBEDDING_DIMENSION,
)
from narraitor.voiceover import VoiceOverConfig

type ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh"]

DEFAULT_AGENT_CONFIG_PATH = Path("config/agent.toml")
SECRET_ENV_FILES = (".env", ".env.local")
DEFAULT_CONTEXT_MAX_SERIALIZED_CHARS = 120_000
DEFAULT_CONTEXT_TAIL_TURNS = 100
DEFAULT_AGENT_MAX_TURNS = 8
DEFAULT_RAG_QUERY_SELECTOR_MAX_TURNS = 1


class AgentContextCompactionConfig(BaseModel):
    """Canonical context compaction configuration for long agent sessions."""

    model_config = ConfigDict(frozen=True)

    max_serialized_chars: PositiveInt = DEFAULT_CONTEXT_MAX_SERIALIZED_CHARS
    tail_turns: PositiveInt = DEFAULT_CONTEXT_TAIL_TURNS


class AgentContextConfig(BaseModel):
    """Persistent agent context configuration."""

    model_config = ConfigDict(frozen=True)

    compaction: AgentContextCompactionConfig = Field(default_factory=AgentContextCompactionConfig)


class AgentRagQuerySelectorConfig(BaseModel):
    """Scratch-only model turn used to choose the RAG prefetch query."""

    model_config = ConfigDict(frozen=True)

    reasoning_effort: ReasoningEffort = "low"
    max_turns: PositiveInt = DEFAULT_RAG_QUERY_SELECTOR_MAX_TURNS


class AgentRuntimeConfig(BaseModel):
    """OpenAI agent runtime configuration."""

    model_config = ConfigDict(frozen=True)

    model: str = Field(default="gpt-5.5", min_length=1)
    reasoning_effort: ReasoningEffort = "medium"
    max_turns: PositiveInt = DEFAULT_AGENT_MAX_TURNS
    context: AgentContextConfig = Field(default_factory=AgentContextConfig)
    rag_query_selector: AgentRagQuerySelectorConfig = Field(
        default_factory=AgentRagQuerySelectorConfig
    )


class AgentStorageConfig(BaseModel):
    """Persistent retrieval storage configuration."""

    model_config = ConfigDict(frozen=True)

    duckdb_path: Path = Path("data/indexes/narraitor.duckdb")
    lance_dir: Path = Path("data/indexes/lance")
    table_name: str = Field(default="chunks", min_length=1)
    embedding_dimension: PositiveInt = QWEN_EMBEDDING_DIMENSION


class AgentQwenConfig(BaseModel):
    """Qwen embedding and reranking model configuration."""

    model_config = ConfigDict(frozen=True)

    embedding_model: str = Field(default=DEFAULT_QWEN_EMBEDDING_MODEL, min_length=1)
    reranker_model: str = Field(default=DEFAULT_QWEN_RERANKER_MODEL, min_length=1)
    device: str = Field(default=DEFAULT_QWEN_DEVICE, min_length=1)
    max_sequence_length: PositiveInt = DEFAULT_QWEN_MAX_SEQUENCE_LENGTH
    batch_size: PositiveInt = 16


class AgentRetrievalToolConfig(BaseModel):
    """Agent-facing RAG tool limits."""

    model_config = ConfigDict(frozen=True)

    candidate_limit: PositiveInt = 100
    return_limit: PositiveInt = 5
    alpha: float = Field(default=0.5, ge=0.0, le=1.0)
    backlinks_limit: NonNegativeInt = 10
    text_limit: PositiveInt = 6000

    @model_validator(mode="after")
    def validate_limits(self) -> Self:
        """The final tool hit count cannot exceed the candidate fanout."""
        if self.return_limit > self.candidate_limit:
            raise ValueError("return_limit must be less than or equal to candidate_limit.")
        return self


class AgentConfig(BaseModel):
    """Complete narrator service configuration."""

    model_config = ConfigDict(frozen=True)

    agent: AgentRuntimeConfig = Field(default_factory=AgentRuntimeConfig)
    storage: AgentStorageConfig = Field(default_factory=AgentStorageConfig)
    qwen: AgentQwenConfig = Field(default_factory=AgentQwenConfig)
    retrieval: AgentRetrievalToolConfig = Field(default_factory=AgentRetrievalToolConfig)
    voiceover: VoiceOverConfig = Field(default_factory=VoiceOverConfig)


def load_secret_env_files(root: Path | None = None) -> None:
    """Load local secret env files without overriding already-exported shell variables."""
    base = root or Path.cwd()
    for file_name in SECRET_ENV_FILES:
        load_dotenv(base / file_name, override=False)


def load_agent_config(
    config_path: Path | None = None,
    *,
    secrets_root: Path | None = None,
) -> AgentConfig:
    """Load typed non-secret configuration from TOML and secrets from env files."""
    load_secret_env_files(secrets_root)
    path = config_path or DEFAULT_AGENT_CONFIG_PATH
    if not path.exists():
        return AgentConfig()
    return AgentConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
