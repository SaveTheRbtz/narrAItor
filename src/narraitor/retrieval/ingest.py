"""Helpers for preparing chunks for storage ingestion."""

from collections.abc import Sequence

from narraitor.retrieval._arrays import float_vector
from narraitor.retrieval.errors import RetrievalError
from narraitor.retrieval.models import ChunkDraft
from narraitor.retrieval.protocols import TextEmbedder
from narraitor.storage import StoredChunk


class EmbeddingIngestor:
    """Embeds chunk drafts into storage-ready chunks."""

    def __init__(self, embedder: TextEmbedder) -> None:
        self._embedder = embedder

    def embed_chunks(self, drafts: Sequence[ChunkDraft]) -> list[StoredChunk]:
        """Embed drafts as documents and preserve all source/citation fields."""
        if not drafts:
            return []

        embeddings = self._embedder.embed_documents([draft.augmented_text for draft in drafts])
        if len(embeddings) != len(drafts):
            raise RetrievalError(
                f"Embedder returned {len(embeddings)} embeddings for {len(drafts)} chunks."
            )

        return [
            StoredChunk(
                document_id=draft.document_id,
                chunk_index=draft.chunk_index,
                source=draft.source,
                source_uri=draft.source_uri,
                title=draft.title,
                section_path=draft.section_path,
                text=draft.text,
                augmented_text=draft.augmented_text,
                links=draft.links,
                embedding=float_vector(
                    embedding,
                    label=f"{draft.document_id}[{draft.chunk_index}] embedding",
                    length=self._embedder.dimension,
                ),
            )
            for draft, embedding in zip(drafts, embeddings, strict=True)
        ]
