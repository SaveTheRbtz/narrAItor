"""Retrieval orchestration over storage, embedding, and reranking."""

from __future__ import annotations

from typing import Self

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from narraitor.retrieval.errors import RetrievalError
from narraitor.retrieval.models import RerankCandidate
from narraitor.retrieval.protocols import TextEmbedder, TextReranker
from narraitor.retrieval.stats import RetrievalPipelineTelemetry
from narraitor.storage import FetchMode, ReadOnlyStorage, SearchHit


class RetrievalConfig(BaseModel):
    """Query-time retrieval fanout and final result limits."""

    model_config = ConfigDict(frozen=True)

    mode: FetchMode = FetchMode.HYBRID
    candidate_limit: PositiveInt = 100
    return_limit: PositiveInt = 10
    hybrid_alpha: float = Field(default=0.5, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_return_limit(self) -> Self:
        """The final reranked result count cannot exceed the candidate fanout."""
        if self.return_limit > self.candidate_limit:
            raise ValueError("return_limit must be less than or equal to candidate_limit.")
        return self


class RetrievalHit(BaseModel):
    """A storage hit with reranker relevance attached by the retrieval pipeline."""

    model_config = ConfigDict(frozen=True)

    hit: SearchHit
    relevance_probability: float = Field(ge=0.0, le=1.0)


class RetrievalPipeline:
    """High-level retrieval pipeline for query embedding, candidate search, and reranking."""

    def __init__(
        self,
        *,
        storage: ReadOnlyStorage,
        embedder: TextEmbedder,
        reranker: TextReranker,
        telemetry: RetrievalPipelineTelemetry | None = None,
    ) -> None:
        self._storage = storage
        self._embedder = embedder
        self._reranker = reranker
        self._telemetry = telemetry or RetrievalPipelineTelemetry()

    def search(self, query: str, config: RetrievalConfig) -> list[RetrievalHit]:
        """Fetch storage candidates, rerank them, and return the requested final count."""
        _validate_query(query)
        with self._telemetry.search(
            mode=config.mode.value,
            candidate_limit=config.candidate_limit,
            return_limit=config.return_limit,
            query_length=len(query),
        ) as observation:
            candidates = self._search_candidates(query, config)
            observation.candidates_found(len(candidates))
            if not candidates:
                results: list[RetrievalHit] = []
            else:
                hits_by_key = {_hit_key(hit): hit for hit in candidates}
                rerank_results = self._reranker.rerank(
                    query,
                    [
                        RerankCandidate(
                            document_id=hit.document_id,
                            chunk_index=hit.chunk_index,
                            text=hit.augmented_text,
                        )
                        for hit in candidates
                    ],
                )
                results = [
                    RetrievalHit(
                        hit=hits_by_key[_candidate_key(result.candidate)],
                        relevance_probability=result.relevance_probability,
                    )
                    for result in rerank_results[: config.return_limit]
                ]
            observation.results_returned(len(results))

        return results

    def _search_candidates(self, query: str, config: RetrievalConfig) -> list[SearchHit]:
        with self._telemetry.candidate_search(
            mode=config.mode.value,
            candidate_limit=config.candidate_limit,
        ) as observation:
            match config.mode:
                case FetchMode.BM25:
                    results = self._storage.search_bm25(query, limit=config.candidate_limit)
                case FetchMode.VECTOR:
                    query_vector = self._embedder.embed_query(query)
                    results = self._storage.search_vector(
                        query_vector,
                        limit=config.candidate_limit,
                    )
                case FetchMode.HYBRID:
                    query_vector = self._embedder.embed_query(query)
                    results = self._storage.search_hybrid(
                        query,
                        query_vector,
                        limit=config.candidate_limit,
                        alpha=config.hybrid_alpha,
                    )
            observation.candidates_found(len(results))

        return results


def _validate_query(query: str) -> None:
    if query.strip() == "":
        raise RetrievalError("query must not be empty.")


def _hit_key(hit: SearchHit) -> tuple[str, int]:
    return hit.document_id, hit.chunk_index


def _candidate_key(candidate: RerankCandidate) -> tuple[str, int]:
    return candidate.document_id, candidate.chunk_index
