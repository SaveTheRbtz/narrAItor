"""CLI for querying narrAItor storage."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import rich_click as click
from rich import box
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table

from narraitor.retrieval import (
    DEFAULT_QWEN_DEVICE,
    QWEN_EMBEDDING_DIMENSION,
    EmbeddingConfig,
    QwenReranker,
    QwenTextEmbedder,
    RerankerConfig,
    RetrievalConfig,
    RetrievalHit,
    RetrievalPipeline,
)
from narraitor.storage import (
    DocumentBacklink,
    FetchMode,
    StorageConfig,
    StorageEngine,
    StorageError,
)
from narraitor.telemetry import configure_telemetry


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.pass_context
def main(ctx: click.Context) -> None:
    """Query narrAItor retrieval storage."""
    ctx.obj = Console(highlight=False)


def _storage_options[CommandT: Callable[..., Any]](command: CommandT) -> CommandT:
    command = click.option(
        "--embedding-dimension",
        default=QWEN_EMBEDDING_DIMENSION,
        show_default=True,
        type=click.IntRange(min=1),
    )(command)
    command = click.option("--table-name", default="chunks", show_default=True)(command)
    command = click.option(
        "--lance-dir",
        default=Path("data/indexes/lance"),
        show_default=True,
        type=click.Path(file_okay=False, path_type=Path),
    )(command)
    return click.option(
        "--duckdb-path",
        default=Path("data/indexes/narraitor.duckdb"),
        show_default=True,
        type=click.Path(dir_okay=False, path_type=Path),
    )(command)


@main.command(name="get-document")
@_storage_options
@click.argument("document_id")
@click.option(
    "--backlinks-limit",
    default=10,
    show_default=True,
    type=click.IntRange(min=0),
    help="Number of backlink chunks to include. Use 0 to disable.",
)
@click.option("--jsonl", "as_jsonl", is_flag=True, help="Emit machine-readable JSONL.")
@click.pass_obj
def get_document(  # noqa: PLR0913
    console: Console,
    duckdb_path: Path,
    lance_dir: Path,
    table_name: str,
    embedding_dimension: int,
    document_id: str,
    backlinks_limit: int,
    *,
    as_jsonl: bool,
) -> None:
    """Read a document by id."""
    config = _storage_config(duckdb_path, lance_dir, table_name, embedding_dimension)
    with StorageEngine(config) as engine:
        document = engine.get_document(document_id, backlinks_limit=backlinks_limit)
    if document is None:
        raise click.ClickException(f"Document not found: {document_id}")

    if as_jsonl:
        console.out(document.model_dump_json())
        return

    console.print(f"[bold]{document.document_id}[/bold] | {document.title}")
    console.print(document.text)
    if document.backlinks:
        console.print()
        console.print("[bold]Backlinks:[/bold]")
        for backlink in document.backlinks:
            console.print(_format_backlink(backlink))


@main.command(name="get-chunk")
@_storage_options
@click.argument("document_id")
@click.argument("chunk_index", type=click.IntRange(min=0))
@click.option("--jsonl", "as_jsonl", is_flag=True, help="Emit machine-readable JSONL.")
@click.pass_obj
def get_chunk(  # noqa: PLR0913
    console: Console,
    duckdb_path: Path,
    lance_dir: Path,
    table_name: str,
    embedding_dimension: int,
    document_id: str,
    chunk_index: int,
    *,
    as_jsonl: bool,
) -> None:
    """Read a chunk by document id and chunk index."""
    config = _storage_config(duckdb_path, lance_dir, table_name, embedding_dimension)
    with StorageEngine(config) as engine:
        chunk = engine.get_chunk(document_id, chunk_index)
    if chunk is None:
        raise click.ClickException(f"Chunk not found: {document_id}[{chunk_index}]")

    if as_jsonl:
        console.out(chunk.model_dump_json())
        return

    console.print(f"[bold]{chunk.document_id}[{chunk.chunk_index}][/bold] | {chunk.title}")
    console.print(chunk.text)


@main.command()
@_storage_options
@click.argument("query")
@click.option(
    "--mode",
    default=FetchMode.HYBRID.value,
    show_default=True,
    type=click.Choice([mode.value for mode in FetchMode]),
)
@click.option("--limit", default=10, show_default=True, type=click.IntRange(min=1))
@click.option("--candidates", default=100, show_default=True, type=click.IntRange(min=1))
@click.option("--alpha", default=0.5, show_default=True, type=click.FloatRange(0.0, 1.0))
@click.option(
    "--links-limit",
    default=10,
    show_default=True,
    type=click.IntRange(min=0),
    help="Number of outgoing links to include per result. Use 0 to disable.",
)
@click.option(
    "--backlinks-limit",
    default=10,
    show_default=True,
    type=click.IntRange(min=0),
    help="Number of document backlink chunks to include per result. Use 0 to disable.",
)
@click.option("--embedding-model", help="Qwen embedding model id or local path override.")
@click.option("--reranker-model", help="Qwen reranker model id or local path override.")
@click.option("--device", default=DEFAULT_QWEN_DEVICE, show_default=True, help="Qwen device.")
@click.option("--jsonl", "as_jsonl", is_flag=True, help="Emit machine-readable JSONL.")
@click.option(
    "--otel-endpoint",
    envvar="OTEL_EXPORTER_OTLP_ENDPOINT",
    help=(
        "OpenTelemetry destination. Use file:///dev/stderr, file:///path/to/otel.log, "
        "http://host:4317 for insecure OTLP/gRPC, https://host:4317 for TLS, "
        "or bare host:port as insecure gRPC."
    ),
)
@click.option(
    "--otel-service-name",
    default="narraitor-storage",
    show_default=True,
    help="OpenTelemetry service.name resource attribute.",
)
@click.pass_obj
def search(  # noqa: PLR0913
    console: Console,
    duckdb_path: Path,
    lance_dir: Path,
    table_name: str,
    embedding_dimension: int,
    query: str,
    mode: str,
    limit: int,
    candidates: int,
    alpha: float,
    links_limit: int,
    backlinks_limit: int,
    embedding_model: str | None,
    reranker_model: str | None,
    device: str,
    *,
    as_jsonl: bool,
    otel_endpoint: str | None,
    otel_service_name: str,
) -> None:
    """Search storage through the retrieval pipeline."""
    telemetry = configure_telemetry(
        service_name=otel_service_name,
        otel_endpoint=otel_endpoint,
    )
    try:
        config = _storage_config(duckdb_path, lance_dir, table_name, embedding_dimension)
        retrieval_config = RetrievalConfig(
            mode=FetchMode(mode),
            candidate_limit=max(candidates, limit),
            return_limit=limit,
            hybrid_alpha=alpha,
        )
        embedder = QwenTextEmbedder(
            EmbeddingConfig(
                model_name_or_path=embedding_model or EmbeddingConfig().model_name_or_path,
                device=device,
            )
        )
        reranker = QwenReranker(
            RerankerConfig(
                model_name_or_path=reranker_model or RerankerConfig().model_name_or_path,
                device=device,
            )
        )

        try:
            with StorageEngine(config) as engine:
                results = RetrievalPipeline(
                    storage=engine,
                    embedder=embedder,
                    reranker=reranker,
                ).search(query, retrieval_config)
                enriched_results = _enrich_search_results(
                    engine,
                    results,
                    links_limit=links_limit,
                    backlinks_limit=backlinks_limit,
                )
        except StorageError as exc:
            raise click.ClickException(str(exc)) from exc

        if as_jsonl:
            for result in enriched_results:
                console.out(_search_result_json(result))
            return

        _print_search_results(
            console,
            enriched_results,
        )
    finally:
        telemetry.shutdown()


def _storage_config(
    duckdb_path: Path,
    lance_dir: Path,
    table_name: str,
    embedding_dimension: int,
) -> StorageConfig:
    return StorageConfig(
        duckdb_path=duckdb_path,
        lance_dir=lance_dir,
        table_name=table_name,
        embedding_dimension=embedding_dimension,
    )


@dataclass(frozen=True, slots=True)
class _SearchResult:
    result: RetrievalHit
    links: list[str]
    backlinks: list[DocumentBacklink]


def _enrich_search_results(
    engine: StorageEngine,
    results: list[RetrievalHit],
    *,
    links_limit: int,
    backlinks_limit: int,
) -> list[_SearchResult]:
    backlink_cache: dict[str, list[DocumentBacklink]] = {}
    enriched: list[_SearchResult] = []
    for result in results:
        document_id = result.hit.document_id
        if backlinks_limit == 0:
            backlinks: list[DocumentBacklink] = []
        elif document_id in backlink_cache:
            backlinks = backlink_cache[document_id]
        else:
            document = engine.get_document(document_id, backlinks_limit=backlinks_limit)
            backlinks = [] if document is None else document.backlinks
            backlink_cache[document_id] = backlinks
        enriched.append(
            _SearchResult(
                result=result,
                links=result.hit.links[:links_limit],
                backlinks=backlinks,
            )
        )
    return enriched


def _print_search_results(
    console: Console,
    results: list[_SearchResult],
) -> None:
    if not results:
        console.print("[dim]No results.[/dim]")
        return

    console.rule("[bold]Search Results[/bold]")
    for rank, result in enumerate(results, start=1):
        hit = result.result.hit
        metadata = _metadata_table(
            rank=rank,
            result=result.result,
        )
        details = _details_table(
            source_uri=hit.source_uri,
            links=result.links,
            backlinks=result.backlinks,
            augmented_text=hit.augmented_text,
        )
        console.print(
            Panel(
                Group(metadata, details),
                title=f"{hit.document_id}[{hit.chunk_index}]",
                box=box.ROUNDED,
                expand=True,
            )
        )


def _metadata_table(*, rank: int, result: RetrievalHit) -> Table:
    hit = result.hit
    table = Table(box=box.SIMPLE_HEAVY, show_header=True, show_lines=False, expand=True)
    table.add_column("#", justify="right", no_wrap=True, style="bold")
    table.add_column("Rel", justify="right", no_wrap=True)
    table.add_column("Chunk", overflow="fold")
    table.add_column("Title", overflow="fold")
    table.add_column("Section", overflow="fold")
    table.add_column("Scores", overflow="fold")
    table.add_row(
        str(rank),
        f"{result.relevance_probability:.3f}",
        f"{hit.document_id}[{hit.chunk_index}]",
        hit.title or "(untitled)",
        _format_section(hit.section_path),
        _score_summary(result) or "(none)",
    )
    return table


def _details_table(
    *,
    source_uri: str,
    links: list[str],
    backlinks: list[DocumentBacklink],
    augmented_text: str,
) -> Table:
    table = Table.grid(padding=(0, 1))
    table.add_column("Field", style="bold", no_wrap=True)
    table.add_column("Value", overflow="fold", ratio=1)
    table.add_row("Source", source_uri or "(none)")
    table.add_row("Links", _format_links(links))
    table.add_row("Backlinks", _format_backlinks(backlinks))
    table.add_row("Text", augmented_text)
    return table


def _search_result_json(result: _SearchResult) -> str:
    search_payload: dict[str, Any] = result.result.model_dump(mode="json")
    hit_payload = search_payload["hit"]
    if not isinstance(hit_payload, dict):
        raise TypeError("Expected retrieval hit payload to contain a hit object.")
    hit_payload["links"] = result.links

    payload: dict[str, Any] = {
        "result": search_payload,
        "backlinks": [chunk.model_dump(mode="json") for chunk in result.backlinks],
    }
    return json.dumps(payload, ensure_ascii=False)


def _score_summary(result: RetrievalHit) -> str:
    hit = result.hit
    parts: list[str] = []
    if hit.distance is not None:
        parts.append(f"d={hit.distance:.4f}")
    if hit.score is not None:
        parts.append(f"bm25={hit.score:.4f}")
    if hit.hybrid_score is not None:
        parts.append(f"hybrid={hit.hybrid_score:.4f}")
    return " ".join(parts)


def _format_backlink(chunk: DocumentBacklink) -> str:
    section = " > ".join(chunk.section_path)
    section_part = f" | {section}" if section else ""
    return f"- {chunk.document_id}[{chunk.chunk_index}]{section_part}"


def _format_section(section_path: list[str]) -> str:
    return " > ".join(section_path) if section_path else "(lead)"


def _format_links(links: list[str]) -> str:
    return "\n".join(links) if links else "(none)"


def _format_backlinks(chunks: list[DocumentBacklink]) -> str:
    return "\n".join(_format_backlink(chunk) for chunk in chunks) if chunks else "(none)"


if __name__ == "__main__":
    main()
