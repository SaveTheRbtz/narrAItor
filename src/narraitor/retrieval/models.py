"""Typed models for embedding and reranking."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    field_validator,
)

QWEN_EMBEDDING_DIMENSION = 1024
DEFAULT_QWEN_EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
DEFAULT_QWEN_RERANKER_MODEL = "Qwen/Qwen3-Reranker-0.6B"
DEFAULT_QWEN_DEVICE = "cuda"
DEFAULT_QWEN_MAX_SEQUENCE_LENGTH = 3072
DEFAULT_QWEN_QUERY_INSTRUCTION = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
)

type NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
type PayloadValue = str | int | float | bool | None
type CandidatePayload = dict[str, PayloadValue]
type ScoreMode = Literal["probability"]


class EmbeddingConfig(BaseModel):
    """Configuration for dense text embedding."""

    model_config = ConfigDict(frozen=True)

    model_name_or_path: NonEmptyStr = DEFAULT_QWEN_EMBEDDING_MODEL
    dimension: Literal[1024] = 1024
    batch_size: PositiveInt = 16
    device: NonEmptyStr = DEFAULT_QWEN_DEVICE
    max_sequence_length: PositiveInt = DEFAULT_QWEN_MAX_SEQUENCE_LENGTH
    query_instruction: NonEmptyStr = DEFAULT_QWEN_QUERY_INSTRUCTION

    @field_validator("model_name_or_path", mode="before")
    @classmethod
    def normalize_model_path(cls, value: object) -> object:
        """Accept local Path values while storing the model reference as a string."""
        return str(value) if isinstance(value, Path) else value


class RerankerConfig(BaseModel):
    """Configuration for cross-encoder reranking."""

    model_config = ConfigDict(frozen=True)

    model_name_or_path: NonEmptyStr = DEFAULT_QWEN_RERANKER_MODEL
    batch_size: PositiveInt = 16
    device: NonEmptyStr = DEFAULT_QWEN_DEVICE
    score_mode: ScoreMode = "probability"

    @field_validator("model_name_or_path", mode="before")
    @classmethod
    def normalize_model_path(cls, value: object) -> object:
        """Accept local Path values while storing the model reference as a string."""
        return str(value) if isinstance(value, Path) else value


class ChunkDraft(BaseModel):
    """A text chunk before embedding."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    chunk_index: NonNegativeInt = 0
    source: NonEmptyStr
    source_uri: str = ""
    title: str = ""
    section_path: list[str] = Field(default_factory=list)
    text: NonEmptyStr
    augmented_text: NonEmptyStr
    links: list[str] = Field(default_factory=list)


class RerankCandidate(BaseModel):
    """A candidate passage to score against a query."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    chunk_index: NonNegativeInt
    text: NonEmptyStr
    payload: CandidatePayload = Field(default_factory=dict)


class RerankResult(BaseModel):
    """A reranked candidate with probability-style relevance score."""

    model_config = ConfigDict(frozen=True)

    candidate: RerankCandidate
    relevance_probability: float = Field(ge=0.0, le=1.0)
