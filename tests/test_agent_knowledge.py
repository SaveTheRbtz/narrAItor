import asyncio
import json
import time
from collections.abc import Sequence
from pathlib import Path
from threading import Lock
from typing import cast

import pytest
from agents.tool import FunctionTool

from narraitor.agent.config import AgentConfig, AgentStorageConfig
from narraitor.agent.knowledge import (
    AgentKnowledgeService,
    AgentKnowledgeTools,
    KnowledgeError,
    KnowledgeServiceConfig,
    create_knowledge_tools,
)
from narraitor.retrieval import RetrievalConfig, RetrievalHit
from narraitor.storage import DocumentBacklink, DocumentChunk, SearchHit, StoredDocument

EXPECTED_HYBRID_ALPHA = 0.25
EXPECTED_CANDIDATE_LIMIT = 3
EXPECTED_RETURN_LIMIT = 2
EXPECTED_BACKLINK_LIMIT = 4
EXPECTED_TEXT_LIMIT = 32
EXPECTED_RELEVANCE_PROBABILITY = 0.9


def test_agent_knowledge_search_uses_hybrid_retrieval_config() -> None:
    pipeline = FakeKnowledgePipeline(
        [
            RetrievalHit(
                hit=search_hit("Skyrim:Dragon", "Dragons are very rude about rooftops."),
                relevance_probability=EXPECTED_RELEVANCE_PROBABILITY,
            )
        ]
    )
    service = AgentKnowledgeService(
        storage=FakeStorage(),
        pipeline=pipeline,
        config=knowledge_config(),
    )

    result = service.search("dragon near whiterun")

    assert pipeline.calls == [
        (
            "dragon near whiterun",
            RetrievalConfig(
                candidate_limit=EXPECTED_CANDIDATE_LIMIT,
                return_limit=EXPECTED_RETURN_LIMIT,
                hybrid_alpha=EXPECTED_HYBRID_ALPHA,
            ),
        )
    ]
    assert result.hits[0].document_id == "Skyrim:Dragon"
    assert result.hits[0].relevance_probability == EXPECTED_RELEVANCE_PROBABILITY


def test_agent_knowledge_get_document_and_chunk_use_storage_point_gets() -> None:
    storage = FakeStorage()
    service = AgentKnowledgeService(
        storage=storage,
        pipeline=FakeKnowledgePipeline([]),
        config=knowledge_config(),
    )

    document = service.get_document("Skyrim:Whiterun")
    chunk = service.get_chunk("Skyrim:Whiterun", 1)

    assert storage.document_calls == [("Skyrim:Whiterun", EXPECTED_BACKLINK_LIMIT)]
    assert storage.chunk_calls == [("Skyrim:Whiterun", 1)]
    assert document is not None
    assert document.document_id == "Skyrim:Whiterun"
    assert document.truncated
    assert document.backlinks[0].document_id == "Skyrim:Dragon"
    assert document.backlinks[0].section_path == ["Lead"]
    assert chunk is not None
    assert chunk.chunk_index == 1


def test_agent_knowledge_tools_return_json_payloads() -> None:
    tools = AgentKnowledgeTools(
        AgentKnowledgeService(
            storage=FakeStorage(),
            pipeline=FakeKnowledgePipeline(
                [
                    RetrievalHit(
                        hit=search_hit("Skyrim:Dragon", "Dragon text."),
                        relevance_probability=EXPECTED_RELEVANCE_PROBABILITY,
                    )
                ]
            ),
            config=knowledge_config(),
        )
    )

    search = json.loads(asyncio.run(tools.search_knowledge("dragon")))
    document = json.loads(asyncio.run(tools.get_document("Skyrim:Whiterun")))
    missing = json.loads(asyncio.run(tools.get_chunk("missing", 0)))

    assert search["hits"][0]["document_id"] == "Skyrim:Dragon"
    assert document["document_id"] == "Skyrim:Whiterun"
    assert document["backlinks"] == [
        {
            "document_id": "Skyrim:Dragon",
            "chunk_index": 0,
            "section_path": ["Lead"],
        }
    ]
    assert missing == {"error": "No matching knowledge record was found."}


def test_agent_knowledge_tools_serialize_blocking_storage_calls() -> None:
    storage = SlowStorage()
    tools = AgentKnowledgeTools(
        AgentKnowledgeService(
            storage=storage,
            pipeline=FakeKnowledgePipeline([]),
            config=knowledge_config(),
        )
    )

    async def call_tools() -> None:
        await asyncio.gather(
            tools.get_document("Skyrim:Whiterun"),
            tools.get_document("Skyrim:Whiterun"),
            tools.get_chunk("Skyrim:Whiterun", 1),
        )

    asyncio.run(call_tools())

    assert storage.max_active_calls == 1


def test_agent_knowledge_tool_descriptions_are_self_explanatory() -> None:
    tools = cast(
        list[FunctionTool],
        AgentKnowledgeTools(
            AgentKnowledgeService(
                storage=FakeStorage(),
                pipeline=FakeKnowledgePipeline([]),
                config=knowledge_config(),
            )
        ).tools(),
    )

    descriptions = {tool.name: tool.description for tool in tools}
    schema_json = json.dumps({tool.name: tool.params_json_schema for tool in tools})

    assert "background context" in descriptions["search_knowledge"]
    assert "document_id" in descriptions["search_knowledge"]
    assert "canonical document id" in descriptions["get_document"]
    assert "backlink context" in descriptions["get_document"]
    assert 'get_document(document_id="Skyrim:Whiterun")' in descriptions["get_document"]
    assert 'get_document(document_id="Skyrim:Oghma_Infinium")' in descriptions["get_document"]
    assert "specific chunk" in descriptions["get_chunk"]
    assert "chunk primary key" in descriptions["get_chunk"]
    assert "`(document_id, chunk_index)`" in descriptions["get_chunk"]
    assert 'get_chunk(document_id="Skyrim:Dragon", chunk_index=0)' in descriptions["get_chunk"]
    assert "document_id" in schema_json
    assert "chunk_index" in schema_json


def test_knowledge_tool_factory_fails_fast_when_storage_is_missing(tmp_path: Path) -> None:
    config = AgentConfig(
        storage=AgentStorageConfig(
            duckdb_path=tmp_path / "missing.duckdb",
            lance_dir=tmp_path / "lance",
        )
    )

    with pytest.raises(KnowledgeError, match="RAG storage is not initialized"):
        create_knowledge_tools(config)


def knowledge_config() -> KnowledgeServiceConfig:
    return KnowledgeServiceConfig(
        retrieval_candidate_limit=EXPECTED_CANDIDATE_LIMIT,
        retrieval_return_limit=EXPECTED_RETURN_LIMIT,
        retrieval_alpha=EXPECTED_HYBRID_ALPHA,
        backlinks_limit=EXPECTED_BACKLINK_LIMIT,
        text_limit=EXPECTED_TEXT_LIMIT,
    )


def search_hit(document_id: str, text: str) -> SearchHit:
    return SearchHit(
        document_id=document_id,
        chunk_index=0,
        source="fixture",
        source_uri=f"fixture://{document_id}",
        title=document_id,
        section_path=["Lead"],
        text=text,
        augmented_text=f"Context\n\n{text}",
        links=["Skyrim:Whiterun"],
        hybrid_score=0.8,
    )


def document_chunk(document_id: str, chunk_index: int, text: str) -> DocumentChunk:
    return DocumentChunk(
        document_id=document_id,
        chunk_index=chunk_index,
        source="fixture",
        source_uri=f"fixture://{document_id}",
        title=document_id,
        section_path=["Lead"],
        text=text,
        links=["Skyrim:Riverwood"],
    )


def document_backlink(document_id: str, chunk_index: int) -> DocumentBacklink:
    return DocumentBacklink(
        document_id=document_id,
        chunk_index=chunk_index,
        section_path=["Lead"],
    )


class FakeKnowledgePipeline:
    def __init__(self, results: list[RetrievalHit]) -> None:
        self._results = results
        self.calls: list[tuple[str, RetrievalConfig]] = []

    def search(self, query: str, config: RetrievalConfig) -> list[RetrievalHit]:
        self.calls.append((query, config))
        return self._results


class FakeStorage:
    def __init__(self) -> None:
        self.document_calls: list[tuple[str, int]] = []
        self.chunk_calls: list[tuple[str, int]] = []

    def get_document(self, document_id: str, *, backlinks_limit: int = 10) -> StoredDocument | None:
        self.document_calls.append((document_id, backlinks_limit))
        if document_id != "Skyrim:Whiterun":
            return None
        chunks = [
            document_chunk("Skyrim:Whiterun", 0, "Whiterun is a city with a very long plain."),
            document_chunk("Skyrim:Whiterun", 1, "Dragons occasionally visit without invitation."),
        ]
        return StoredDocument.from_chunks(
            chunks,
            backlinks=[document_backlink("Skyrim:Dragon", 0)],
        )

    def get_chunk(self, document_id: str, chunk_index: int) -> DocumentChunk | None:
        self.chunk_calls.append((document_id, chunk_index))
        if document_id != "Skyrim:Whiterun":
            return None
        return document_chunk(document_id, chunk_index, "Dragons occasionally visit.")

    def search_vector(self, vector: Sequence[float], limit: int) -> list[SearchHit]:
        del vector, limit
        return []

    def search_bm25(self, query: str, limit: int) -> list[SearchHit]:
        del query, limit
        return []

    def search_hybrid(
        self,
        query: str,
        vector: Sequence[float],
        limit: int,
        *,
        alpha: float = 0.5,
    ) -> list[SearchHit]:
        del query, vector, limit, alpha
        return []

    def close(self) -> None:
        pass


class SlowStorage(FakeStorage):
    def __init__(self) -> None:
        super().__init__()
        self._active_lock = Lock()
        self._active_calls = 0
        self.max_active_calls = 0

    def get_document(self, document_id: str, *, backlinks_limit: int = 10) -> StoredDocument | None:
        self._enter_call()
        try:
            time.sleep(0.02)
            return super().get_document(document_id, backlinks_limit=backlinks_limit)
        finally:
            self._exit_call()

    def get_chunk(self, document_id: str, chunk_index: int) -> DocumentChunk | None:
        self._enter_call()
        try:
            time.sleep(0.02)
            return super().get_chunk(document_id, chunk_index)
        finally:
            self._exit_call()

    def _enter_call(self) -> None:
        with self._active_lock:
            self._active_calls += 1
            self.max_active_calls = max(
                self.max_active_calls,
                self._active_calls,
            )

    def _exit_call(self) -> None:
        with self._active_lock:
            self._active_calls -= 1
