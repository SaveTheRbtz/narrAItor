"""Embedding and reranking primitives."""

from narraitor.retrieval.errors import RetrievalError
from narraitor.retrieval.ingest import EmbeddingIngestor
from narraitor.retrieval.models import (
    DEFAULT_QWEN_DEVICE,
    DEFAULT_QWEN_EMBEDDING_MODEL,
    DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    DEFAULT_QWEN_QUERY_INSTRUCTION,
    DEFAULT_QWEN_RERANKER_MODEL,
    QWEN_EMBEDDING_DIMENSION,
    ChunkDraft,
    EmbeddingConfig,
    RerankCandidate,
    RerankerConfig,
    RerankResult,
)
from narraitor.retrieval.pipeline import RetrievalConfig, RetrievalHit, RetrievalPipeline
from narraitor.retrieval.protocols import ChunkEmbeddingService, TextEmbedder, TextReranker
from narraitor.retrieval.qwen import QwenReranker, QwenTextEmbedder

__all__ = [
    "DEFAULT_QWEN_DEVICE",
    "DEFAULT_QWEN_EMBEDDING_MODEL",
    "DEFAULT_QWEN_MAX_SEQUENCE_LENGTH",
    "DEFAULT_QWEN_QUERY_INSTRUCTION",
    "DEFAULT_QWEN_RERANKER_MODEL",
    "QWEN_EMBEDDING_DIMENSION",
    "ChunkDraft",
    "ChunkEmbeddingService",
    "EmbeddingConfig",
    "EmbeddingIngestor",
    "QwenReranker",
    "QwenTextEmbedder",
    "RerankCandidate",
    "RerankResult",
    "RerankerConfig",
    "RetrievalConfig",
    "RetrievalError",
    "RetrievalHit",
    "RetrievalPipeline",
    "TextEmbedder",
    "TextReranker",
]
