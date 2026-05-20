"""Typed models for the narrAItor storage engine."""
# pyright: reportMissingTypeStubs=false
# pyright: reportUnnecessaryCast=false

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Annotated, Literal, Self, cast

from lancedb.pydantic import LanceModel, Vector
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
    create_model,
)

type NonEmptyStr = Annotated[str, StringConstraints(min_length=1)]
type DistanceMetric = Literal["l2", "cosine", "dot"]
type VectorIndexType = Literal["IVF_HNSW_PQ"]
type ScalarIndexType = Literal["BTREE", "BITMAP", "LABEL_LIST"]
type TokenizerType = Literal["simple", "raw", "whitespace"]


class FetchMode(StrEnum):
    """Retrieval mode supported by the storage engine."""

    VECTOR = "vector"
    BM25 = "bm25"
    HYBRID = "hybrid"


class IndexBuildStatus(StrEnum):
    """Outcome for an index build step."""

    BUILT = "built"
    SKIPPED = "skipped"


class StorageConfig(BaseModel):
    """Storage locations and embedding metadata."""

    model_config = ConfigDict(frozen=True)

    duckdb_path: Path = Path("data/indexes/narraitor.duckdb")
    lance_dir: Path = Path("data/indexes/lance")
    table_name: NonEmptyStr = "chunks"
    embedding_dimension: PositiveInt


class StoredChunk(BaseModel):
    """A pre-embedded text chunk ready for retrieval storage."""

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
    embedding: list[float] = Field(min_length=1)

    def to_record(self, config: StorageConfig) -> LanceModel:
        """Convert this chunk to the LanceDB record model for the configured embedding size."""
        if len(self.embedding) != config.embedding_dimension:
            raise ValueError(
                f"Chunk {self.document_id!r}[{self.chunk_index}] has embedding dimension "
                f"{len(self.embedding)}, "
                f"expected {config.embedding_dimension}."
            )

        record_model = chunk_record_model(config.embedding_dimension)
        return record_model.model_validate(self.model_dump(mode="json"))


class DocumentChunk(BaseModel):
    """A chunk returned as part of a deterministic document read."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    chunk_index: NonNegativeInt
    source: NonEmptyStr
    source_uri: str
    title: str
    section_path: list[str]
    text: NonEmptyStr
    links: list[str] = Field(default_factory=list)


class DocumentBacklink(BaseModel):
    """Compact reverse-link context for a document read."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    chunk_index: NonNegativeInt
    section_path: list[str]


class StoredDocument(BaseModel):
    """A document reconstructed from stored chunks."""

    model_config = ConfigDict(frozen=True)

    document_id: NonEmptyStr
    source: NonEmptyStr
    source_uri: str
    title: str
    text: NonEmptyStr
    links: list[str] = Field(default_factory=list)
    backlinks: list[DocumentBacklink] = Field(default_factory=list[DocumentBacklink])
    chunks: list[DocumentChunk] = Field(min_length=1)

    @classmethod
    def from_chunks(
        cls,
        chunks: Sequence[DocumentChunk],
        backlinks: Sequence[DocumentBacklink] = (),
    ) -> Self:
        """Build a document read model from chunks already sorted in document order."""
        if not chunks:
            raise ValueError("Cannot build a document without chunks.")

        first_chunk = chunks[0]
        chunk_list = list(chunks)
        return cls(
            document_id=first_chunk.document_id,
            source=first_chunk.source,
            source_uri=first_chunk.source_uri,
            title=first_chunk.title,
            text="\n\n".join(chunk.text for chunk in chunk_list),
            links=_dedupe_links(link for chunk in chunk_list for link in chunk.links),
            backlinks=list(backlinks),
            chunks=chunk_list,
        )


class SearchHit(DocumentChunk):
    """A search result returned by vector, BM25, or hybrid retrieval."""

    augmented_text: NonEmptyStr
    distance: float | None = None
    score: float | None = None
    hybrid_score: float | None = None


class IndexConfig(BaseModel):
    """Index build configuration for LanceDB-managed indexes."""

    model_config = ConfigDict(frozen=True)

    build_vector: bool = True
    build_fts: bool = True
    build_backlinks: bool = True
    vector_index_type: VectorIndexType = "IVF_HNSW_PQ"
    vector_index_name: NonEmptyStr = "embedding_ivf_hnsw_pq_idx"
    vector_metric: DistanceMetric = "cosine"
    num_partitions: PositiveInt = 1
    num_sub_vectors: PositiveInt = 1
    num_bits: PositiveInt = 8
    m: PositiveInt = 20
    ef_construction: PositiveInt = 300
    fts_index_name: NonEmptyStr = "text_bm25_idx"
    fts_with_position: bool = False
    fts_base_tokenizer: TokenizerType = "simple"
    fts_language: NonEmptyStr = "English"
    fts_max_token_length: PositiveInt | None = 40
    fts_lower_case: bool = True
    fts_stem: bool = True
    fts_remove_stop_words: bool = True
    fts_ascii_folding: bool = True
    backlinks_index_name: NonEmptyStr = "chunk_links_target_document_id_idx"
    backlinks_index_type: ScalarIndexType = "BTREE"


@dataclass(frozen=True, slots=True)
class IndexBuildOutcome:
    """Outcome of one index build operation."""

    name: str
    status: IndexBuildStatus
    message: str | None = None


@dataclass(frozen=True, slots=True)
class IndexBuildResult:
    """Index build outcomes for the storage table."""

    vector: IndexBuildOutcome
    fts: IndexBuildOutcome
    backlinks: IndexBuildOutcome


@cache
def chunk_record_model(embedding_dimension: int) -> type[LanceModel]:
    """Return the LanceDB schema model for a concrete embedding dimension."""
    return cast(
        type[LanceModel],
        create_model(
            f"ChunkRecord{embedding_dimension}",
            __base__=LanceModel,
            document_id=(str, ...),
            chunk_index=(int, ...),
            source=(str, ...),
            source_uri=(str, ...),
            title=(str, ...),
            section_path=(list[str], ...),
            text=(str, ...),
            augmented_text=(str, ...),
            links=(list[str], ...),
            embedding=(Vector(embedding_dimension), ...),
        ),
    )


@cache
def chunk_link_record_model() -> type[LanceModel]:
    """Return the LanceDB schema model for materialized chunk links."""
    return cast(
        type[LanceModel],
        create_model(
            "ChunkLinkRecord",
            __base__=LanceModel,
            target_document_id=(str, ...),
            source_document_id=(str, ...),
            source_chunk_index=(int, ...),
        ),
    )


def _dedupe_links(links: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for link in links:
        if link in seen:
            continue
        seen.add(link)
        deduped.append(link)
    return deduped
