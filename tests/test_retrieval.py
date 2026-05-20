from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from huggingface_hub.errors import LocalEntryNotFoundError
from pydantic import ValidationError

from narraitor.retrieval import (
    DEFAULT_QWEN_DEVICE,
    DEFAULT_QWEN_EMBEDDING_MODEL,
    DEFAULT_QWEN_MAX_SEQUENCE_LENGTH,
    DEFAULT_QWEN_QUERY_INSTRUCTION,
    DEFAULT_QWEN_RERANKER_MODEL,
    QWEN_EMBEDDING_DIMENSION,
    ChunkDraft,
    ChunkEmbeddingService,
    EmbeddingConfig,
    EmbeddingIngestor,
    QwenReranker,
    QwenTextEmbedder,
    RerankCandidate,
    RerankerConfig,
    RetrievalError,
    TextEmbedder,
    TextReranker,
    qwen,
)

EXPECTED_DOCUMENT_EMBEDDING_COUNT = 2


def test_embedding_ingestor_preserves_chunk_fields() -> None:
    drafts = [
        ChunkDraft(
            document_id="doc",
            chunk_index=0,
            source="fixture",
            source_uri="fixture://doc",
            title="Doc",
            section_path=["A"],
            text="first chunk",
            augmented_text="Title: Doc\nSection: A\n\nfirst chunk",
            links=["doc-b"],
        ),
        ChunkDraft(
            document_id="doc",
            chunk_index=1,
            source="fixture",
            source_uri="fixture://doc",
            title="Doc",
            section_path=["B"],
            text="second chunk",
            augmented_text="Title: Doc\nSection: B\n\nsecond chunk",
            links=["doc-a", "doc-b"],
        ),
    ]
    embedder = FakeEmbedder(dimension=1024)
    service: ChunkEmbeddingService = EmbeddingIngestor(embedder)

    chunks = service.embed_chunks(drafts)

    assert [chunk.document_id for chunk in chunks] == ["doc", "doc"]
    assert [chunk.chunk_index for chunk in chunks] == [0, 1]
    assert [chunk.section_path for chunk in chunks] == [["A"], ["B"]]
    assert [chunk.text for chunk in chunks] == ["first chunk", "second chunk"]
    assert [chunk.augmented_text for chunk in chunks] == [
        "Title: Doc\nSection: A\n\nfirst chunk",
        "Title: Doc\nSection: B\n\nsecond chunk",
    ]
    assert [chunk.links for chunk in chunks] == [["doc-b"], ["doc-a", "doc-b"]]
    assert embedder.texts == [
        "Title: Doc\nSection: A\n\nfirst chunk",
        "Title: Doc\nSection: B\n\nsecond chunk",
    ]
    assert all(len(chunk.embedding) == QWEN_EMBEDDING_DIMENSION for chunk in chunks)


def test_embedding_ingestor_rejects_wrong_embedding_dimension() -> None:
    ingestor = EmbeddingIngestor(FakeEmbedder(dimension=1024, returned_dimension=2))
    drafts = [
        ChunkDraft(
            document_id="doc",
            chunk_index=0,
            source="fixture",
            text="chunk",
            augmented_text="augmented chunk",
        ),
    ]

    with pytest.raises(RetrievalError, match="length 2"):
        ingestor.embed_chunks(drafts)


def test_qwen_embedding_config_defaults_and_path_override(tmp_path: Path) -> None:
    config = EmbeddingConfig()
    local_path = tmp_path / "models" / "qwen-embedding"
    path_config = EmbeddingConfig.model_validate({"model_name_or_path": local_path})

    assert config.model_name_or_path == DEFAULT_QWEN_EMBEDDING_MODEL
    assert config.dimension == QWEN_EMBEDDING_DIMENSION
    assert config.device == DEFAULT_QWEN_DEVICE
    assert config.max_sequence_length == DEFAULT_QWEN_MAX_SEQUENCE_LENGTH
    assert config.query_instruction == DEFAULT_QWEN_QUERY_INSTRUCTION
    assert path_config.model_name_or_path == str(local_path)


def test_qwen_reranker_config_defaults_and_score_mode() -> None:
    config = RerankerConfig()

    assert config.model_name_or_path == DEFAULT_QWEN_RERANKER_MODEL
    assert config.device == DEFAULT_QWEN_DEVICE
    assert config.score_mode == "probability"
    with pytest.raises(ValidationError):
        RerankerConfig.model_validate({"score_mode": "raw"})


def test_qwen_embedder_loads_cached_snapshot_in_offline_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot_path = r"C:\models\qwen-embedding-snapshot"
    downloads: list[tuple[str, bool]] = []
    constructed: list[dict[str, object]] = []

    def snapshot_download(repo_id: str, *, local_files_only: bool) -> str:
        downloads.append((repo_id, local_files_only))
        return snapshot_path

    class FakeSentenceTransformer:
        def __init__(self, model_name_or_path: str, **kwargs: object) -> None:
            constructed.append({"model_name_or_path": model_name_or_path, **kwargs})
            self.max_seq_length = 0

    monkeypatch.setattr(qwen, "snapshot_download", snapshot_download)
    monkeypatch.setattr(qwen, "SentenceTransformer", FakeSentenceTransformer)

    QwenTextEmbedder(EmbeddingConfig(model_name_or_path=DEFAULT_QWEN_EMBEDDING_MODEL))

    assert downloads == [(DEFAULT_QWEN_EMBEDDING_MODEL, True)]
    assert constructed == [
        {
            "model_name_or_path": snapshot_path,
            "device": DEFAULT_QWEN_DEVICE,
            "local_files_only": True,
        }
    ]


def test_qwen_reranker_missing_cache_error_includes_cache_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def snapshot_download(repo_id: str, *, local_files_only: bool) -> str:
        del repo_id, local_files_only
        raise LocalEntryNotFoundError("missing")

    monkeypatch.setattr(qwen, "snapshot_download", snapshot_download)

    with pytest.raises(RetrievalError) as error:
        QwenReranker(RerankerConfig(model_name_or_path=DEFAULT_QWEN_RERANKER_MODEL))

    message = str(error.value)
    assert "offline mode" in message
    assert DEFAULT_QWEN_RERANKER_MODEL in message
    assert f"uv run huggingface-cli download {DEFAULT_QWEN_RERANKER_MODEL}" in message


def test_qwen_local_model_path_must_exist(tmp_path: Path) -> None:
    missing_path = tmp_path / "missing-qwen-snapshot"

    with pytest.raises(RetrievalError) as error:
        QwenTextEmbedder(EmbeddingConfig(model_name_or_path=str(missing_path)))

    assert str(missing_path) in str(error.value)


def test_qwen_embedder_applies_query_instruction_only_to_queries() -> None:
    model = FakeSentenceTransformerModel()
    embedder: TextEmbedder = QwenTextEmbedder(model=model)

    query_embedding = embedder.embed_query("Where are dragons found?")
    document_embeddings = embedder.embed_documents(["Dragon lairs", "Alchemy shops"])

    assert len(query_embedding) == QWEN_EMBEDDING_DIMENSION
    assert len(document_embeddings) == EXPECTED_DOCUMENT_EMBEDDING_COUNT
    assert model.calls == [
        EncodeCall(sentences="Where are dragons found?", prompt=DEFAULT_QWEN_QUERY_INSTRUCTION),
        EncodeCall(sentences=["Dragon lairs", "Alchemy shops"], prompt=None),
    ]


def test_qwen_reranker_returns_probability_results_sorted_descending() -> None:
    model = FakeCrossEncoderModel(scores=[0.25, 0.9])
    reranker: TextReranker = QwenReranker(model=model, activation_fn=object())
    candidates = [
        RerankCandidate(document_id="doc-a", chunk_index=0, text="Not the answer."),
        RerankCandidate(document_id="doc-b", chunk_index=3, text="The answer passage."),
    ]

    results = reranker.rerank("answer", candidates)

    assert [(result.candidate.document_id, result.candidate.chunk_index) for result in results] == [
        ("doc-b", 3),
        ("doc-a", 0),
    ]
    assert [result.relevance_probability for result in results] == [0.9, 0.25]
    assert model.pairs == [("answer", "Not the answer."), ("answer", "The answer passage.")]


class FakeEmbedder:
    def __init__(self, *, dimension: int, returned_dimension: int | None = None) -> None:
        self._dimension = dimension
        self._returned_dimension = returned_dimension or dimension
        self.texts: list[str] = []

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_query(self, query: str) -> list[float]:
        return [float(len(query))] * self._returned_dimension

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        self.texts = list(texts)
        return [[float(index)] * self._returned_dimension for index, _text in enumerate(texts)]


@dataclass(frozen=True, slots=True)
class EncodeCall:
    sentences: str | list[str]
    prompt: str | None


class FakeSentenceTransformerModel:
    def __init__(self) -> None:
        self.calls: list[EncodeCall] = []

    def encode(self, sentences: str | Sequence[str], **kwargs: object) -> object:
        prompt_value = kwargs.get("prompt")
        if prompt_value is not None and not isinstance(prompt_value, str):
            raise TypeError("prompt must be a string or None")
        prompt = prompt_value

        if isinstance(sentences, str):
            self.calls.append(EncodeCall(sentences=sentences, prompt=prompt))
            return [1.0] * QWEN_EMBEDDING_DIMENSION

        text_list = list(sentences)
        self.calls.append(EncodeCall(sentences=text_list, prompt=prompt))
        return [[float(index)] * QWEN_EMBEDDING_DIMENSION for index, _text in enumerate(text_list)]


class FakeCrossEncoderModel:
    def __init__(self, *, scores: list[float]) -> None:
        self._scores = scores
        self.pairs: list[tuple[str, str]] = []

    def predict(
        self,
        sentences: Sequence[tuple[str, str]],
        *,
        batch_size: int,
        activation_fn: object,
        show_progress_bar: bool,
    ) -> object:
        del batch_size, activation_fn, show_progress_bar
        self.pairs = list(sentences)
        return self._scores
