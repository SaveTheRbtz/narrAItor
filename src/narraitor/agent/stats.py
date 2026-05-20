"""Domain-specific telemetry facade for narrator backend code."""

from typing import Literal, Protocol

from opentelemetry import metrics, trace
from opentelemetry.metrics import Histogram
from opentelemetry.trace import Tracer
from opentelemetry.util.types import AttributeValue

from narraitor.agent.models import NarrationRequest
from narraitor.instrumentation import Observation, attributes

type AgentErrorStage = Literal["agent_run", "context_compaction", "voiceover"]


class AgentTelemetryProtocol(Protocol):
    """Telemetry surface used by the narrator backend."""

    def narration_request(self, request: NarrationRequest, *, run_id: str) -> Observation: ...

    def rag_prefetch(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        query_length: int,
    ) -> Observation: ...

    def scratch_session(self, request: NarrationRequest, *, run_id: str) -> Observation: ...

    def agent_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        model: str,
        max_turns: int,
    ) -> Observation: ...

    def context_commit(self, request: NarrationRequest, *, run_id: str) -> Observation: ...

    def context_compaction(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        forced: bool,
    ) -> Observation: ...

    def voiceover(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        text_chars: int,
    ) -> Observation: ...

    def record_success(self, request: NarrationRequest, *, output_chars: int) -> None: ...

    def record_error(self, request: NarrationRequest, *, stage: AgentErrorStage) -> None: ...

    def record_context_compaction(self, request: NarrationRequest, *, forced: bool) -> None: ...

    def record_voiceover(self, request: NarrationRequest, *, size_bytes: int) -> None: ...


class AgentTelemetry:
    """Observability facade for agent narration operations."""

    def __init__(self, module_name: str = "narraitor.agent") -> None:
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._stage_duration = meter.create_histogram(
            "narraitor.agent.stage.duration",
            unit="s",
            description="Time spent in narrator backend stages.",
        )
        self._requests = meter.create_counter(
            "narraitor.agent.requests",
            unit="{request}",
            description="Narration requests completed by outcome.",
        )
        self._events_processed = meter.create_counter(
            "narraitor.agent.events_processed",
            unit="{event}",
            description="Gameplay events included in successful narration requests.",
        )
        self._context_compactions = meter.create_counter(
            "narraitor.agent.context_compactions",
            unit="{compaction}",
            description="Canonical context compactions performed by the narrator backend.",
        )
        self._voiceover_bytes = meter.create_counter(
            "narraitor.agent.voiceover_bytes",
            unit="By",
            description="Voice-over WAV bytes generated for narration responses.",
        )
        self._response_chars = meter.create_histogram(
            "narraitor.agent.response_chars",
            unit="{char}",
            description="Narrator response text length.",
        )

    def narration_request(self, request: NarrationRequest, *, run_id: str) -> Observation:
        """Observe the full narration service request including voiceover."""
        return self._observe("agent.narration_request", request, run_id=run_id, stage="request")

    def rag_prefetch(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        query_length: int,
    ) -> Observation:
        """Observe scratch-only automatic RAG prefetch."""
        return self._observe(
            "agent.rag_prefetch",
            request,
            run_id=run_id,
            stage="rag_prefetch",
            extra_metric_attributes={"query_length": query_length},
        )

    def scratch_session(self, request: NarrationRequest, *, run_id: str) -> Observation:
        """Observe canonical context loading into a scratch session."""
        return self._observe(
            "agent.scratch_session",
            request,
            run_id=run_id,
            stage="scratch_session",
        )

    def agent_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        model: str,
        max_turns: int,
    ) -> Observation:
        """Observe the OpenAI Agents SDK run."""
        return self._observe(
            "agent.run",
            request,
            run_id=run_id,
            stage="agent_run",
            extra_metric_attributes={"model": model, "max_turns": max_turns},
        )

    def context_commit(self, request: NarrationRequest, *, run_id: str) -> Observation:
        """Observe durable canonical context commit."""
        return self._observe(
            "agent.context_commit",
            request,
            run_id=run_id,
            stage="context_commit",
        )

    def context_compaction(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        forced: bool,
    ) -> Observation:
        """Observe canonical context compaction."""
        return self._observe(
            "agent.context_compaction",
            request,
            run_id=run_id,
            stage="context_compaction",
            extra_metric_attributes={"forced": forced},
        )

    def voiceover(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        text_chars: int,
    ) -> Observation:
        """Observe text-to-speech WAV generation."""
        return self._observe(
            "agent.voiceover",
            request,
            run_id=run_id,
            stage="voiceover",
            extra_metric_attributes={"text_chars": text_chars},
        )

    def record_success(self, request: NarrationRequest, *, output_chars: int) -> None:
        """Record a successful narration request."""
        metric_attributes = _request_metric_attributes(request)
        self._requests.add(1, attributes={**metric_attributes, "outcome": "success"})
        self._events_processed.add(len(request.events), attributes=metric_attributes)
        self._response_chars.record(output_chars, attributes=metric_attributes)

    def record_error(self, request: NarrationRequest, *, stage: AgentErrorStage) -> None:
        """Record a failed narration request."""
        self._requests.add(
            1,
            attributes={**_request_metric_attributes(request), "outcome": "error", "stage": stage},
        )

    def record_context_compaction(self, request: NarrationRequest, *, forced: bool) -> None:
        """Record a successful canonical context compaction."""
        self._context_compactions.add(
            1,
            attributes={**_request_metric_attributes(request), "forced": forced},
        )

    def record_voiceover(self, request: NarrationRequest, *, size_bytes: int) -> None:
        """Record generated voice-over bytes."""
        self._voiceover_bytes.add(size_bytes, attributes=_request_metric_attributes(request))

    def _observe(
        self,
        span_name: str,
        request: NarrationRequest,
        *,
        run_id: str,
        stage: str,
        extra_metric_attributes: dict[str, AttributeValue] | None = None,
    ) -> Observation:
        metric_attributes = {**_request_metric_attributes(request), "stage": stage}
        if extra_metric_attributes is not None:
            metric_attributes.update(extra_metric_attributes)
        return CorrelatedObservation(
            tracer=self._tracer,
            duration=self._stage_duration,
            span_name=span_name,
            attributes=metric_attributes,
            span_attributes=_request_span_attributes(request, run_id=run_id),
        )


class CorrelatedObservation(Observation):
    """Observation that keeps high-cardinality correlation data on spans only."""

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

    def __enter__(self) -> CorrelatedObservation:
        observation = super().__enter__()
        for name, value in self._span_attributes.items():
            observation.set_attribute(name, value)
        return self


def _request_metric_attributes(request: NarrationRequest) -> dict[str, AttributeValue]:
    return attributes(
        {
            "event_count": len(request.events),
            "context_type": request.context_type,
            "latest_event_type": request.events[-1].type,
            "max_output_chars": request.max_output_chars,
        }
    )


def _request_span_attributes(
    request: NarrationRequest,
    *,
    run_id: str,
) -> dict[str, AttributeValue]:
    return attributes(
        {
            "run_id": run_id,
            "session_id": request.session_id,
            "save_id": request.save_id,
            "location": request.location,
            "game_time": request.game_time,
            "event_time": request.event_time.isoformat(),
        }
    )
