"""Public storage protocols for dependency boundaries."""

from collections.abc import Sequence
from typing import Protocol

from narraitor.storage.models import (
    DocumentChunk,
    IndexBuildResult,
    IndexConfig,
    SearchHit,
    StoredChunk,
    StoredDocument,
)


class ReadOnlyStorage(Protocol):
    """Retrieval-only storage boundary for runtime narrator code."""

    def search_vector(self, vector: Sequence[float], limit: int) -> list[SearchHit]:
        """Search by embedding similarity."""
        ...

    def get_chunk(self, document_id: str, chunk_index: int) -> DocumentChunk | None:
        """Read a stored chunk by its primary key."""
        ...

    def get_document(self, document_id: str, *, backlinks_limit: int = 10) -> StoredDocument | None:
        """Read a stored document by id."""
        ...

    def search_bm25(self, query: str, limit: int) -> list[SearchHit]:
        """Search by full-text relevance."""
        ...

    def search_hybrid(
        self,
        query: str,
        vector: Sequence[float],
        limit: int,
        *,
        alpha: float = 0.5,
    ) -> list[SearchHit]:
        """Search with combined vector and full-text scoring."""
        ...


class ReadWriteStorage(ReadOnlyStorage, Protocol):
    """Full storage boundary for ingestion and index maintenance code."""

    def initialize(self, *, reset: bool = False) -> None:
        """Initialize persistent storage."""
        ...

    def add_chunks(self, chunks: Sequence[StoredChunk]) -> None:
        """Append pre-embedded chunks."""
        ...

    def build_indexes(self, config: IndexConfig | None = None) -> IndexBuildResult:
        """Build retrieval indexes."""
        ...
