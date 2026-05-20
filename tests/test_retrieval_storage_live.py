from pathlib import Path

from narraitor.retrieval import (
    ChunkDraft,
    EmbeddingIngestor,
    QwenReranker,
    QwenTextEmbedder,
    RetrievalConfig,
    RetrievalPipeline,
)
from narraitor.storage import FetchMode, StorageConfig, StorageEngine


def test_qwen_embeddings_round_trip_through_storage_search(
    tmp_path: Path,
    live_qwen_embedder: QwenTextEmbedder,
    live_qwen_reranker: QwenReranker,
) -> None:
    drafts = [
        ChunkDraft(
            document_id="alchemy",
            chunk_index=0,
            source="fixture",
            title="Alchemy",
            text="Alchemy shops sell potions, salts, and healing ingredients.",
            augmented_text=(
                "Title: Alchemy\n\nAlchemy shops sell potions, salts, and healing ingredients."
            ),
        ),
        ChunkDraft(
            document_id="dragons",
            chunk_index=0,
            source="fixture",
            title="Dragons",
            text="Dragons breathe fire, attack travelers, and nest in mountain lairs.",
            augmented_text=(
                "Title: Dragons\n\n"
                "Dragons breathe fire, attack travelers, and nest in mountain lairs."
            ),
        ),
    ]
    chunks = EmbeddingIngestor(live_qwen_embedder).embed_chunks(drafts)
    config = StorageConfig(
        duckdb_path=tmp_path / "narraitor.duckdb",
        lance_dir=tmp_path / "lance",
        embedding_dimension=live_qwen_embedder.dimension,
    )

    with StorageEngine(config) as engine:
        engine.initialize(reset=True)
        engine.add_chunks(chunks)

        results = RetrievalPipeline(
            storage=engine,
            embedder=live_qwen_embedder,
            reranker=live_qwen_reranker,
        ).search(
            "Which passage is about dragons?",
            RetrievalConfig(mode=FetchMode.VECTOR, candidate_limit=2, return_limit=1),
        )

    assert [result.hit.document_id for result in results] == ["dragons"]
    assert results[0].relevance_probability > 0.0
