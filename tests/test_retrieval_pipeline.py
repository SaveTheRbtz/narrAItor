from collections.abc import Mapping, Sequence

import pytest
from pydantic import ValidationError

from narraitor.retrieval import (
    RerankCandidate,
    RerankResult,
    RetrievalConfig,
    RetrievalError,
    RetrievalPipeline,
)
from narraitor.storage import DocumentChunk, FetchMode, SearchHit, StoredDocument


def test_retrieval_config_rejects_return_limit_larger_than_candidate_limit() -> None:
    with pytest.raises(ValidationError, match="return_limit"):
        RetrievalConfig(candidate_limit=10, return_limit=11)


def test_pipeline_fetches_candidate_limit_and_returns_reranked_return_limit() -> None:
    storage = FakeStorage(candidates=fixture_hits())
    embedder = FakeEmbedder(query_vector=[0.25, 0.75])
    reranker = FakeReranker(
        scores={
            ("alchemy", 0): 0.15,
            ("dragons", 0): 0.95,
            ("dwemer", 0): 0.55,
        }
    )
    pipeline = RetrievalPipeline(storage=storage, embedder=embedder, reranker=reranker)

    results = pipeline.search(
        "Which passage is about dragons?",
        RetrievalConfig(
            mode=FetchMode.HYBRID,
            candidate_limit=3,
            return_limit=2,
            hybrid_alpha=0.25,
        ),
    )

    assert storage.hybrid_calls == [("Which passage is about dragons?", [0.25, 0.75], 3, 0.25)]
    assert embedder.queries == ["Which passage is about dragons?"]
    assert reranker.candidate_keys == [("alchemy", 0), ("dragons", 0), ("dwemer", 0)]
    assert reranker.candidate_texts == [
        "Context for Alchemy\n\nAlchemy shops sell potions and healing ingredients.",
        "Context for Dragons\n\nDragons breathe fire and nest in mountain lairs.",
        "Context for Dwemer\n\nDwemer ruins contain ancient machines.",
    ]
    assert [(result.hit.document_id, result.relevance_probability) for result in results] == [
        ("dragons", 0.95),
        ("dwemer", 0.55),
    ]


def test_pipeline_bm25_mode_does_not_embed_query() -> None:
    storage = FakeStorage(candidates=fixture_hits())
    pipeline = RetrievalPipeline(
        storage=storage,
        embedder=FakeEmbedder(query_vector=[0.0], fail_on_query=True),
        reranker=FakeReranker(
            scores={
                ("alchemy", 0): 0.7,
                ("dragons", 0): 0.2,
                ("dwemer", 0): 0.1,
            }
        ),
    )

    results = pipeline.search(
        "potion ingredients",
        RetrievalConfig(mode=FetchMode.BM25, candidate_limit=2, return_limit=1),
    )

    assert storage.bm25_calls == [("potion ingredients", 2)]
    assert [result.hit.document_id for result in results] == ["alchemy"]


def test_pipeline_rejects_empty_query() -> None:
    pipeline = RetrievalPipeline(
        storage=FakeStorage(candidates=[]),
        embedder=FakeEmbedder(query_vector=[0.0]),
        reranker=FakeReranker(scores={}),
    )

    with pytest.raises(RetrievalError, match="query"):
        pipeline.search(" ", RetrievalConfig())


def fixture_hits() -> list[SearchHit]:
    return [
        search_hit("alchemy", "Alchemy shops sell potions and healing ingredients."),
        search_hit("dragons", "Dragons breathe fire and nest in mountain lairs."),
        search_hit("dwemer", "Dwemer ruins contain ancient machines."),
    ]


def search_hit(document_id: str, text: str) -> SearchHit:
    return SearchHit(
        document_id=document_id,
        chunk_index=0,
        source="fixture",
        source_uri=f"fixture://{document_id}",
        title=document_id.title(),
        section_path=[],
        text=text,
        augmented_text=f"Context for {document_id.title()}\n\n{text}",
    )


class FakeStorage:
    def __init__(self, *, candidates: list[SearchHit]) -> None:
        self._candidates = candidates
        self.vector_calls: list[tuple[list[float], int]] = []
        self.bm25_calls: list[tuple[str, int]] = []
        self.hybrid_calls: list[tuple[str, list[float], int, float]] = []

    def search_vector(self, vector: Sequence[float], limit: int) -> list[SearchHit]:
        self.vector_calls.append((list(vector), limit))
        return self._candidates[:limit]

    def search_bm25(self, query: str, limit: int) -> list[SearchHit]:
        self.bm25_calls.append((query, limit))
        return self._candidates[:limit]

    def search_hybrid(
        self,
        query: str,
        vector: Sequence[float],
        limit: int,
        *,
        alpha: float = 0.5,
    ) -> list[SearchHit]:
        self.hybrid_calls.append((query, list(vector), limit, alpha))
        return self._candidates[:limit]

    def get_chunk(self, document_id: str, chunk_index: int) -> DocumentChunk | None:
        del document_id, chunk_index
        return None

    def get_document(self, document_id: str, *, backlinks_limit: int = 10) -> StoredDocument | None:
        del document_id, backlinks_limit
        return None


class FakeEmbedder:
    def __init__(self, *, query_vector: list[float], fail_on_query: bool = False) -> None:
        self._query_vector = query_vector
        self._fail_on_query = fail_on_query
        self.queries: list[str] = []

    @property
    def dimension(self) -> int:
        return len(self._query_vector)

    def embed_query(self, query: str) -> list[float]:
        if self._fail_on_query:
            raise AssertionError("query should not have been embedded")

        self.queries.append(query)
        return self._query_vector

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.0] * self.dimension for _text in texts]


class FakeReranker:
    def __init__(self, *, scores: Mapping[tuple[str, int], float]) -> None:
        self._scores = scores
        self.candidate_keys: list[tuple[str, int]] = []
        self.candidate_texts: list[str] = []

    def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
    ) -> list[RerankResult]:
        del query
        self.candidate_keys = [
            (candidate.document_id, candidate.chunk_index) for candidate in candidates
        ]
        self.candidate_texts = [candidate.text for candidate in candidates]
        results = [
            RerankResult(
                candidate=candidate,
                relevance_probability=self._scores[(candidate.document_id, candidate.chunk_index)],
            )
            for candidate in candidates
        ]
        return sorted(results, key=lambda result: result.relevance_probability, reverse=True)
