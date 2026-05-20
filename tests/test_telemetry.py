import logging
import sys
from logging import Handler
from pathlib import Path
from typing import Any, TextIO, cast

import pytest
from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    ConsoleMetricExporter,
    ExponentialHistogramDataPoint,
    InMemoryMetricReader,
    MetricsData,
)
from opentelemetry.sdk.trace.export import ConsoleSpanExporter
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags, TraceState

from narraitor.telemetry import (
    OTLP_GRPC_MAX_MESSAGE_LENGTH_BYTES,
    PROMETHEUS_NATIVE_HISTOGRAM_MAX_SCALE,
    TelemetryBatchConfig,
    configure_backend_logging,
    create_batch_span_processor,
    create_periodic_metric_reader,
    is_file_telemetry_endpoint,
    normalize_otlp_grpc_endpoint,
    open_file_telemetry_output,
    otlp_grpc_channel_options,
    prometheus_native_histogram_views,
)

OBSERVATION_SECONDS = 1.25


def test_native_histogram_view_uses_exponential_histogram_aggregation() -> None:
    reader = InMemoryMetricReader()
    provider = MeterProvider(
        metric_readers=[reader],
        views=prometheus_native_histogram_views(
            enabled=True,
            max_scale=PROMETHEUS_NATIVE_HISTOGRAM_MAX_SCALE,
            max_size=160,
        ),
    )
    histogram = provider.get_meter("test").create_histogram("stage.duration", unit="s")

    histogram.record(OBSERVATION_SECONDS, {"stage": "embedding"})

    metrics_data = reader.get_metrics_data()
    provider.shutdown()

    assert metrics_data is not None
    data_point = _single_histogram_data_point(metrics_data)
    assert data_point.scale == PROMETHEUS_NATIVE_HISTOGRAM_MAX_SCALE
    assert data_point.count == 1
    assert data_point.sum == OBSERVATION_SECONDS


def test_normalize_otlp_grpc_endpoint_preserves_scheme_and_normalizes_bare_target() -> None:
    assert normalize_otlp_grpc_endpoint("localhost:4317") == "http://localhost:4317"
    assert normalize_otlp_grpc_endpoint("http://localhost:4317") == "http://localhost:4317"
    assert normalize_otlp_grpc_endpoint("https://collector:4317") == "https://collector:4317"
    assert (
        normalize_otlp_grpc_endpoint("http://localhost:4318/v1/traces") == "http://localhost:4318"
    )
    assert (
        normalize_otlp_grpc_endpoint("http://localhost:4318/v1/metrics") == "http://localhost:4318"
    )


def test_telemetry_batch_config_is_applied_to_export_processors() -> None:
    batching = TelemetryBatchConfig(
        span_max_queue_size=64,
        span_schedule_delay_millis=250.0,
        span_max_export_batch_size=16,
        span_export_timeout_millis=1_000.0,
        metric_export_interval_millis=2_000.0,
        metric_export_timeout_millis=3_000.0,
    )
    span_processor = create_batch_span_processor(ConsoleSpanExporter(), batching)
    metric_reader = create_periodic_metric_reader(ConsoleMetricExporter(), batching)

    try:
        batch_processor = _attribute(span_processor, "_batch_processor")
        assert _attribute(batch_processor, "_max_queue_size") == batching.span_max_queue_size
        assert (
            _attribute(batch_processor, "_schedule_delay_millis")
            == batching.span_schedule_delay_millis
        )
        assert (
            _attribute(batch_processor, "_max_export_batch_size")
            == batching.span_max_export_batch_size
        )
        assert (
            _attribute(batch_processor, "_export_timeout_millis")
            == batching.span_export_timeout_millis
        )
        assert (
            _attribute(metric_reader, "_export_interval_millis")
            == batching.metric_export_interval_millis
        )
        assert (
            _attribute(metric_reader, "_export_timeout_millis")
            == batching.metric_export_timeout_millis
        )
    finally:
        _call_method(span_processor, "shutdown")
        _call_method(metric_reader, "shutdown")


def test_otlp_grpc_channel_options_set_send_and_receive_limits() -> None:
    options = dict(otlp_grpc_channel_options())

    assert options["grpc.max_send_message_length"] == OTLP_GRPC_MAX_MESSAGE_LENGTH_BYTES
    assert options["grpc.max_receive_message_length"] == OTLP_GRPC_MAX_MESSAGE_LENGTH_BYTES


def test_file_telemetry_endpoint_detection() -> None:
    assert is_file_telemetry_endpoint("file:///dev/stderr")
    assert not is_file_telemetry_endpoint("localhost:4317")
    assert not is_file_telemetry_endpoint("http://localhost:4317")


def test_file_telemetry_output_maps_standard_streams() -> None:
    stderr_output = open_file_telemetry_output("file:///dev/stderr")
    stdout_output = open_file_telemetry_output("file://stdout")

    assert stderr_output.stream is sys.stderr
    assert stdout_output.stream is sys.stdout
    assert not stderr_output.should_close
    assert not stdout_output.should_close


def test_file_telemetry_output_writes_local_file(tmp_path: Path) -> None:
    output_path = tmp_path / "otel.jsonl"
    output = open_file_telemetry_output(output_path.as_uri())

    try:
        output.stream.write("telemetry\n")
    finally:
        output.close()

    assert output_path.read_text(encoding="utf-8") == "telemetry\n"


@pytest.mark.parametrize(
    "endpoint",
    [
        "file:./data/otel.log",
        "file:data/otel.log",
        "file://./data/otel.log",
        "file://.\\data\\otel.log",
    ],
)
def test_file_telemetry_output_accepts_relative_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    endpoint: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    output = open_file_telemetry_output(endpoint)

    try:
        output.stream.write("telemetry\n")
    finally:
        output.close()

    assert (tmp_path / "data" / "otel.log").read_text(encoding="utf-8") == "telemetry\n"


def test_backend_logging_uses_official_otel_fields_without_active_span(
    caplog: Any,
) -> None:
    configure_backend_logging("INFO")
    logger = logging.getLogger("narraitor.test.telemetry.no_span")

    with caplog.at_level(logging.INFO, logger=logger.name):
        logger.info("outside span")

    record = caplog.records[-1]
    assert record.__dict__["otelTraceID"] == "0"
    assert record.__dict__["otelSpanID"] == "0"
    assert record.__dict__["otelTraceSampled"] is False


def test_backend_logging_reads_active_span(caplog: Any) -> None:
    configure_backend_logging("INFO")
    logger = logging.getLogger("narraitor.test.telemetry.span")
    trace_id = 0x1234567890ABCDEF1234567890ABCDEF
    span_id = 0x1234567890ABCDEF
    span = NonRecordingSpan(
        SpanContext(
            trace_id=trace_id,
            span_id=span_id,
            is_remote=False,
            trace_flags=TraceFlags(TraceFlags.SAMPLED),
            trace_state=TraceState(),
        )
    )

    with (
        caplog.at_level(logging.INFO, logger=logger.name),
        trace.use_span(span, end_on_exit=False),
    ):
        logger.info("inside span")

    record = caplog.records[-1]
    assert record.__dict__["otelTraceID"] == f"{trace_id:032x}"
    assert record.__dict__["otelSpanID"] == f"{span_id:016x}"
    assert record.__dict__["otelTraceSampled"] is True


def test_backend_logging_writes_debug_file_while_console_level_stays_info(
    tmp_path: Path,
    caplog: Any,
) -> None:
    debug_log = tmp_path / "backend-debug.log"
    configure_backend_logging("INFO", debug_log_file=debug_log)
    logger = logging.getLogger("narraitor.test.telemetry.debug_file")

    with caplog.at_level(logging.DEBUG, logger=logger.name):
        logger.debug("debug-only detail")
        logger.info("info detail")

    assert "debug-only detail" in debug_log.read_text(encoding="utf-8")
    assert "info detail" in debug_log.read_text(encoding="utf-8")
    console_handlers = [
        handler for handler in logging.getLogger().handlers if _is_console_handler(handler)
    ]
    assert console_handlers
    assert all(handler.level >= logging.INFO for handler in console_handlers)


def _single_histogram_data_point(metrics_data: MetricsData) -> ExponentialHistogramDataPoint:
    resource_metrics = metrics_data.resource_metrics
    scope_metrics = resource_metrics[0].scope_metrics
    metric = scope_metrics[0].metrics[0]
    data_point = metric.data.data_points[0]
    assert isinstance(data_point, ExponentialHistogramDataPoint)
    return data_point


def _attribute(target: object, name: str) -> object:
    return getattr(target, name)


def _call_method(target: object, name: str) -> None:
    method = getattr(target, name)
    method()


def _is_console_handler(handler: Handler) -> bool:
    if not isinstance(handler, logging.StreamHandler) or isinstance(handler, logging.FileHandler):
        return False
    stream = cast(logging.StreamHandler[TextIO], handler).stream
    return stream in (sys.stderr, sys.stdout)
