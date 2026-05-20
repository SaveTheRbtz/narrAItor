"""Public retrieval model protocols."""

from collections.abc import Sequence
from typing import Protocol

from narraitor.retrieval.models import ChunkDraft, RerankCandidate, RerankResult
from narraitor.storage import StoredChunk


class TextEmbedder(Protocol):
    """Dense embedding boundary for query and document text."""

    @property
    def dimension(self) -> int:
        """Embedding vector dimension."""
        ...

    def embed_query(self, query: str) -> list[float]:
        """Embed one retrieval query."""
        ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed document/passages without query instruction prompting."""
        ...


class TextReranker(Protocol):
    """Reranking boundary for query/candidate scoring."""

    def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
    ) -> list[RerankResult]:
        """Score and order candidates by relevance to a query."""
        ...


class ChunkEmbeddingService(Protocol):
    """Converts unembedded chunks into storage-ready chunks."""

    def embed_chunks(self, drafts: Sequence[ChunkDraft]) -> list[StoredChunk]:
        """Embed chunk drafts and preserve their metadata."""
        ...
