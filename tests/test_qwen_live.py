from collections.abc import Sequence

import numpy as np

from narraitor.retrieval import (
    QWEN_EMBEDDING_DIMENSION,
    QwenReranker,
    QwenTextEmbedder,
    RerankCandidate,
)

EXPECTED_RERANK_RESULT_COUNT = 2


def test_qwen_live_models_rank_the_relevant_passage(
    live_qwen_embedder: QwenTextEmbedder,
    live_qwen_reranker: QwenReranker,
) -> None:
    query = "Which passage is about dragons?"
    candidates = [
        RerankCandidate(
            document_id="alchemy",
            chunk_index=0,
            text="Alchemy shops sell potions, salts, and healing ingredients.",
        ),
        RerankCandidate(
            document_id="dragons",
            chunk_index=0,
            text="Dragons breathe fire, attack travelers, and nest in mountain lairs.",
        ),
    ]

    query_embedding = live_qwen_embedder.embed_query(query)
    document_embeddings = live_qwen_embedder.embed_documents(
        [candidate.text for candidate in candidates]
    )
    embedding_scores = [
        _cosine_similarity(query_embedding, document_embedding)
        for document_embedding in document_embeddings
    ]

    results = live_qwen_reranker.rerank("Which passage is about dragons?", candidates)

    assert len(query_embedding) == QWEN_EMBEDDING_DIMENSION
    assert [len(document) for document in document_embeddings] == [
        QWEN_EMBEDDING_DIMENSION,
        QWEN_EMBEDDING_DIMENSION,
    ]
    assert _best_document_id(candidates, embedding_scores) == "dragons"
    assert len(results) == EXPECTED_RERANK_RESULT_COUNT
    assert [result.candidate.document_id for result in results] == ["dragons", "alchemy"]
    assert results[0].relevance_probability > results[1].relevance_probability


def _best_document_id(candidates: Sequence[RerankCandidate], scores: Sequence[float]) -> str:
    best_index = max(range(len(scores)), key=scores.__getitem__)
    return candidates[best_index].document_id


def _cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    return float(np.dot(left, right))
