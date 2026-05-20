"""Domain-specific telemetry facades for storage code."""

from types import TracebackType
from typing import Protocol, Self

from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Histogram
from opentelemetry.trace import Tracer
from opentelemetry.util.types import Attributes

from narraitor.instrumentation import Observation


class StorageBacklinksObservationProtocol(Protocol):
    """Observed backlink lookup surface used by the storage engine."""

    def __enter__(self) -> Self: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None: ...

    def backlinks_found(self, count: int) -> None: ...


class StorageTelemetryProtocol(Protocol):
    """Telemetry surface used by the storage engine."""

    def document_backlinks(
        self,
        *,
        document_id_length: int,
        backlinks_limit: int,
    ) -> StorageBacklinksObservationProtocol: ...


class StorageBacklinksObservation(Observation):
    """Observed document backlink lookup with typed result annotations."""

    def __init__(
        self,
        *,
        tracer: Tracer,
        duration: Histogram,
        span_name: str,
        attributes: Attributes,
        backlinks_returned: Counter,
    ) -> None:
        super().__init__(
            tracer=tracer,
            duration=duration,
            span_name=span_name,
            attributes=attributes,
        )
        self._backlinks_returned = backlinks_returned
        self._attributes = attributes

    def backlinks_found(self, count: int) -> None:
        self.set_attribute("backlinks_found", count)
        self.add_counter(self._backlinks_returned, count, attributes=self._attributes)


class StorageTelemetry:
    """Observability facade for storage operations."""

    def __init__(self, module_name: str = "narraitor.storage.engine") -> None:
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._backlinks_duration = meter.create_histogram(
            "narraitor.storage.backlinks.duration",
            unit="s",
            description="Time spent loading document backlink chunks.",
        )
        self._backlinks_returned = meter.create_counter(
            "narraitor.storage.backlinks_returned",
            unit="{chunk}",
            description="Number of backlink chunks returned by document point gets.",
        )

    def document_backlinks(
        self,
        *,
        document_id_length: int,
        backlinks_limit: int,
    ) -> StorageBacklinksObservation:
        """Observe a document backlink lookup."""
        return StorageBacklinksObservation(
            tracer=self._tracer,
            duration=self._backlinks_duration,
            span_name="storage.document_backlinks",
            attributes={
                "document_id_length": document_id_length,
                "backlinks_limit": backlinks_limit,
            },
            backlinks_returned=self._backlinks_returned,
        )
