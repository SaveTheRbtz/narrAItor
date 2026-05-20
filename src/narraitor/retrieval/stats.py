"""Domain-specific telemetry facades for retrieval code."""

from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry.metrics import Counter, Histogram
from opentelemetry.trace import Tracer
from opentelemetry.util.types import Attributes

from narraitor.instrumentation import CounterIncrement, Observation, attributes
from narraitor.retrieval.models import EmbeddingConfig, RerankerConfig


@dataclass(frozen=True, slots=True)
class SearchResultCounter:
    """Counter state for final retrieval results."""

    counter: Counter
    attributes: Attributes


class QwenEmbedderTelemetry:
    """Observability facade for a configured Qwen embedder instance."""

    def __init__(
        self,
        config: EmbeddingConfig,
        *,
        module_name: str = "narraitor.retrieval.qwen",
    ) -> None:
        self._base_attributes = attributes(
            {
                "model": config.model_name_or_path,
                "device": config.device,
                "dimension": config.dimension,
                "batch_size": config.batch_size,
                "max_sequence_length": config.max_sequence_length,
                "model_type": "sentence_transformer",
            }
        )
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._model_load_duration = meter.create_histogram(
            "narraitor.retrieval.model_load.duration",
            unit="s",
            description="Time spent loading retrieval models.",
        )
        self._embed_query_duration = meter.create_histogram(
            "narraitor.retrieval.embed_query.duration",
            unit="s",
            description="Time spent embedding a query.",
        )
        self._embed_documents_duration = meter.create_histogram(
            "narraitor.retrieval.embed_documents.duration",
            unit="s",
            description="Time spent embedding document text batches.",
        )
        self._embedded_texts = meter.create_counter(
            "narraitor.retrieval.embedded_texts",
            unit="{text}",
            description="Number of texts embedded.",
        )

    def load_model(self) -> Observation:
        """Observe embedder model loading."""
        return self._observe(
            duration=self._model_load_duration,
            span_name="qwen.load_embedder",
        )

    def embed_query(self) -> Observation:
        """Observe query embedding."""
        return self._observe(
            duration=self._embed_query_duration,
            span_name="qwen.embed_query",
            attributes={"text_count": 1},
            counters=[CounterIncrement(self._embedded_texts, 1)],
        )

    def embed_documents(self, *, text_count: int) -> Observation:
        """Observe document/passage embedding."""
        return self._observe(
            duration=self._embed_documents_duration,
            span_name="qwen.embed_documents",
            attributes={"text_count": text_count},
            counters=[CounterIncrement(self._embedded_texts, text_count)],
        )

    def _observe(
        self,
        *,
        duration: Histogram,
        span_name: str,
        attributes: Attributes | None = None,
        counters: list[CounterIncrement] | None = None,
    ) -> Observation:
        merged_attributes = dict(self._base_attributes)
        if attributes is not None:
            merged_attributes.update(attributes)
        return Observation(
            tracer=self._tracer,
            duration=duration,
            span_name=span_name,
            attributes=merged_attributes,
            counters=counters or (),
        )


class QwenRerankerTelemetry:
    """Observability facade for a configured Qwen reranker instance."""

    def __init__(
        self,
        config: RerankerConfig,
        *,
        module_name: str = "narraitor.retrieval.qwen",
    ) -> None:
        self._base_attributes = attributes(
            {
                "model": config.model_name_or_path,
                "device": config.device,
                "batch_size": config.batch_size,
                "model_type": "cross_encoder",
                "score_mode": config.score_mode,
            }
        )
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._model_load_duration = meter.create_histogram(
            "narraitor.retrieval.model_load.duration",
            unit="s",
            description="Time spent loading retrieval models.",
        )
        self._rerank_duration = meter.create_histogram(
            "narraitor.retrieval.rerank.duration",
            unit="s",
            description="Time spent reranking candidate batches.",
        )
        self._reranked_candidates = meter.create_counter(
            "narraitor.retrieval.reranked_candidates",
            unit="{candidate}",
            description="Number of rerank candidates scored.",
        )

    def load_model(self) -> Observation:
        """Observe reranker model loading."""
        return self._observe(
            duration=self._model_load_duration,
            span_name="qwen.load_reranker",
        )

    def rerank(self, *, candidate_count: int) -> Observation:
        """Observe reranking."""
        return self._observe(
            duration=self._rerank_duration,
            span_name="qwen.rerank",
            attributes={"candidate_count": candidate_count},
            counters=[CounterIncrement(self._reranked_candidates, candidate_count)],
        )

    def _observe(
        self,
        *,
        duration: Histogram,
        span_name: str,
        attributes: Attributes | None = None,
        counters: list[CounterIncrement] | None = None,
    ) -> Observation:
        merged_attributes = dict(self._base_attributes)
        if attributes is not None:
            merged_attributes.update(attributes)
        return Observation(
            tracer=self._tracer,
            duration=duration,
            span_name=span_name,
            attributes=merged_attributes,
            counters=counters or (),
        )


class RetrievalSearchObservation(Observation):
    """Observed retrieval search with typed result annotations."""

    def __init__(
        self,
        *,
        tracer: Tracer,
        duration: Histogram,
        span_name: str,
        attributes: Attributes,
        search_results: SearchResultCounter,
    ) -> None:
        super().__init__(
            tracer=tracer,
            duration=duration,
            span_name=span_name,
            attributes=attributes,
        )
        self._search_results = search_results

    def candidates_found(self, count: int) -> None:
        self.set_attribute("candidate_count", count)

    def results_returned(self, count: int) -> None:
        self.set_attribute("result_count", count)
        self.add_counter(
            self._search_results.counter,
            count,
            attributes=self._search_results.attributes,
        )


class CandidateSearchObservation(Observation):
    """Observed candidate search with typed result annotations."""

    def candidates_found(self, count: int) -> None:
        self.set_attribute("candidate_count", count)


class RetrievalPipelineTelemetry:
    """Observability facade for query-time retrieval."""

    def __init__(self, module_name: str = "narraitor.retrieval.pipeline") -> None:
        self._tracer = trace.get_tracer(module_name)
        meter = metrics.get_meter(module_name)
        self._search_duration = meter.create_histogram(
            "narraitor.retrieval.search.duration",
            unit="s",
            description="Time spent in the retrieval pipeline.",
        )
        self._candidate_search_duration = meter.create_histogram(
            "narraitor.retrieval.candidate_search.duration",
            unit="s",
            description="Time spent fetching storage candidates.",
        )
        self._search_results = meter.create_counter(
            "narraitor.retrieval.search_results",
            unit="{result}",
            description="Number of final retrieval results returned.",
        )

    def search(
        self,
        *,
        mode: str,
        candidate_limit: int,
        return_limit: int,
        query_length: int,
    ) -> RetrievalSearchObservation:
        """Observe a full retrieval pipeline search."""
        search_attributes = attributes(
            {
                "mode": mode,
                "candidate_limit": candidate_limit,
                "return_limit": return_limit,
                "query_length": query_length,
            }
        )
        return RetrievalSearchObservation(
            tracer=self._tracer,
            duration=self._search_duration,
            span_name="retrieval.search",
            attributes=search_attributes,
            search_results=SearchResultCounter(
                counter=self._search_results,
                attributes=search_attributes,
            ),
        )

    def candidate_search(
        self,
        *,
        mode: str,
        candidate_limit: int,
    ) -> CandidateSearchObservation:
        """Observe candidate fetch from storage."""
        return CandidateSearchObservation(
            tracer=self._tracer,
            duration=self._candidate_search_duration,
            span_name="retrieval.search_candidates",
            attributes={
                "mode": mode,
                "candidate_limit": candidate_limit,
            },
        )
