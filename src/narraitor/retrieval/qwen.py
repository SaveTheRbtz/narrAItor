"""Qwen-backed embedding and reranking implementations."""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, cast

from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError
from sentence_transformers import CrossEncoder, SentenceTransformer
from torch.nn import Sigmoid

from narraitor.retrieval._arrays import float_matrix, float_vector, probability_vector
from narraitor.retrieval.errors import RetrievalError
from narraitor.retrieval.models import (
    EmbeddingConfig,
    RerankCandidate,
    RerankerConfig,
    RerankResult,
)
from narraitor.retrieval.stats import QwenEmbedderTelemetry, QwenRerankerTelemetry


class QwenTextEmbedder:
    """SentenceTransformers-backed Qwen embedding model."""

    def __init__(
        self,
        config: EmbeddingConfig | None = None,
        *,
        model: _SentenceTransformerModel | None = None,
        telemetry: QwenEmbedderTelemetry | None = None,
    ) -> None:
        self._config = config or EmbeddingConfig()
        self._telemetry = telemetry or QwenEmbedderTelemetry(self._config)
        self._model = model or _new_sentence_transformer(self._config, self._telemetry)

    @property
    def dimension(self) -> int:
        """Embedding vector dimension."""
        return self._config.dimension

    def embed_query(self, query: str) -> list[float]:
        """Embed a retrieval query with the configured Qwen query instruction."""
        _validate_text(query, label="query")
        with self._telemetry.embed_query():
            raw_embedding = self._model.encode(
                query,
                batch_size=int(self._config.batch_size),
                prompt=self._config.query_instruction,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        return float_vector(raw_embedding, label="query embedding", length=self.dimension)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed document/passages without query instruction prompting."""
        if not texts:
            return []

        text_list = list(texts)
        for index, text in enumerate(text_list):
            _validate_text(text, label=f"document {index}")

        with self._telemetry.embed_documents(text_count=len(text_list)):
            raw_embeddings = self._model.encode(
                text_list,
                batch_size=int(self._config.batch_size),
                prompt=None,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        return float_matrix(
            raw_embeddings,
            label="document embeddings",
            width=self.dimension,
            rows=len(text_list),
        )


class QwenReranker:
    """CrossEncoder-backed Qwen reranker returning probability scores."""

    def __init__(
        self,
        config: RerankerConfig | None = None,
        *,
        model: _CrossEncoderModel | None = None,
        activation_fn: object | None = None,
        telemetry: QwenRerankerTelemetry | None = None,
    ) -> None:
        self._config = config or RerankerConfig()
        self._telemetry = telemetry or QwenRerankerTelemetry(self._config)
        self._model = model or _new_cross_encoder(self._config, self._telemetry)
        self._activation_fn = activation_fn

    def rerank(
        self,
        query: str,
        candidates: Sequence[RerankCandidate],
    ) -> list[RerankResult]:
        """Score candidates and return them ordered by relevance probability."""
        _validate_text(query, label="query")
        if not candidates:
            return []

        pairs = [(query, candidate.text) for candidate in candidates]
        with self._telemetry.rerank(candidate_count=len(candidates)):
            raw_scores = self._model.predict(
                pairs,
                batch_size=int(self._config.batch_size),
                activation_fn=self._activation_fn or Sigmoid(),
                show_progress_bar=False,
            )
        scores = probability_vector(raw_scores, label="reranker scores", count=len(candidates))
        results = [
            RerankResult(candidate=candidate, relevance_probability=score)
            for candidate, score in zip(candidates, scores, strict=True)
        ]
        return sorted(results, key=lambda result: result.relevance_probability, reverse=True)


class _SentenceTransformerModel(Protocol):
    def encode(self, sentences: str | Sequence[str], **kwargs: object) -> object: ...


class _CrossEncoderModel(Protocol):
    def predict(
        self,
        sentences: Sequence[tuple[str, str]],
        *,
        batch_size: int,
        activation_fn: object,
        show_progress_bar: bool,
    ) -> object: ...


def _new_sentence_transformer(
    config: EmbeddingConfig,
    telemetry: QwenEmbedderTelemetry,
) -> _SentenceTransformerModel:
    with telemetry.load_model():
        model_path = _cached_model_path(config.model_name_or_path)
        model = SentenceTransformer(
            model_path,
            device=None if config.device == "auto" else config.device,
            local_files_only=True,
        )
        model.max_seq_length = int(config.max_sequence_length)
    return cast(_SentenceTransformerModel, model)


def _new_cross_encoder(
    config: RerankerConfig,
    telemetry: QwenRerankerTelemetry,
) -> _CrossEncoderModel:
    with telemetry.load_model():
        model_path = _cached_model_path(config.model_name_or_path)
        model = CrossEncoder(
            model_path,
            device=None if config.device == "auto" else config.device,
            local_files_only=True,
        )
    return cast(_CrossEncoderModel, model)


def _cached_model_path(model_name_or_path: str) -> str:
    local_path = Path(model_name_or_path).expanduser()
    if local_path.exists():
        return str(local_path)
    if _looks_like_local_path(model_name_or_path):
        raise RetrievalError(
            f"Configured local Qwen model path does not exist: {model_name_or_path}."
        )

    try:
        return snapshot_download(model_name_or_path, local_files_only=True)
    except LocalEntryNotFoundError as exc:
        raise RetrievalError(_missing_cache_message(model_name_or_path)) from exc


def _looks_like_local_path(model_name_or_path: str) -> bool:
    return (
        Path(model_name_or_path).is_absolute()
        or model_name_or_path.startswith((".", "~"))
        or "\\" in model_name_or_path
    )


def _missing_cache_message(model_name_or_path: str) -> str:
    return (
        f"Qwen model {model_name_or_path!r} is not available in the local Hugging Face cache. "
        "narrAItor runs Qwen models in offline mode and will not download models at runtime. "
        f"Cache it first with: uv run huggingface-cli download {model_name_or_path}"
    )


def _validate_text(text: str, *, label: str) -> None:
    if text.strip() == "":
        raise RetrievalError(f"{label} must not be empty.")
