from pathlib import Path

import pytest

from narraitor.retrieval import EmbeddingConfig, QwenReranker, QwenTextEmbedder, RerankerConfig

EMBEDDING_SNAPSHOT = Path(
    r"C:\Users\savet\.cache\huggingface\hub\models--Qwen--Qwen3-Embedding-0.6B"
    r"\snapshots\97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
)
RERANKER_SNAPSHOT = Path(
    r"C:\Users\savet\.cache\huggingface\hub\models--Qwen--Qwen3-Reranker-0.6B"
    r"\snapshots\e61197ed45024b0ed8a2d74b80b4d909f1255473"
)


@pytest.fixture(scope="module")
def live_qwen_embedder() -> QwenTextEmbedder:
    if not EMBEDDING_SNAPSHOT.exists():
        pytest.skip("Local Qwen embedding model snapshot is not available.")

    return QwenTextEmbedder(
        EmbeddingConfig(model_name_or_path=str(EMBEDDING_SNAPSHOT), batch_size=2)
    )


@pytest.fixture(scope="module")
def live_qwen_reranker() -> QwenReranker:
    if not RERANKER_SNAPSHOT.exists():
        pytest.skip("Local Qwen reranker model snapshot is not available.")

    return QwenReranker(RerankerConfig(model_name_or_path=str(RERANKER_SNAPSHOT), batch_size=2))
