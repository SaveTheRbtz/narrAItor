"""OpenTelemetry setup helpers."""

from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from logging import FileHandler, Formatter, Handler, StreamHandler
from pathlib import Path
from typing import TextIO, cast
from urllib.parse import unquote, urlsplit, urlunsplit
from urllib.request import url2pathname

from fastapi import FastAPI
from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.instrumentation.openai_v2 import OpenAIInstrumentor
from opentelemetry.metrics import Histogram
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExponentialBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

PROMETHEUS_NATIVE_HISTOGRAM_MAX_SCALE = 3
PROMETHEUS_NATIVE_HISTOGRAM_MAX_SIZE = 160
DEFAULT_SPAN_MAX_QUEUE_SIZE = 8192
DEFAULT_SPAN_SCHEDULE_DELAY_MILLIS = 10_000.0
DEFAULT_SPAN_MAX_EXPORT_BATCH_SIZE = 512
DEFAULT_SPAN_EXPORT_TIMEOUT_MILLIS = 30_000.0
DEFAULT_METRIC_EXPORT_INTERVAL_MILLIS = 60_000.0
DEFAULT_METRIC_EXPORT_TIMEOUT_MILLIS = 30_000.0
DEFAULT_METRIC_MAX_EXPORT_BATCH_SIZE = 512
OTLP_GRPC_MAX_MESSAGE_LENGTH_BYTES = 16 * 1024 * 1024
DEBUG_LOG_LEVEL = logging.DEBUG
BACKEND_LOG_FORMAT = (
    "%(asctime)s %(levelname)s %(name)s "
    "trace_id=%(otelTraceID)s span_id=%(otelSpanID)s "
    "service=%(otelServiceName)s trace_sampled=%(otelTraceSampled)s %(message)s"
)
FASTAPI_EXCLUDED_URLS = "/healthz"
FILE_ENDPOINT_STDERR_PATHS = frozenset({"/dev/stderr", "/stderr", "stderr"})
FILE_ENDPOINT_STDOUT_PATHS = frozenset({"/dev/stdout", "/stdout", "stdout", "-"})

type GrpcChannelOptions = tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class TelemetryHandle:
    """Owns configured telemetry providers so CLIs can flush on shutdown."""

    trace_provider: TracerProvider | None = None
    meter_provider: MeterProvider | None = None
    file_output: TelemetryFileOutput | None = None

    def shutdown(self) -> None:
        """Flush and shut down configured exporters."""
        if self.meter_provider is not None:
            self.meter_provider.shutdown()
        if self.trace_provider is not None:
            self.trace_provider.shutdown()
        if self.file_output is not None:
            self.file_output.close()


@dataclass(frozen=True)
class TelemetryFileOutput:
    """Writable destination for file:// telemetry exporters."""

    stream: TextIO
    should_close: bool = False

    def close(self) -> None:
        """Flush the stream and close it when we opened a real file."""
        self.stream.flush()
        if self.should_close:
            self.stream.close()


@dataclass(frozen=True)
class NativeHistogramConfig:
    """Aggregation settings for Prometheus-native compatible exponential histograms."""

    enabled: bool = True
    max_scale: int = PROMETHEUS_NATIVE_HISTOGRAM_MAX_SCALE
    max_size: int = PROMETHEUS_NATIVE_HISTOGRAM_MAX_SIZE


DEFAULT_NATIVE_HISTOGRAM_CONFIG = NativeHistogramConfig()


@dataclass(frozen=True)
class TelemetryBatchConfig:
    """Batching settings for trace and metric export."""

    span_max_queue_size: int = DEFAULT_SPAN_MAX_QUEUE_SIZE
    span_schedule_delay_millis: float = DEFAULT_SPAN_SCHEDULE_DELAY_MILLIS
    span_max_export_batch_size: int = DEFAULT_SPAN_MAX_EXPORT_BATCH_SIZE
    span_export_timeout_millis: float = DEFAULT_SPAN_EXPORT_TIMEOUT_MILLIS
    metric_export_interval_millis: float = DEFAULT_METRIC_EXPORT_INTERVAL_MILLIS
    metric_export_timeout_millis: float = DEFAULT_METRIC_EXPORT_TIMEOUT_MILLIS
    metric_max_export_batch_size: int = DEFAULT_METRIC_MAX_EXPORT_BATCH_SIZE


DEFAULT_TELEMETRY_BATCH_CONFIG = TelemetryBatchConfig()


@dataclass
class _TelemetryState:
    configured: bool = False
    logging_instrumented: bool = False
    http_clients_instrumented: bool = False


_STATE = _TelemetryState()


def configure_backend_logging(log_level: str, *, debug_log_file: Path | None = None) -> None:
    """Configure stdlib logging with OpenTelemetry trace/span correlation fields."""
    console_level = _logging_level(log_level)
    root_level = min(
        console_level, DEBUG_LOG_LEVEL if debug_log_file is not None else console_level
    )

    if not _STATE.logging_instrumented:
        LoggingInstrumentor().instrument(
            set_logging_format=True,
            logging_format=BACKEND_LOG_FORMAT,
            log_level=root_level,
            enable_log_auto_instrumentation=False,
        )
        _STATE.logging_instrumented = True

    formatter = Formatter(BACKEND_LOG_FORMAT)
    root_logger = logging.getLogger()
    root_logger.setLevel(root_level)
    _configure_console_logging(root_logger, console_level, formatter)
    if debug_log_file is not None:
        _configure_debug_file_logging(root_logger, debug_log_file, formatter)


def _logging_level(log_level: str) -> int:
    level = getattr(logging, log_level.upper())
    if not isinstance(level, int):
        raise ValueError(f"Unknown logging level: {log_level}")
    return level


def _configure_console_logging(
    root_logger: logging.Logger,
    console_level: int,
    formatter: Formatter,
) -> None:
    console_handlers = [
        handler for handler in root_logger.handlers if _is_console_stream_handler(handler)
    ]
    if not console_handlers:
        console_handlers = [StreamHandler()]
        root_logger.addHandler(console_handlers[0])

    for handler in console_handlers:
        handler.setLevel(console_level)
        handler.setFormatter(formatter)


def _configure_debug_file_logging(
    root_logger: logging.Logger,
    path: Path,
    formatter: Formatter,
) -> None:
    resolved_path = path.resolve()
    resolved_path.parent.mkdir(parents=True, exist_ok=True)

    handler = _debug_file_handler(root_logger, resolved_path)
    if handler is None:
        handler = FileHandler(resolved_path, encoding="utf-8")
        root_logger.addHandler(handler)

    handler.setLevel(DEBUG_LOG_LEVEL)
    handler.setFormatter(formatter)


def _debug_file_handler(root_logger: logging.Logger, path: Path) -> FileHandler | None:
    for handler in root_logger.handlers:
        if isinstance(handler, FileHandler) and Path(handler.baseFilename).resolve() == path:
            return handler
    return None


def _is_console_stream_handler(handler: Handler) -> bool:
    if not isinstance(handler, StreamHandler) or isinstance(handler, FileHandler):
        return False
    stream = cast(StreamHandler[TextIO], handler).stream
    return stream in (sys.stderr, sys.stdout)


def instrument_outbound_clients() -> None:
    """Trace outbound HTTPX and OpenAI SDK calls with official instrumentors."""
    if _STATE.http_clients_instrumented:
        return

    HTTPXClientInstrumentor().instrument()
    OpenAIInstrumentor().instrument()
    _STATE.http_clients_instrumented = True


def instrument_fastapi_app(app: FastAPI) -> None:
    """Trace inbound FastAPI requests with the official ASGI instrumentation."""
    FastAPIInstrumentor.instrument_app(app, excluded_urls=FASTAPI_EXCLUDED_URLS)


def configure_telemetry(
    *,
    service_name: str,
    otel_endpoint: str | None = None,
    native_histograms: NativeHistogramConfig = DEFAULT_NATIVE_HISTOGRAM_CONFIG,
    batching: TelemetryBatchConfig = DEFAULT_TELEMETRY_BATCH_CONFIG,
) -> TelemetryHandle:
    """Configure process-wide OpenTelemetry exporters when explicitly requested."""
    if _STATE.configured or otel_endpoint is None:
        return TelemetryHandle()

    resource = Resource.create({"service.name": service_name})
    trace_provider = TracerProvider(resource=resource)
    metric_readers: list[PeriodicExportingMetricReader] = []
    file_output: TelemetryFileOutput | None = None

    if is_file_telemetry_endpoint(otel_endpoint):
        file_output = open_file_telemetry_output(otel_endpoint)
        trace_provider.add_span_processor(
            create_batch_span_processor(ConsoleSpanExporter(out=file_output.stream), batching)
        )
        metric_readers.append(
            create_periodic_metric_reader(ConsoleMetricExporter(out=file_output.stream), batching)
        )
    else:
        grpc_endpoint = normalize_otlp_grpc_endpoint(otel_endpoint)
        grpc_channel_options = cast(tuple[tuple[str, str]], otlp_grpc_channel_options())
        trace_provider.add_span_processor(
            create_batch_span_processor(
                OTLPSpanExporter(
                    endpoint=grpc_endpoint,
                    channel_options=grpc_channel_options,
                ),
                batching,
            )
        )
        metric_readers.append(
            create_periodic_metric_reader(
                OTLPMetricExporter(
                    endpoint=grpc_endpoint,
                    max_export_batch_size=batching.metric_max_export_batch_size,
                    channel_options=grpc_channel_options,
                ),
                batching,
            )
        )

    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=metric_readers,
        views=prometheus_native_histogram_views(
            enabled=native_histograms.enabled,
            max_scale=native_histograms.max_scale,
            max_size=native_histograms.max_size,
        ),
    )
    trace.set_tracer_provider(trace_provider)
    metrics.set_meter_provider(meter_provider)
    _STATE.configured = True
    return TelemetryHandle(
        trace_provider=trace_provider,
        meter_provider=meter_provider,
        file_output=file_output,
    )


def is_file_telemetry_endpoint(endpoint: str) -> bool:
    """Return whether this endpoint should use local file-style exporters."""
    return urlsplit(endpoint).scheme == "file"


def open_file_telemetry_output(endpoint: str) -> TelemetryFileOutput:
    """Open a file:// telemetry destination for console exporters."""
    parsed = urlsplit(endpoint)
    if parsed.scheme != "file":
        raise ValueError("Telemetry file endpoint must use file://.")

    special_stream = _special_file_stream(parsed.netloc, parsed.path)
    if special_stream is not None:
        return special_stream

    raw_path = _file_endpoint_raw_path(parsed.netloc, parsed.path)
    if raw_path == "":
        raise ValueError("Telemetry file endpoint must include a file path.")

    path = Path(url2pathname(raw_path))
    path.parent.mkdir(parents=True, exist_ok=True)
    return TelemetryFileOutput(path.open("a", encoding="utf-8", buffering=1), should_close=True)


def _special_file_stream(netloc: str, path: str) -> TelemetryFileOutput | None:
    target = unquote(netloc or path).replace("\\", "/")
    if target in FILE_ENDPOINT_STDERR_PATHS:
        return TelemetryFileOutput(sys.stderr)
    if target in FILE_ENDPOINT_STDOUT_PATHS:
        return TelemetryFileOutput(sys.stdout)
    return None


def _file_endpoint_raw_path(netloc: str, path: str) -> str:
    if netloc in ("", "localhost"):
        return unquote(path)
    relative_netloc = unquote(netloc).replace("\\", "/")
    if relative_netloc == ".":
        clean_path = unquote(path).replace("\\", "/").lstrip("/")
        return f"./{clean_path}"
    if relative_netloc.startswith("./") and path == "":
        return relative_netloc
    return unquote(f"//{netloc}{path}")


def create_batch_span_processor(
    exporter: ConsoleSpanExporter | OTLPSpanExporter,
    batching: TelemetryBatchConfig,
) -> BatchSpanProcessor:
    """Create an explicitly batched span processor."""
    return BatchSpanProcessor(
        exporter,
        max_queue_size=batching.span_max_queue_size,
        schedule_delay_millis=batching.span_schedule_delay_millis,
        max_export_batch_size=batching.span_max_export_batch_size,
        export_timeout_millis=batching.span_export_timeout_millis,
    )


def create_periodic_metric_reader(
    exporter: ConsoleMetricExporter | OTLPMetricExporter,
    batching: TelemetryBatchConfig,
) -> PeriodicExportingMetricReader:
    """Create a periodic metric reader for batched metric export."""
    return PeriodicExportingMetricReader(
        exporter,
        export_interval_millis=batching.metric_export_interval_millis,
        export_timeout_millis=batching.metric_export_timeout_millis,
    )


def otlp_grpc_channel_options(
    max_message_length_bytes: int = OTLP_GRPC_MAX_MESSAGE_LENGTH_BYTES,
) -> GrpcChannelOptions:
    """Return gRPC channel options for OTLP exporters."""
    return (
        ("grpc.max_send_message_length", max_message_length_bytes),
        ("grpc.max_receive_message_length", max_message_length_bytes),
    )


def prometheus_native_histogram_views(
    *,
    enabled: bool,
    max_scale: int,
    max_size: int,
) -> list[View]:
    if not enabled:
        return []

    return [
        View(
            instrument_type=Histogram,
            aggregation=ExponentialBucketHistogramAggregation(
                max_size=max_size,
                max_scale=max_scale,
            ),
        )
    ]


def normalize_otlp_grpc_endpoint(endpoint: str) -> str:
    """Normalize an OTLP/gRPC collector endpoint URL.

    The Python gRPC exporter uses the URL scheme to infer TLS behavior:
    ``http://`` is insecure, ``https://`` is TLS. Bare ``host:port`` is treated
    as insecure gRPC and normalized to ``http://host:port``.
    """
    clean_endpoint = endpoint.rstrip("/")
    if clean_endpoint.endswith(("/v1/traces", "/v1/metrics")):
        clean_endpoint = clean_endpoint.rsplit("/v1/", maxsplit=1)[0]
    if "://" not in clean_endpoint:
        return f"http://{clean_endpoint}"

    parsed = urlsplit(clean_endpoint)
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))
