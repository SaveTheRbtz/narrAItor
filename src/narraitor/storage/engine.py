"""DuckDB-fronted Lance storage engine."""

import math
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final, Protocol, Self, cast

import duckdb

from narraitor.storage._lancedb import LanceTable, connect_lancedb
from narraitor.storage.models import (
    DocumentBacklink,
    DocumentChunk,
    IndexBuildOutcome,
    IndexBuildResult,
    IndexBuildStatus,
    IndexConfig,
    SearchHit,
    StorageConfig,
    StoredChunk,
    StoredDocument,
    chunk_link_record_model,
    chunk_record_model,
)
from narraitor.storage.stats import StorageTelemetry, StorageTelemetryProtocol

EMBEDDING_COLUMN: Final = "embedding"
SEARCH_TEXT_COLUMN: Final = "augmented_text"


class StorageError(RuntimeError):
    """Raised when storage operations fail."""


class StorageEngine:
    """Storage engine backed by Lance datasets and queried through DuckDB."""

    def __init__(
        self,
        config: StorageConfig,
        *,
        telemetry: StorageTelemetryProtocol | None = None,
    ) -> None:
        self._config = config
        self._telemetry = telemetry or StorageTelemetry()
        self._duckdb: duckdb.DuckDBPyConnection | None = None

    def __enter__(self) -> Self:
        self._duckdb = self._connect_duckdb()
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    @property
    def lance_dataset_path(self) -> Path:
        """Path to the Lance dataset used by this engine."""
        return self._config.lance_dir / f"{self._config.table_name}.lance"

    @property
    def link_table_name(self) -> str:
        """Name of the materialized chunk-link table."""
        return f"{self._config.table_name}_links"

    @property
    def link_dataset_path(self) -> Path:
        """Path to the materialized chunk-link Lance dataset."""
        return self._config.lance_dir / f"{self.link_table_name}.lance"

    def close(self) -> None:
        """Close the DuckDB connection."""
        if self._duckdb is not None:
            self._duckdb.close()
            self._duckdb = None

    def initialize(self, *, reset: bool = False) -> None:
        """Create the DuckDB database and empty Lance table if needed."""
        if reset:
            self.close()
            self._config.duckdb_path.unlink(missing_ok=True)
            if self.lance_dataset_path.exists():
                shutil.rmtree(self.lance_dataset_path)
            if self.link_dataset_path.exists():
                shutil.rmtree(self.link_dataset_path)

        self._config.duckdb_path.parent.mkdir(parents=True, exist_ok=True)
        self._config.lance_dir.mkdir(parents=True, exist_ok=True)
        self._duckdb = self._duckdb or self._connect_duckdb()

        db = connect_lancedb(self._config.lance_dir)
        if not self.lance_dataset_path.exists():
            db.create_table(
                self._config.table_name,
                schema=chunk_record_model(self._config.embedding_dimension),
                mode="overwrite",
            )
        if not self.link_dataset_path.exists():
            db.create_table(
                self.link_table_name, schema=chunk_link_record_model(), mode="overwrite"
            )

    def add_chunks(self, chunks: Sequence[StoredChunk]) -> None:
        """Append pre-embedded chunks to the Lance table."""
        if not chunks:
            return

        try:
            table = self._open_lance_table()
            table.add([chunk.to_record(self._config).model_dump() for chunk in chunks])
            link_rows = list(_chunk_link_rows(chunks))
            if link_rows:
                self._open_link_table().add(link_rows)
        except ValueError as exc:
            raise StorageError(str(exc)) from exc

    def build_indexes(self, config: IndexConfig | None = None) -> IndexBuildResult:
        """Build configured LanceDB indexes for retrieval."""
        config = config or IndexConfig()
        table = self._open_lance_table()

        vector = self._build_vector_index(table, config)
        fts = self._build_fts_index(table, config)
        backlinks = self._build_backlinks_index(self._open_link_table(), config)
        return IndexBuildResult(vector=vector, fts=fts, backlinks=backlinks)

    def get_chunk(self, document_id: str, chunk_index: int) -> DocumentChunk | None:
        """Read a stored chunk by its primary key."""
        self._validate_document_id(document_id)
        self._validate_chunk_index(chunk_index)
        relation = self._chunk_relation(document_id, chunk_index).project(_Projection.CHUNK)
        rows = self._rows(relation)
        if not rows:
            return None
        return DocumentChunk.model_validate(rows[0])

    def get_document(self, document_id: str, *, backlinks_limit: int = 10) -> StoredDocument | None:
        """Read a stored document by id."""
        self._validate_document_id(document_id)
        self._validate_backlinks_limit(backlinks_limit)
        relation = (
            self._document_relation(document_id).project(_Projection.CHUNK).order("chunk_index ASC")
        )
        chunks = [DocumentChunk.model_validate(row) for row in self._rows(relation)]
        if not chunks:
            return None

        backlinks = self._document_backlinks(document_id, backlinks_limit)
        return StoredDocument.from_chunks(chunks, backlinks=backlinks)

    def search_vector(self, vector: Sequence[float], limit: int) -> list[SearchHit]:
        """Search by embedding similarity through DuckDB's Lance extension."""
        self._validate_vector(vector)
        self._validate_limit(limit)
        relation = (
            self._vector_search_relation(vector, limit)
            .project(_Projection.VECTOR)
            .order("distance ASC")
        )
        return self._search(relation)

    def search_bm25(self, query: str, limit: int) -> list[SearchHit]:
        """Search by BM25 full-text relevance through DuckDB's Lance extension."""
        self._validate_query(query)
        self._validate_limit(limit)
        relation = (
            self._bm25_search_relation(query, limit).project(_Projection.BM25).order("score DESC")
        )
        return self._search(relation)

    def search_hybrid(
        self,
        query: str,
        vector: Sequence[float],
        limit: int,
        *,
        alpha: float = 0.5,
    ) -> list[SearchHit]:
        """Search with Lance hybrid vector + BM25 scoring through DuckDB."""
        self._validate_query(query)
        self._validate_vector(vector)
        self._validate_limit(limit)
        if not 0.0 <= alpha <= 1.0:
            raise StorageError("alpha must be between 0.0 and 1.0.")

        relation = (
            self._hybrid_search_relation(query, vector, limit, alpha)
            .project(_Projection.HYBRID)
            .order("hybrid_score DESC")
        )
        return self._search(relation)

    def _connect_duckdb(self) -> duckdb.DuckDBPyConnection:
        self._config.duckdb_path.parent.mkdir(parents=True, exist_ok=True)
        connection = duckdb.connect(self._config.duckdb_path)
        try:
            connection.execute("LOAD lance")
        except duckdb.Error:
            connection.execute("INSTALL lance")
            connection.execute("LOAD lance")
        return connection

    def _duckdb_connection(self) -> duckdb.DuckDBPyConnection:
        if self._duckdb is None:
            self._duckdb = self._connect_duckdb()
        return self._duckdb

    def _open_lance_table(self) -> LanceTable:
        if not self.lance_dataset_path.exists():
            raise StorageError("Storage is not initialized. Call initialize() first.")
        return connect_lancedb(self._config.lance_dir).open_table(self._config.table_name)

    def _open_link_table(self) -> LanceTable:
        if not self.link_dataset_path.exists():
            raise StorageError("Storage is not initialized. Call initialize() first.")
        return connect_lancedb(self._config.lance_dir).open_table(self.link_table_name)

    def _build_vector_index(self, table: LanceTable, config: IndexConfig) -> IndexBuildOutcome:
        if not config.build_vector:
            return IndexBuildOutcome(name=config.vector_index_name, status=IndexBuildStatus.SKIPPED)

        try:
            table.create_index(
                metric=str(config.vector_metric),
                num_partitions=int(config.num_partitions),
                num_sub_vectors=int(config.num_sub_vectors),
                vector_column_name=str(EMBEDDING_COLUMN),
                replace=True,
                index_type=config.vector_index_type,
                num_bits=int(config.num_bits),
                m=int(config.m),
                ef_construction=int(config.ef_construction),
                name=str(config.vector_index_name),
            )
        except RuntimeError as exc:
            return IndexBuildOutcome(
                name=config.vector_index_name,
                status=IndexBuildStatus.SKIPPED,
                message=str(exc),
            )

        return IndexBuildOutcome(name=config.vector_index_name, status=IndexBuildStatus.BUILT)

    def _build_fts_index(self, table: LanceTable, config: IndexConfig) -> IndexBuildOutcome:
        if not config.build_fts:
            return IndexBuildOutcome(name=config.fts_index_name, status=IndexBuildStatus.SKIPPED)

        table.create_fts_index(
            SEARCH_TEXT_COLUMN,
            replace=True,
            use_tantivy=False,
            with_position=bool(config.fts_with_position),
            base_tokenizer=config.fts_base_tokenizer,
            language=str(config.fts_language),
            max_token_length=config.fts_max_token_length,
            lower_case=bool(config.fts_lower_case),
            stem=bool(config.fts_stem),
            remove_stop_words=bool(config.fts_remove_stop_words),
            ascii_folding=bool(config.fts_ascii_folding),
            name=str(config.fts_index_name),
        )
        return IndexBuildOutcome(name=config.fts_index_name, status=IndexBuildStatus.BUILT)

    def _build_backlinks_index(self, table: LanceTable, config: IndexConfig) -> IndexBuildOutcome:
        if not config.build_backlinks:
            return IndexBuildOutcome(
                name=config.backlinks_index_name,
                status=IndexBuildStatus.SKIPPED,
            )

        table.create_scalar_index(
            "target_document_id",
            replace=True,
            index_type=config.backlinks_index_type,
            name=config.backlinks_index_name,
        )
        return IndexBuildOutcome(name=config.backlinks_index_name, status=IndexBuildStatus.BUILT)

    def _vector_search_relation(
        self, vector: Sequence[float], limit: int
    ) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"""
            FROM lance_vector_search(
                {self._dataset_sql_literal()}, '{EMBEDDING_COLUMN}',
                {self._vector_literal(vector)}, k = ?
            )
            """,
            params=[limit],
        )

    def _bm25_search_relation(self, query: str, limit: int) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"FROM lance_fts({self._dataset_sql_literal()}, '{SEARCH_TEXT_COLUMN}', ?, k = ?)",
            params=[query, limit],
        )

    def _hybrid_search_relation(
        self,
        query: str,
        vector: Sequence[float],
        limit: int,
        alpha: float,
    ) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"""
            FROM lance_hybrid_search(
                {self._dataset_sql_literal()}, '{EMBEDDING_COLUMN}',
                {self._vector_literal(vector)}, '{SEARCH_TEXT_COLUMN}', ?,
                k = ?, alpha = ?
            )
            """,
            params=[query, limit, alpha],
        )

    def _document_relation(self, document_id: str) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"FROM {self._dataset_sql_literal()} WHERE document_id = ?",
            params=[document_id],
        )

    def _chunk_relation(self, document_id: str, chunk_index: int) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"""
            FROM {self._dataset_sql_literal()}
            WHERE document_id = ? AND chunk_index = ?
            LIMIT 1
            """,
            params=[document_id, chunk_index],
        )

    def _backlinks_relation(self, document_id: str, limit: int) -> duckdb.DuckDBPyRelation:
        return self._duckdb_connection().sql(
            f"""
            WITH ranked_sources AS (
                SELECT
                    source_document_id,
                    count(*) AS backlink_count,
                    min(source_chunk_index) AS representative_chunk_index
                FROM {self._link_dataset_sql_literal()}
                WHERE target_document_id = ?
                GROUP BY source_document_id
                ORDER BY backlink_count DESC, source_document_id ASC
                LIMIT ?
            )
            FROM ranked_sources AS links
            JOIN {self._dataset_sql_literal()} AS chunks
              ON links.source_document_id = chunks.document_id
             AND links.representative_chunk_index = chunks.chunk_index
            ORDER BY links.backlink_count DESC, chunks.document_id ASC
            """,
            params=[document_id, limit],
        )

    def _document_backlinks(self, document_id: str, limit: int) -> list[DocumentBacklink]:
        if limit == 0:
            return []

        with self._telemetry.document_backlinks(
            document_id_length=len(document_id),
            backlinks_limit=limit,
        ) as observation:
            backlinks = [
                DocumentBacklink.model_validate(row)
                for row in self._rows(
                    self._backlinks_relation(document_id, limit).project(_Projection.BACKLINK)
                )
            ]
            observation.backlinks_found(len(backlinks))
        return backlinks

    def _search(self, relation: duckdb.DuckDBPyRelation) -> list[SearchHit]:
        return [SearchHit.model_validate(row) for row in self._rows(relation)]

    def _rows(self, relation: duckdb.DuckDBPyRelation) -> list[Mapping[str, object]]:
        return cast(_ArrowRelation, relation).to_arrow_table().to_pylist()

    def _dataset_sql_literal(self) -> str:
        path = self.lance_dataset_path.as_posix()
        return _sql_string(path)

    def _link_dataset_sql_literal(self) -> str:
        path = self.link_dataset_path.as_posix()
        return _sql_string(path)

    def _vector_literal(self, vector: Sequence[float]) -> str:
        values = ", ".join(str(float(value)) for value in vector)
        return f"[{values}]::FLOAT[{self._config.embedding_dimension}]"

    def _validate_vector(self, vector: Sequence[float]) -> None:
        if len(vector) != self._config.embedding_dimension:
            raise StorageError(
                f"Vector dimension {len(vector)} does not match {self._config.embedding_dimension}."
            )
        if not all(math.isfinite(value) for value in vector):
            raise StorageError("Vector values must be finite.")

    @staticmethod
    def _validate_limit(limit: int) -> None:
        if limit < 1:
            raise StorageError("limit must be greater than zero.")

    @staticmethod
    def _validate_backlinks_limit(limit: int) -> None:
        if limit < 0:
            raise StorageError("backlinks_limit must not be negative.")

    @staticmethod
    def _validate_query(query: str) -> None:
        if query.strip() == "":
            raise StorageError("query must not be empty.")

    @staticmethod
    def _validate_document_id(document_id: str) -> None:
        if document_id.strip() == "":
            raise StorageError("document_id must not be empty.")

    @staticmethod
    def _validate_chunk_index(chunk_index: int) -> None:
        if chunk_index < 0:
            raise StorageError("chunk_index must not be negative.")


def _sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _chunk_link_rows(chunks: Sequence[StoredChunk]) -> Sequence[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for chunk in chunks:
        seen_links: set[str] = set()
        for target_document_id in chunk.links:
            if target_document_id in seen_links:
                continue
            seen_links.add(target_document_id)
            rows.append(
                {
                    "target_document_id": target_document_id,
                    "source_document_id": chunk.document_id,
                    "source_chunk_index": chunk.chunk_index,
                }
            )
    return rows


class _ArrowRows(Protocol):
    def to_pylist(self) -> list[Mapping[str, object]]: ...


class _ArrowRelation(Protocol):
    def to_arrow_table(self) -> _ArrowRows: ...


class _Projection:
    CHUNK: Final = "document_id, chunk_index, source, source_uri, title, section_path, text, links"
    BACKLINK: Final = "document_id, chunk_index, section_path"
    SEARCH_CHUNK: Final = f"{CHUNK}, augmented_text"
    VECTOR: Final = (
        f"{SEARCH_CHUNK}, _distance AS distance, "
        "NULL::DOUBLE AS score, NULL::DOUBLE AS hybrid_score"
    )
    BM25: Final = (
        f"{SEARCH_CHUNK}, NULL::DOUBLE AS distance, _score AS score, NULL::DOUBLE AS hybrid_score"
    )
    HYBRID: Final = (
        f"{SEARCH_CHUNK}, _distance AS distance, _score AS score, _hybrid_score AS hybrid_score"
    )
