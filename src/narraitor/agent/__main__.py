"""CLI entrypoint for the narrAItor web service."""

from pathlib import Path

import rich_click as click
import uvicorn

from narraitor.agent.app import create_app
from narraitor.agent.config import DEFAULT_AGENT_CONFIG_PATH, load_agent_config
from narraitor.telemetry import (
    configure_backend_logging,
    configure_telemetry,
    instrument_outbound_clients,
)


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind host.")
@click.option("--port", default=8000, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--config",
    "config_path",
    default=DEFAULT_AGENT_CONFIG_PATH,
    show_default=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="TOML config file for non-secret narrator service settings.",
)
@click.option("--reload", is_flag=True, help="Enable uvicorn auto-reload for local development.")
@click.option(
    "--log-level",
    default="INFO",
    show_default=True,
    type=click.Choice(["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], case_sensitive=False),
    help="Backend log level.",
)
@click.option(
    "--debug-log-file",
    type=click.Path(dir_okay=False, path_type=Path),
    help="Write DEBUG-and-above backend logs to this file while console uses --log-level.",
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
    default="narraitor-agent",
    show_default=True,
    help="OpenTelemetry service.name resource attribute.",
)
def main(  # noqa: PLR0913
    host: str,
    port: int,
    config_path: Path,
    log_level: str,
    debug_log_file: Path | None,
    otel_endpoint: str | None,
    otel_service_name: str,
    *,
    reload: bool,
) -> None:
    """Serve the FastAPI narrator service."""
    configure_backend_logging(log_level, debug_log_file=debug_log_file)
    telemetry = configure_telemetry(
        service_name=otel_service_name,
        otel_endpoint=otel_endpoint,
    )
    instrument_outbound_clients()
    config = load_agent_config(config_path)
    try:
        uvicorn.run(
            create_app(config=config),
            host=host,
            port=port,
            log_level=log_level.lower(),
            log_config=None,
            reload=reload,
        )
    finally:
        telemetry.shutdown()


if __name__ == "__main__":
    main()
