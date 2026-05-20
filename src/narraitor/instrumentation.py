"""Small observability primitives used by domain-specific telemetry facades."""

from collections.abc import Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from time import perf_counter
from types import TracebackType
from typing import Self

from opentelemetry.metrics import Counter, Histogram
from opentelemetry.trace import Span, Tracer
from opentelemetry.util.types import Attributes, AttributeValue


@dataclass(frozen=True, slots=True)
class CounterIncrement:
    """Counter update recorded after an observed operation succeeds."""

    counter: Counter
    value: int
    attributes: Attributes | None = None


class Observation:
    """Context manager that records a span, duration, and optional counters."""

    def __init__(
        self,
        *,
        tracer: Tracer,
        duration: Histogram,
        span_name: str,
        attributes: Attributes,
        counters: Sequence[CounterIncrement] = (),
    ) -> None:
        self._tracer = tracer
        self._duration = duration
        self._span_name = span_name
        self._attributes = attributes
        self._counters = list(counters)
        self._span_context: AbstractContextManager[Span] | None = None
        self._span: Span | None = None
        self._started_at: float | None = None

    def __enter__(self) -> Self:
        self._started_at = perf_counter()
        self._span_context = self._tracer.start_as_current_span(
            self._span_name,
            attributes=self._attributes,
        )
        self._span = self._span_context.__enter__()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> bool | None:
        if self._started_at is not None:
            self._duration.record(perf_counter() - self._started_at, attributes=self._attributes)
        if exc_type is None:
            for increment in self._counters:
                increment.counter.add(
                    increment.value,
                    attributes=increment.attributes or self._attributes,
                )
        if self._span_context is None:
            return None
        return self._span_context.__exit__(exc_type, exc, traceback)

    def set_attribute(self, name: str, value: AttributeValue) -> None:
        """Attach an operation-specific attribute to the active span."""
        if self._span is not None:
            self._span.set_attribute(name, value)

    def add_counter(
        self,
        counter: Counter,
        value: int,
        *,
        attributes: Attributes | None = None,
    ) -> None:
        """Record a counter update when this observation exits successfully."""
        self._counters.append(
            CounterIncrement(
                counter=counter,
                value=value,
                attributes=attributes,
            )
        )


def attributes(items: Mapping[str, AttributeValue | None]) -> dict[str, AttributeValue]:
    """Drop unset attributes while preserving OpenTelemetry-compatible values."""
    return {key: value for key, value in items.items() if value is not None}
