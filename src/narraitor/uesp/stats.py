"""Domain-specific telemetry facades for UESP build code."""

from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Histogram
from opentelemetry.trace import Tracer
from opentelemetry.util.types import Attributes

from narraitor.instrumentation import Observation


@dataclass(frozen=True, slots=True)
class UespBuildCounters:
    """Counters emitted after a UESP build succeeds."""

    pages_parsed: Counter
    chunks_produced: Counter
    chunks_inserted: Counter


class UespBuildObservation(Observation):
    """Observed UESP build with typed result annotations."""

    def __init__(
        self,
        *,
        tracer: Tracer,
        duration: Histogram,
        span_name: str,
        attributes: Attributes,
        counters: UespBuildCounters,
    ) -> None:
        super().__init__(
            tracer=tracer,
            duration=duration,
            span_name=span_name,
            attributes=attributes,
        )
        self._attributes = attributes
        self._build_counters = counters

    def build_result(
        self,
        *,
        pages_parsed: int,
        chunks_produced: int,
        chunks_inserted: int,
    ) -> None:
        self.set_attribute("pages_parsed", pages_parsed)
        self.set_attribute("chunks_produced", chunks_produced)
        self.set_attribute("chunks_inserted", chunks_inserted)
        self.add_counter(
            self._build_counters.pages_parsed,
            pages_parsed,
            attributes=self._attributes,
        )
        self.add_counter(
            self._build_counters.chunks_produced,
            chunks_produced,
            attributes=self._attributes,
        )
        self.add_counter(
            self._build_counters.chunks_inserted,
            chunks_inserted,
            attributes=self._attributes,
        )


class UespIndexObservation(Observation):
    """Observed UESP index build with typed result annotations."""

    def index_result(self, *, vector_status: str, fts_status: str, backlinks_status: str) -> None:
        self.set_attribute("vector_index.status", vector_status)
        self.set_attribute("fts_index.status", fts_status)
        self.set_attribute("backlinks_index.status", backlinks_status)


class UespBuildTelemetry:
    """Observability facade for UESP RAG builds."""

    def __init__(
        self,
        *,
        build_attributes: Attributes = None,
        module_name: str = "narraitor.uesp.ingest",
    ) -> None:
        self._build_attributes = build_attributes or {}
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._build_duration = meter.create_histogram(
            "narraitor.uesp.build.duration",
            unit="s",
            description="Time spent building a UESP RAG index.",
        )
        self._index_duration = meter.create_histogram(
            "narraitor.uesp.index_build.duration",
            unit="s",
            description="Time spent building storage indexes.",
        )
        self._insert_batch_duration = meter.create_histogram(
            "narraitor.uesp.insert_batch.duration",
            unit="s",
            description="Time spent embedding and inserting a chunk batch.",
        )
        self._pages_parsed = meter.create_counter(
            "narraitor.uesp.pages_parsed",
            unit="{page}",
            description="Number of UESP pages parsed for retrieval.",
        )
        self._chunks_produced = meter.create_counter(
            "narraitor.uesp.chunks_produced",
            unit="{chunk}",
            description="Number of UESP chunks produced before embedding.",
        )
        self._chunks_inserted = meter.create_counter(
            "narraitor.uesp.chunks_inserted",
            unit="{chunk}",
            description="Number of embedded UESP chunks inserted into storage.",
        )

    def build(self) -> UespBuildObservation:
        """Observe a full UESP RAG build."""
        return UespBuildObservation(
            tracer=self._tracer,
            duration=self._build_duration,
            span_name="uesp.build_rag",
            attributes=self._build_attributes,
            counters=UespBuildCounters(
                pages_parsed=self._pages_parsed,
                chunks_produced=self._chunks_produced,
                chunks_inserted=self._chunks_inserted,
            ),
        )

    def build_indexes(self) -> UespIndexObservation:
        """Observe storage index builds."""
        return UespIndexObservation(
            tracer=self._tracer,
            duration=self._index_duration,
            span_name="uesp.build_indexes",
            attributes={},
        )

    def embed_insert_batch(self, *, chunk_count: int) -> Observation:
        """Observe one embed-and-insert batch."""
        return Observation(
            tracer=self._tracer,
            duration=self._insert_batch_duration,
            span_name="uesp.embed_insert_batch",
            attributes={"chunk_count": chunk_count},
        )
