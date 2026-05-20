"""Retrieval and storage tools exposed to the narrator agent."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from time import perf_counter
from typing import Protocol

from agents import Tool, function_tool
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, PositiveInt

from narraitor.agent.config import AgentConfig
from narraitor.retrieval import (
    EmbeddingConfig,
    QwenReranker,
    QwenTextEmbedder,
    RerankerConfig,
    RetrievalConfig,
    RetrievalHit,
    RetrievalPipeline,
)
from narraitor.storage import (
    DocumentChunk,
    FetchMode,
    ReadOnlyStorage,
    StorageConfig,
    StorageEngine,
    StoredDocument,
)

LOGGER = logging.getLogger(__name__)


class KnowledgeError(RuntimeError):
    """Raised when the local knowledge layer cannot serve a tool request."""


class KnowledgePipeline(Protocol):
    """Search boundary used by the agent knowledge service."""

    def search(self, query: str, config: RetrievalConfig) -> list[RetrievalHit]: ...


class AgentStorage(ReadOnlyStorage, Protocol):
    """Storage boundary owned by the agent knowledge service."""

    def close(self) -> None: ...


class KnowledgeChunk(BaseModel):
    """Chunk payload returned to the agent."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    chunk_index: NonNegativeInt
    title: str
    section_path: list[str]
    source_uri: str
    text: str
    links: list[str] = Field(default_factory=list[str])
    truncated: bool = False


class KnowledgeSearchHit(KnowledgeChunk):
    """Hybrid search result payload returned to the agent."""

    relevance_probability: float = Field(ge=0.0, le=1.0)
    distance: float | None = None
    score: float | None = None
    hybrid_score: float | None = None


class KnowledgeBacklink(BaseModel):
    """Compact backlink payload returned with a document."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    chunk_index: NonNegativeInt
    section_path: list[str]


class KnowledgeSearchResult(BaseModel):
    """Search tool response payload."""

    model_config = ConfigDict(frozen=True)

    query: str
    hits: list[KnowledgeSearchHit] = Field(default_factory=list[KnowledgeSearchHit])


class KnowledgeDocument(BaseModel):
    """Document point-get payload returned to the agent."""

    model_config = ConfigDict(frozen=True)

    document_id: str
    title: str
    source_uri: str
    text: str
    links: list[str] = Field(default_factory=list[str])
    backlinks: list[KnowledgeBacklink] = Field(default_factory=list[KnowledgeBacklink])
    chunks: list[KnowledgeChunk] = Field(default_factory=list[KnowledgeChunk])
    truncated: bool = False


class KnowledgeToolError(BaseModel):
    """Structured tool error payload returned instead of raising into the agent loop."""

    model_config = ConfigDict(frozen=True)

    error: str


class KnowledgeServiceConfig(BaseModel):
    """Runtime limits for agent-facing knowledge tool responses."""

    model_config = ConfigDict(frozen=True)

    retrieval_candidate_limit: PositiveInt
    retrieval_return_limit: PositiveInt
    retrieval_alpha: float = Field(ge=0.0, le=1.0)
    backlinks_limit: NonNegativeInt
    text_limit: PositiveInt


class AgentKnowledgeService:
    """Agent-facing retrieval service over storage and reranking."""

    def __init__(
        self,
        *,
        storage: AgentStorage,
        pipeline: KnowledgePipeline,
        config: KnowledgeServiceConfig,
    ) -> None:
        self._storage = storage
        self._pipeline = pipeline
        self._config = config
        self._operation_lock = asyncio.Lock()

    def search(self, query: str) -> KnowledgeSearchResult:
        """Run hybrid retrieval and reranking for an agent query."""
        hits = self._pipeline.search(
            query,
            RetrievalConfig(
                mode=FetchMode.HYBRID,
                candidate_limit=self._config.retrieval_candidate_limit,
                return_limit=self._config.retrieval_return_limit,
                hybrid_alpha=self._config.retrieval_alpha,
            ),
        )
        return KnowledgeSearchResult(
            query=query,
            hits=[_search_hit_to_tool_hit(hit, text_limit=self._config.text_limit) for hit in hits],
        )

    async def search_json(self, query: str) -> str:
        """Run search and return the same JSON shape exposed through the search tool."""
        return await self._run_tool_json(
            "search_knowledge",
            {"query": query},
            lambda: self.search(query),
        )

    def tools(self) -> list[Tool]:
        """Return OpenAI Agents SDK tools backed by this feature store."""
        return AgentKnowledgeTools(self).tools()

    def get_document(self, document_id: str) -> KnowledgeDocument | None:
        """Read one document by id for the agent."""
        document = self._storage.get_document(
            document_id,
            backlinks_limit=self._config.backlinks_limit,
        )
        if document is None:
            return None
        return _document_to_tool_document(document, text_limit=self._config.text_limit)

    def get_chunk(self, document_id: str, chunk_index: int) -> KnowledgeChunk | None:
        """Read one document chunk by primary key for the agent."""
        chunk = self._storage.get_chunk(document_id, chunk_index)
        if chunk is None:
            return None
        return _chunk_to_tool_chunk(chunk, text_limit=self._config.text_limit)

    async def get_document_json(self, document_id: str) -> str:
        """Read one document by id and return a JSON tool payload."""
        return await self._run_tool_json(
            "get_document",
            {"document_id": document_id},
            lambda: self.get_document(document_id),
        )

    async def get_chunk_json(self, document_id: str, chunk_index: int) -> str:
        """Read one chunk by primary key and return a JSON tool payload."""
        return await self._run_tool_json(
            "get_chunk",
            {"document_id": document_id, "chunk_index": chunk_index},
            lambda: self.get_chunk(document_id, chunk_index),
        )

    def close(self) -> None:
        """Close owned storage."""
        self._storage.close()

    async def _run_tool_json(
        self,
        tool_name: str,
        tool_args: dict[str, object],
        action: Callable[[], BaseModel | None],
    ) -> str:
        started = perf_counter()
        LOGGER.info(
            "knowledge tool started tool=%s args=%s",
            tool_name,
            _log_json(tool_args),
        )
        try:
            async with self._operation_lock:
                result = await asyncio.to_thread(_json_or_error, action)
        except Exception:
            LOGGER.exception(
                "knowledge tool failed tool=%s elapsed_ms=%s args=%s",
                tool_name,
                _elapsed_ms(started),
                _log_json(tool_args),
            )
            raise

        has_error = _json_has_error(result)
        log = LOGGER.warning if has_error else LOGGER.info
        log(
            "knowledge tool completed tool=%s elapsed_ms=%s output_chars=%s error=%s args=%s",
            tool_name,
            _elapsed_ms(started),
            len(result),
            has_error,
            _log_json(tool_args),
        )
        return result


class AgentKnowledgeTools:
    """OpenAI Agents SDK function tools backed by the local knowledge service."""

    def __init__(self, service: AgentKnowledgeService) -> None:
        self._service = service

    def tools(self) -> list[Tool]:
        """Return SDK tools for hybrid search and point gets."""
        return [
            function_tool(self.search_knowledge),
            function_tool(self.get_document),
            function_tool(self.get_chunk),
        ]

    async def search_knowledge(self, query: str) -> str:
        """Find relevant Skyrim wiki knowledge for gameplay context.

        Use this when you need background context and do not already know the exact canonical
        document id. It covers places, people, items, factions, quests, creatures, and lore
        concepts. Results are hybrid-search hits reranked for relevance. Each hit includes a
        canonical `document_id`, `chunk_index`, title, source URI, text, outgoing links, and scores.

        Args:
            query: Plain search text describing the Skyrim context to look up.
        """
        return await self._service.search_json(query)

    async def get_document(self, document_id: str) -> str:
        """Read a full Skyrim wiki document when you already know its canonical document id.

        Use this to expand a known page from a search hit or known wiki link. The response includes
        original document text assembled from ordered chunks, outgoing links, backlink context, and
        chunk metadata. The primary key is the canonical UESP page id: namespace prefix plus page
        title, with underscores where the wiki URL uses underscores. Example calls:
        get_document(document_id="Skyrim:Whiterun") reads the Whiterun page, and
        get_document(document_id="Skyrim:Oghma_Infinium") reads the Oghma Infinium page.

        Args:
            document_id: Canonical document id from a search result or wiki link.
        """
        return await self._service.get_document_json(document_id)

    async def get_chunk(self, document_id: str, chunk_index: int) -> str:
        """Read one exact Skyrim wiki chunk from a search result.

        Use this when a prior search result points to a specific chunk and you need that exact
        passage again without fetching the whole document. The response includes original chunk
        text, section path, source URI, and outgoing links. The chunk primary key is
        `(document_id, chunk_index)`: use the `document_id` and zero-based `chunk_index` returned by
        `search_knowledge`. Example calls:
        get_chunk(document_id="Skyrim:Whiterun", chunk_index=0) reads Whiterun chunk 0, and
        get_chunk(document_id="Skyrim:Dragon", chunk_index=0) reads Dragon chunk 0.

        Args:
            document_id: Canonical document id from a search result or wiki link.
            chunk_index: Zero-based chunk index from a search result or document chunk list.
        """
        return await self._service.get_chunk_json(document_id, chunk_index)


def create_knowledge_tools(config: AgentConfig) -> list[Tool]:
    """Create OpenAI Agents SDK tools for the configured RAG storage."""
    return AgentKnowledgeTools(create_knowledge_service(config)).tools()


def create_knowledge_service(config: AgentConfig) -> AgentKnowledgeService:
    """Eagerly create the storage, embedding, reranking, and retrieval pipeline."""
    _ensure_storage_exists(config)
    storage = StorageEngine(
        StorageConfig(
            duckdb_path=config.storage.duckdb_path,
            lance_dir=config.storage.lance_dir,
            table_name=config.storage.table_name,
            embedding_dimension=config.storage.embedding_dimension,
        )
    )
    storage.__enter__()
    try:
        pipeline = RetrievalPipeline(
            storage=storage,
            embedder=QwenTextEmbedder(
                EmbeddingConfig(
                    model_name_or_path=config.qwen.embedding_model,
                    batch_size=config.qwen.batch_size,
                    device=config.qwen.device,
                    max_sequence_length=config.qwen.max_sequence_length,
                )
            ),
            reranker=QwenReranker(
                RerankerConfig(
                    model_name_or_path=config.qwen.reranker_model,
                    batch_size=config.qwen.batch_size,
                    device=config.qwen.device,
                )
            ),
        )
    except Exception:
        storage.close()
        raise
    return AgentKnowledgeService(
        storage=storage,
        pipeline=pipeline,
        config=_knowledge_service_config(config),
    )


def _ensure_storage_exists(config: AgentConfig) -> None:
    dataset_path = config.storage.lance_dir / f"{config.storage.table_name}.lance"
    if not dataset_path.exists():
        raise KnowledgeError(f"RAG storage is not initialized at {dataset_path}.")


def _knowledge_service_config(config: AgentConfig) -> KnowledgeServiceConfig:
    return KnowledgeServiceConfig(
        retrieval_candidate_limit=config.retrieval.candidate_limit,
        retrieval_return_limit=config.retrieval.return_limit,
        retrieval_alpha=config.retrieval.alpha,
        backlinks_limit=config.retrieval.backlinks_limit,
        text_limit=config.retrieval.text_limit,
    )


def _json_or_error(action: Callable[[], BaseModel | None]) -> str:
    try:
        result = action()
    except Exception as exc:
        return KnowledgeToolError(error=str(exc)).model_dump_json()
    if result is None:
        return KnowledgeToolError(error="No matching knowledge record was found.").model_dump_json()
    return result.model_dump_json()


def _json_has_error(payload: str) -> bool:
    try:
        decoded = json.loads(payload)
    except json.JSONDecodeError:
        return False
    return isinstance(decoded, dict) and "error" in decoded


def _search_hit_to_tool_hit(hit: RetrievalHit, *, text_limit: int) -> KnowledgeSearchHit:
    text, truncated = _truncate(hit.hit.text, text_limit)
    return KnowledgeSearchHit(
        document_id=hit.hit.document_id,
        chunk_index=hit.hit.chunk_index,
        title=hit.hit.title,
        section_path=hit.hit.section_path,
        source_uri=hit.hit.source_uri,
        text=text,
        links=hit.hit.links,
        truncated=truncated,
        relevance_probability=hit.relevance_probability,
        distance=hit.hit.distance,
        score=hit.hit.score,
        hybrid_score=hit.hit.hybrid_score,
    )


def _document_to_tool_document(
    document: StoredDocument,
    *,
    text_limit: int,
) -> KnowledgeDocument:
    text, truncated = _truncate(document.text, text_limit)
    return KnowledgeDocument(
        document_id=document.document_id,
        title=document.title,
        source_uri=document.source_uri,
        text=text,
        links=document.links,
        backlinks=[
            KnowledgeBacklink(
                document_id=backlink.document_id,
                chunk_index=backlink.chunk_index,
                section_path=backlink.section_path,
            )
            for backlink in document.backlinks
        ],
        chunks=[_chunk_to_tool_chunk(chunk, text_limit=text_limit) for chunk in document.chunks],
        truncated=truncated,
    )


def _chunk_to_tool_chunk(chunk: DocumentChunk, *, text_limit: int) -> KnowledgeChunk:
    text, truncated = _truncate(chunk.text, text_limit)
    return KnowledgeChunk(
        document_id=chunk.document_id,
        chunk_index=chunk.chunk_index,
        title=chunk.title,
        section_path=chunk.section_path,
        source_uri=chunk.source_uri,
        text=text,
        links=chunk.links,
        truncated=truncated,
    )


def _truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit].rstrip(), True


def _elapsed_ms(started: float) -> int:
    return round((perf_counter() - started) * 1000)


def _log_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
