"""UESP build-rag orchestration."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Container, Mapping, Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from narraitor.instrumentation import attributes
from narraitor.retrieval import (
    DEFAULT_QWEN_DEVICE,
    DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    QWEN_EMBEDDING_DIMENSION,
    ChunkDraft,
    EmbeddingConfig,
    EmbeddingIngestor,
    QwenTextEmbedder,
)
from narraitor.storage import IndexBuildResult, StorageConfig, StorageEngine
from narraitor.uesp.chunk import chunk_page
from narraitor.uesp.dump import content_namespaces, iter_pages, read_namespaces
from narraitor.uesp.models import ChunkingConfig, UespChunkReport, UespNamespace, UespParseReport
from narraitor.uesp.pages import uesp_document_id
from narraitor.uesp.parse import article_symbol_count, parse_page
from narraitor.uesp.stats import UespBuildTelemetry

DEFAULT_DUMP_PATH = Path("data/raw/uesp/uespwiki-2026-05-03-current.xml.bz2")
DEFAULT_DUCKDB_PATH = Path("data/indexes/narraitor.duckdb")
DEFAULT_LANCE_DIR = Path("data/indexes/lance")
DEFAULT_INSERT_BATCH_SIZE = 1024
DEFAULT_MODEL_BATCH_SIZE = 48
DEFAULT_MIN_ARTICLE_CHARS = 256

type ProgressCallback = Callable[[int], None]


class BuildRagResult(BaseModel):
    """Summary of a full UESP RAG build."""

    model_config = ConfigDict(frozen=True)

    parse: UespParseReport
    chunk: UespChunkReport
    chunks_inserted: int
    index: IndexBuildResult


def build_rag(  # noqa: PLR0913
    *,
    dump_path: Path = DEFAULT_DUMP_PATH,
    duckdb_path: Path = DEFAULT_DUCKDB_PATH,
    lance_dir: Path = DEFAULT_LANCE_DIR,
    limit: int | None = None,
    embedding_model: str | None = None,
    device: str = DEFAULT_QWEN_DEVICE,
    max_sequence_length: int = DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    insert_batch_size: int = DEFAULT_INSERT_BATCH_SIZE,
    model_batch_size: int = DEFAULT_MODEL_BATCH_SIZE,
    min_article_chars: int = DEFAULT_MIN_ARTICLE_CHARS,
    excluded_namespaces: Sequence[str] = (),
    chunking: ChunkingConfig | None = None,
    reset: bool = False,
    progress: ProgressCallback | None = None,
    backlink_progress: ProgressCallback | None = None,
    telemetry: UespBuildTelemetry | None = None,
) -> BuildRagResult:
    """Parse, chunk, embed, insert, and index the UESP corpus without intermediate files."""
    if insert_batch_size < 1:
        raise ValueError("insert_batch_size must be greater than zero.")
    if model_batch_size < 1:
        raise ValueError("model_batch_size must be greater than zero.")
    if max_sequence_length < 1:
        raise ValueError("max_sequence_length must be greater than zero.")
    if min_article_chars < 0:
        raise ValueError("min_article_chars must not be negative.")

    telemetry = telemetry or UespBuildTelemetry(
        build_attributes=attributes(
            {
                "dump_path": str(dump_path),
                "duckdb_path": str(duckdb_path),
                "lance_dir": str(lance_dir),
                "limit": limit if limit is not None else "none",
                "embedding_model": embedding_model or EmbeddingConfig().model_name_or_path,
                "device": device,
                "max_sequence_length": max_sequence_length,
                "insert_batch_size": insert_batch_size,
                "model_batch_size": model_batch_size,
                "min_article_chars": min_article_chars,
                "excluded_namespaces": ", ".join(excluded_namespaces),
            }
        )
    )
    with telemetry.build() as observation:
        result = _build_rag(
            dump_path=dump_path,
            duckdb_path=duckdb_path,
            lance_dir=lance_dir,
            limit=limit,
            embedding_model=embedding_model,
            device=device,
            max_sequence_length=max_sequence_length,
            insert_batch_size=insert_batch_size,
            model_batch_size=model_batch_size,
            min_article_chars=min_article_chars,
            excluded_namespaces=excluded_namespaces,
            chunking=chunking,
            reset=reset,
            progress=progress,
            backlink_progress=backlink_progress,
            telemetry=telemetry,
        )
        observation.build_result(
            pages_parsed=result.parse.pages_parsed,
            chunks_produced=result.chunk.chunks_written,
            chunks_inserted=result.chunks_inserted,
        )
    return result


def _build_rag(  # noqa: PLR0913, PLR0915
    *,
    dump_path: Path,
    duckdb_path: Path,
    lance_dir: Path,
    limit: int | None,
    embedding_model: str | None,
    device: str,
    max_sequence_length: int,
    insert_batch_size: int,
    model_batch_size: int,
    min_article_chars: int,
    excluded_namespaces: Sequence[str],
    chunking: ChunkingConfig | None,
    reset: bool,
    progress: ProgressCallback | None,
    backlink_progress: ProgressCallback | None,
    telemetry: UespBuildTelemetry,
) -> BuildRagResult:
    """Run the UESP RAG build after public argument validation and instrumentation setup."""
    namespaces = read_namespaces(dump_path)
    allowed_namespaces = content_namespaces(
        namespaces,
        excluded_namespaces=excluded_namespaces,
    )
    chunking = chunking or ChunkingConfig()
    backlink_map = _build_backlink_map(
        dump_path=dump_path,
        namespaces=namespaces,
        allowed_namespaces=allowed_namespaces,
        min_article_chars=min_article_chars,
        progress=backlink_progress,
    )
    embedder = QwenTextEmbedder(
        EmbeddingConfig(
            model_name_or_path=embedding_model or EmbeddingConfig().model_name_or_path,
            batch_size=model_batch_size,
            device=device,
            max_sequence_length=max_sequence_length,
        )
    )
    ingestor = EmbeddingIngestor(embedder)
    storage_config = StorageConfig(
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        embedding_dimension=QWEN_EMBEDDING_DIMENSION,
    )
    storage_had_existing_chunks = _lance_dataset_path(storage_config).exists() and not reset

    pages_seen = 0
    pages_parsed = 0
    redirects_seen = 0
    skipped_namespace_pages = 0
    small_pages_skipped = 0
    empty_pages = 0
    pages_skipped_existing = 0
    pages_chunked = 0
    chunks_seen = 0
    chunks_skipped_existing = 0
    chunks_inserted = 0
    pending_chunks: list[ChunkDraft] = []

    with StorageEngine(storage_config) as engine:
        engine.initialize(reset=reset)
        for raw_page in iter_pages(dump_path):
            pages_seen += 1
            namespace = namespaces.get(raw_page.namespace_id)
            if raw_page.namespace_id not in allowed_namespaces or namespace is None:
                skipped_namespace_pages += 1
                continue
            if raw_page.redirect_target:
                redirects_seen += 1
                continue

            document_id = uesp_document_id(raw_page.title)
            if storage_had_existing_chunks and engine.get_chunk(document_id, 0) is not None:
                pages_skipped_existing += 1
                _advance_progress(progress)
                continue

            parsed_page = parse_page(raw_page, namespace)
            if article_symbol_count(parsed_page) < min_article_chars:
                small_pages_skipped += 1
                _advance_progress(progress)
                continue

            pages_parsed += 1
            chunks = chunk_page(
                parsed_page,
                chunking,
                backlinks=backlink_map.get(parsed_page.document_id, []),
            )
            if not chunks:
                empty_pages += 1
            else:
                new_chunks = (
                    _skip_existing_chunks(chunks, engine=engine)
                    if storage_had_existing_chunks
                    else chunks
                )
                chunks_skipped_existing += len(chunks) - len(new_chunks)
                if new_chunks:
                    pages_chunked += 1
                    chunks_seen += len(new_chunks)
                    pending_chunks.extend(new_chunks)
                else:
                    pages_skipped_existing += 1

            _advance_progress(progress)
            if limit is not None and pages_parsed >= limit:
                break

            chunks_inserted += _flush_ready_batches(
                pending_chunks,
                batch_size=insert_batch_size,
                ingestor=ingestor,
                engine=engine,
                telemetry=telemetry,
            )

        chunks_inserted += _flush_all(
            pending_chunks,
            ingestor=ingestor,
            engine=engine,
            telemetry=telemetry,
        )
        with telemetry.build_indexes() as observation:
            index_result = engine.build_indexes()
            observation.index_result(
                vector_status=index_result.vector.status,
                fts_status=index_result.fts.status,
                backlinks_status=index_result.backlinks.status,
            )

    return BuildRagResult(
        parse=UespParseReport(
            dump_path=dump_path,
            namespace_count=len(namespaces),
            pages_seen=pages_seen,
            pages_parsed=pages_parsed,
            pages_skipped_existing=pages_skipped_existing,
            redirects_seen=redirects_seen,
            skipped_namespace_pages=skipped_namespace_pages,
            small_pages_skipped=small_pages_skipped,
            empty_pages=empty_pages,
        ),
        chunk=UespChunkReport(
            pages_seen=pages_parsed,
            pages_chunked=pages_chunked,
            chunks_written=chunks_seen,
            chunks_skipped_existing=chunks_skipped_existing,
            empty_pages=empty_pages,
        ),
        chunks_inserted=chunks_inserted,
        index=index_result,
    )


def _lance_dataset_path(config: StorageConfig) -> Path:
    return config.lance_dir / f"{config.table_name}.lance"


def _build_backlink_map(
    *,
    dump_path: Path,
    namespaces: Mapping[int, UespNamespace],
    allowed_namespaces: Container[int],
    min_article_chars: int,
    progress: ProgressCallback | None = None,
) -> dict[str, list[str]]:
    backlink_counts: defaultdict[str, Counter[str]] = defaultdict(Counter)
    for raw_page in iter_pages(dump_path):
        namespace = namespaces.get(raw_page.namespace_id)
        if raw_page.namespace_id not in allowed_namespaces or namespace is None:
            continue
        if raw_page.redirect_target:
            continue

        _advance_progress(progress)
        parsed_page = parse_page(raw_page, namespace)
        if article_symbol_count(parsed_page) < min_article_chars:
            continue

        for section in parsed_page.sections:
            for target_document_id in section.links:
                if target_document_id == parsed_page.document_id:
                    continue
                backlink_counts[target_document_id][parsed_page.document_id] += 1

    return {
        target_document_id: _ranked_source_documents(source_counts)
        for target_document_id, source_counts in backlink_counts.items()
    }


def _ranked_source_documents(source_counts: Counter[str]) -> list[str]:
    return [
        document_id
        for document_id, _count in sorted(
            source_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]


def _advance_progress(progress: ProgressCallback | None) -> None:
    if progress is not None:
        progress(1)


def _skip_existing_chunks(
    chunks: Sequence[ChunkDraft],
    *,
    engine: StorageEngine,
) -> list[ChunkDraft]:
    return [
        chunk for chunk in chunks if engine.get_chunk(chunk.document_id, chunk.chunk_index) is None
    ]


def _flush_ready_batches(
    pending_chunks: list[ChunkDraft],
    *,
    batch_size: int,
    ingestor: EmbeddingIngestor,
    engine: StorageEngine,
    telemetry: UespBuildTelemetry,
) -> int:
    inserted = 0
    while len(pending_chunks) >= batch_size:
        batch = pending_chunks[:batch_size]
        del pending_chunks[:batch_size]
        inserted += _insert_batch(batch, ingestor=ingestor, engine=engine, telemetry=telemetry)
    return inserted


def _flush_all(
    pending_chunks: list[ChunkDraft],
    *,
    ingestor: EmbeddingIngestor,
    engine: StorageEngine,
    telemetry: UespBuildTelemetry,
) -> int:
    if not pending_chunks:
        return 0

    batch = list(pending_chunks)
    pending_chunks.clear()
    return _insert_batch(batch, ingestor=ingestor, engine=engine, telemetry=telemetry)


def _insert_batch(
    batch: Sequence[ChunkDraft],
    *,
    ingestor: EmbeddingIngestor,
    engine: StorageEngine,
    telemetry: UespBuildTelemetry,
) -> int:
    with telemetry.embed_insert_batch(chunk_count=len(batch)):
        chunks = ingestor.embed_chunks(batch)
        engine.add_chunks(chunks)
    return len(chunks)
