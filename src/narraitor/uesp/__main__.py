"""CLI for UESP source-data tasks."""

import asyncio
from pathlib import Path

import rich_click as click
from rich.console import Console
from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn, TimeElapsedColumn

from narraitor.retrieval import DEFAULT_QWEN_DEVICE, DEFAULT_QWEN_MAX_SEQUENCE_LENGTH
from narraitor.telemetry import configure_telemetry
from narraitor.uesp.download import (
    UespDumpError,
    UespDumpManifest,
    fetch_uesp_dump,
)
from narraitor.uesp.dump import content_namespaces, count_content_pages, read_namespaces
from narraitor.uesp.ingest import (
    DEFAULT_DUCKDB_PATH,
    DEFAULT_DUMP_PATH,
    DEFAULT_INSERT_BATCH_SIZE,
    DEFAULT_LANCE_DIR,
    DEFAULT_MIN_ARTICLE_CHARS,
    DEFAULT_MODEL_BATCH_SIZE,
    build_rag,
)


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.pass_context
def main(ctx: click.Context) -> None:
    """Fetch and maintain UESP data used by narrAItor."""
    ctx.obj = Console(highlight=False)


@main.command()
@click.option(
    "--source-manifest",
    default=Path("data/sources/uesp_dump.json"),
    help="Path to the UESP dump source manifest.",
    show_default=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--output-dir",
    help="Directory for the downloaded dump. Defaults to the manifest local_path parent.",
    type=click.Path(file_okay=False, path_type=Path),
)
@click.option(
    "--refresh",
    is_flag=True,
    help="Replace an existing local dump even when it already validates.",
)
@click.option(
    "--check-hash/--no-check-hash",
    default=True,
    help="Verify SHA-256 when present in the source manifest.",
    show_default=True,
)
@click.option(
    "--dry-run",
    is_flag=True,
    help="Show the resolved source and destination without fetching.",
)
@click.pass_obj
def fetch(  # noqa: PLR0913
    console: Console,
    source_manifest: Path,
    output_dir: Path | None,
    *,
    refresh: bool,
    check_hash: bool,
    dry_run: bool,
) -> None:
    """Fetch the current UESP MediaWiki XML dump."""
    manifest = UespDumpManifest.model_validate_json(source_manifest.read_text(encoding="utf-8"))
    target_path = output_dir / manifest.dump_filename if output_dir else manifest.local_path

    console.print(f"[bold]Source:[/bold] {manifest.dump_url}")
    console.print(f"[bold]Target:[/bold] {target_path}")

    if dry_run:
        return

    try:
        result = asyncio.run(
            fetch_uesp_dump(
                manifest,
                target_path,
                refresh=refresh,
                check_hash=check_hash,
            )
        )
    except UespDumpError as exc:
        raise click.ClickException(str(exc)) from exc

    console.print(f"[bold]Status:[/bold] {result.status}")
    console.print(f"[bold]Bytes:[/bold] {result.size_bytes}")
    if result.sha256 is not None:
        console.print(f"[bold]SHA-256:[/bold] {result.sha256}")
    console.print(f"[bold]Path:[/bold] {result.path}")


@main.command(name="build-rag")
@click.option(
    "--dump",
    "dump_path",
    default=DEFAULT_DUMP_PATH,
    help="Path to the UESP MediaWiki XML .bz2 dump.",
    show_default=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--duckdb-path",
    default=DEFAULT_DUCKDB_PATH,
    help="DuckDB database path.",
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
)
@click.option(
    "--lance-dir",
    default=DEFAULT_LANCE_DIR,
    help="LanceDB directory.",
    show_default=True,
    type=click.Path(file_okay=False, path_type=Path),
)
@click.option("--limit", type=click.IntRange(min=1), help="Limit parsed pages for smoke builds.")
@click.option("--embedding-model", help="Qwen embedding model id or local path override.")
@click.option("--device", default=DEFAULT_QWEN_DEVICE, show_default=True, help="Embedding device.")
@click.option(
    "--max-sequence-length",
    default=DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    show_default=True,
    type=click.IntRange(min=1),
    help="Maximum embedding token length before truncation.",
)
@click.option(
    "--insert-batch-size",
    default=DEFAULT_INSERT_BATCH_SIZE,
    show_default=True,
    type=click.IntRange(min=1),
    help="Number of embedded chunks to insert per storage write.",
)
@click.option(
    "--model-batch-size",
    default=DEFAULT_MODEL_BATCH_SIZE,
    show_default=True,
    type=click.IntRange(min=1),
    help="SentenceTransformer inference micro-batch size.",
)
@click.option(
    "--min-article-chars",
    default=DEFAULT_MIN_ARTICLE_CHARS,
    show_default=True,
    type=click.IntRange(min=0),
    help="Skip non-redirect content pages with fewer raw wikitext characters.",
)
@click.option(
    "--exclude-namespaces",
    default="",
    help=(
        "Comma-separated namespace names or ids to exclude from the default content corpus. "
        "Use Main or 0 for the main namespace."
    ),
)
@click.option(
    "--reset",
    is_flag=True,
    help="Delete the existing storage table before building instead of skipping existing chunks.",
)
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
    default="narraitor-uesp",
    show_default=True,
    help="OpenTelemetry service.name resource attribute.",
)
@click.pass_obj
def build_rag_command(  # noqa: PLR0913
    console: Console,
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
    exclude_namespaces: str,
    *,
    reset: bool,
    otel_endpoint: str | None,
    otel_service_name: str,
) -> None:
    """Build the UESP RAG index from the dump."""
    telemetry = configure_telemetry(
        service_name=otel_service_name,
        otel_endpoint=otel_endpoint,
    )
    try:
        namespace_exclusions = _comma_separated(exclude_namespaces)
        total_pages = _progress_total(dump_path, excluded_namespaces=namespace_exclusions)
        build_pages = min(total_pages, limit) if limit is not None else total_pages
        with Progress(
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=console,
        ) as progress:
            backlink_task = progress.add_task("UESP backlink prepass", total=total_pages)
            page_task = progress.add_task("UESP content pages", total=build_pages)
            result = build_rag(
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
                excluded_namespaces=namespace_exclusions,
                reset=reset,
                progress=lambda count: progress.update(page_task, advance=count),
                backlink_progress=lambda count: progress.update(backlink_task, advance=count),
            )

        console.print(f"Pages parsed: {result.parse.pages_parsed}")
        console.print(f"Existing pages skipped: {result.parse.pages_skipped_existing}")
        console.print(f"Redirects skipped: {result.parse.redirects_seen}")
        console.print(f"Small pages skipped: {result.parse.small_pages_skipped}")
        console.print(f"Chunks produced: {result.chunk.chunks_written}")
        console.print(f"Existing chunks skipped: {result.chunk.chunks_skipped_existing}")
        console.print(f"Chunks inserted: {result.chunks_inserted}")
        console.print(f"Vector index: {result.index.vector.status}")
        console.print(f"FTS index: {result.index.fts.status}")
        console.print(f"Backlinks index: {result.index.backlinks.status}")
        console.print(f"DuckDB: {duckdb_path}")
        console.print(f"Lance: {lance_dir}")
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc
    finally:
        telemetry.shutdown()


def _progress_total(
    dump_path: Path,
    *,
    excluded_namespaces: tuple[str, ...] = (),
) -> int:
    namespaces = read_namespaces(dump_path)
    return count_content_pages(
        dump_path,
        content_namespaces(namespaces, excluded_namespaces=excluded_namespaces),
    )


def _comma_separated(value: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in value.split(",") if part.strip())


if __name__ == "__main__":
    main()
