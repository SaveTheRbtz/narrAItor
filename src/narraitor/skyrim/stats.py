"""Telemetry facade for backend-side Skyrim event accumulation."""

from typing import Protocol

from opentelemetry import metrics, trace
from opentelemetry.metrics import Histogram
from opentelemetry.trace import Tracer
from opentelemetry.util.types import AttributeValue

from narraitor.instrumentation import Observation, attributes
from narraitor.skyrim.models import SkyrimEventSubmissionRequest, SkyrimNarrationPollRequest


class SkyrimEventTelemetryProtocol(Protocol):
    """Telemetry surface used by the Skyrim event accumulator."""

    def submit(self, request: SkyrimEventSubmissionRequest) -> Observation: ...

    def poll(self, request: SkyrimNarrationPollRequest) -> Observation: ...

    def record_event(self, request: SkyrimEventSubmissionRequest) -> None: ...

    def record_triggered(
        self,
        request: SkyrimEventSubmissionRequest | SkyrimNarrationPollRequest,
        *,
        event_count: int,
    ) -> None: ...

    def record_tail_compaction(self) -> None: ...


class SkyrimEventTelemetry:
    """Observability facade for Skyrim event intake and narration gating."""

    def __init__(self, module_name: str = "narraitor.skyrim.events") -> None:
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._submit_duration = meter.create_histogram(
            "narraitor.skyrim.event_submit.duration",
            unit="s",
            description="Time spent accepting and gating one Skyrim event.",
        )
        self._poll_duration = meter.create_histogram(
            "narraitor.skyrim.narration_poll.duration",
            unit="s",
            description="Time spent deciding whether a Skyrim narration turn is ready.",
        )
        self._events = meter.create_counter(
            "narraitor.skyrim.events",
            unit="{event}",
            description="Skyrim events accepted by the backend.",
        )
        self._triggers = meter.create_counter(
            "narraitor.skyrim.narration_triggers",
            unit="{request}",
            description="Narration requests triggered from Skyrim event intake.",
        )
        self._tail_compactions = meter.create_counter(
            "narraitor.skyrim.tail_compactions",
            unit="{compaction}",
            description="Backend event tail truncations after a successful narration response.",
        )

    def submit(self, request: SkyrimEventSubmissionRequest) -> Observation:
        """Observe one Skyrim event submission."""
        return CorrelatedSkyrimObservation(
            tracer=self._tracer,
            duration=self._submit_duration,
            span_name="skyrim.event_submit",
            attributes=_event_metric_attributes(request),
            span_attributes=_event_span_attributes(request),
        )

    def poll(self, request: SkyrimNarrationPollRequest) -> Observation:
        """Observe one Skyrim narration poll."""
        return Observation(
            tracer=self._tracer,
            duration=self._poll_duration,
            span_name="skyrim.narration_poll",
            attributes=attributes({"session_id": request.session_id}),
        )

    def record_event(self, request: SkyrimEventSubmissionRequest) -> None:
        """Record that one event entered the backend tail."""
        self._events.add(1, attributes=_event_metric_attributes(request))

    def record_triggered(
        self,
        request: SkyrimEventSubmissionRequest | SkyrimNarrationPollRequest,
        *,
        event_count: int,
    ) -> None:
        """Record that this event triggered a narration request."""
        self._triggers.add(
            1,
            attributes={**_trigger_metric_attributes(request), "event_count": event_count},
        )

    def record_tail_compaction(self) -> None:
        """Record that the backend event tail was truncated after narration."""
        self._tail_compactions.add(1)


class CorrelatedSkyrimObservation(Observation):
    """Observation that adds high-cardinality event identifiers to spans only."""

    def __init__(
        self,
        *,
        tracer: Tracer,
        duration: Histogram,
        span_name: str,
        attributes: dict[str, AttributeValue],
        span_attributes: dict[str, AttributeValue],
    ) -> None:
        super().__init__(
            tracer=tracer,
            duration=duration,
            span_name=span_name,
            attributes=attributes,
        )
        self._span_attributes = span_attributes

    def __enter__(self) -> CorrelatedSkyrimObservation:
        observation = super().__enter__()
        for name, value in self._span_attributes.items():
            observation.set_attribute(name, value)
        return self


def _event_metric_attributes(request: SkyrimEventSubmissionRequest) -> dict[str, AttributeValue]:
    return attributes(
        {
            "event_type": request.event.type,
            "event_source": request.event.source,
            "event_scope": request.event.scope,
        }
    )


def _event_span_attributes(request: SkyrimEventSubmissionRequest) -> dict[str, AttributeValue]:
    return attributes(
        {
            "session_id": request.session_id,
            "save_id": request.save_id,
            "location": request.location,
            "game_time": request.game_time,
            "search_text_length": len(request.event.search_text),
        }
    )


def _trigger_metric_attributes(
    request: SkyrimEventSubmissionRequest | SkyrimNarrationPollRequest,
) -> dict[str, AttributeValue]:
    if isinstance(request, SkyrimEventSubmissionRequest):
        return _event_metric_attributes(request)
    return attributes({"event_type": "poll", "event_source": "backend", "event_scope": "session"})
