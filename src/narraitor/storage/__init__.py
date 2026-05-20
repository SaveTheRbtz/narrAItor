"""Storage engine for narrAItor retrieval data."""

from narraitor.storage.engine import StorageEngine, StorageError
from narraitor.storage.models import (
    DocumentBacklink,
    DocumentChunk,
    FetchMode,
    IndexBuildOutcome,
    IndexBuildResult,
    IndexBuildStatus,
    IndexConfig,
    SearchHit,
    StorageConfig,
    StoredChunk,
    StoredDocument,
)
from narraitor.storage.protocols import ReadOnlyStorage, ReadWriteStorage

__all__ = [
    "DocumentBacklink",
    "DocumentChunk",
    "FetchMode",
    "IndexBuildOutcome",
    "IndexBuildResult",
    "IndexBuildStatus",
    "IndexConfig",
    "ReadOnlyStorage",
    "ReadWriteStorage",
    "SearchHit",
    "StorageConfig",
    "StorageEngine",
    "StorageError",
    "StoredChunk",
    "StoredDocument",
]
