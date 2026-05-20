import asyncio
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from agents import Tool
from agents.items import TResponseInputItem
from fastapi.testclient import TestClient
from pydantic import ValidationError

from narraitor.agent.app import create_app
from narraitor.agent.config import (
    DEFAULT_AGENT_MAX_TURNS,
    AgentConfig,
    AgentRuntimeConfig,
    AgentStorageConfig,
    load_agent_config,
)
from narraitor.agent.context import (
    AgentContextCompactor,
    DuckDBAgentContextStore,
    ScratchAgentSession,
)
from narraitor.agent.flow import AgentFlowLogger, FlowStepKind
from narraitor.agent.models import (
    MAX_GAMEPLAY_EVENTS,
    GameplayEvent,
    NarrationRequest,
    NarrationResponse,
    NarrationVoiceOver,
)
from narraitor.agent.prompt import (
    load_narrator_prompt,
    render_agent_input,
    render_durable_event_batch_input,
    render_event_batch,
    render_rag_query_selection_input,
    render_scratch_agent_input,
)
from narraitor.agent.service import (
    NarratorService,
    OpenAIAgentsNarrator,
    OpenAIAgentsNarratorDependencies,
    strip_voice_steering_tags,
)
from narraitor.agent.stats import AgentTelemetry
from narraitor.voiceover import VoiceOverResult

HTTP_OK = 200
HTTP_NO_CONTENT = 204
HTTP_UNPROCESSABLE_ENTITY = 422
EXPECTED_CONFIG_MAX_TURNS = 2
EXPECTED_CONFIG_CANDIDATE_LIMIT = 8
EXPECTED_CONFIG_RETURN_LIMIT = 3
EXPECTED_CONTEXT_MAX_SERIALIZED_CHARS = 120_000
EXPECTED_CONTEXT_TAIL_TURNS = 100
EXPECTED_CUSTOM_CONTEXT_MAX_SERIALIZED_CHARS = 50_000
EXPECTED_CUSTOM_CONTEXT_TAIL_TURNS = 3
DEFAULT_MAX_OUTPUT_CHARS = 2048
MAX_OUTPUT_CHARS_LIMIT = 10240
EVENT_TIME = datetime.fromisoformat("2026-05-15T12:30:00")
COMPACTED_CONTEXT_TEXT = "compacted narrator state"


def test_agent_runtime_defaults_to_gpt_55_medium_reasoning(tmp_path: Path) -> None:
    config = AgentConfig(storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"))

    assert config.agent.model == "gpt-5.5"
    assert config.agent.reasoning_effort == "medium"
    assert config.agent.max_turns == DEFAULT_AGENT_MAX_TURNS
    assert (
        config.agent.context.compaction.max_serialized_chars
        == EXPECTED_CONTEXT_MAX_SERIALIZED_CHARS
    )
    assert config.agent.context.compaction.tail_turns == EXPECTED_CONTEXT_TAIL_TURNS


def test_packaged_narrator_prompt_loads() -> None:
    prompt = load_narrator_prompt()

    assert "Cassian Veyr" in prompt
    assert "AI narrator for a Skyrim playthrough" in prompt
    assert "Prefer a revealing connection over a plain restatement" in prompt
    assert "Do not recite trivia for its own sake" in prompt
    assert "For book-related events" in prompt
    assert "use available tools to search for" in prompt
    assert "When event_type is book_opened" not in prompt
    assert "summary first, conclusion second" not in prompt
    assert "Use search_knowledge" not in prompt
    assert "Use get_document" not in prompt
    assert "Use get_chunk" not in prompt


def test_narrator_prompt_appends_inworld_voice_steering_only_when_requested() -> None:
    base_prompt = load_narrator_prompt()
    inworld_prompt = load_narrator_prompt(
        inworld_voice_steering="speak as an old wise narrator with deliberate pauses"
    )

    assert "Voice performance" not in base_prompt
    assert "Voice performance" in inworld_prompt
    assert "[speak as an old wise narrator with deliberate pauses]" in inworld_prompt
    assert "Use exactly one square-bracketed steering instruction" in inworld_prompt
    assert "comic or absurd" in inworld_prompt
    assert "[say slowly and hushed with grief and restraint]" in inworld_prompt


def test_strip_voice_steering_tags_removes_audio_only_annotations() -> None:
    assert (
        strip_voice_steering_tags(
            "[speak with dry amusement in a low voice and measured pace] "
            "Ah, the ancient honored dead [sigh] remain fiscally generous."
        )
        == "Ah, the ancient honored dead remain fiscally generous."
    )


def test_narration_request_output_budget_defaults_and_limits() -> None:
    request = NarrationRequest(
        session_id="session-a",
        save_id="Save 1",
        location="Whiterun",
        game_time="18:00",
        events=[gameplay_event("location_arrival", "The Dragonborn enters Whiterun.")],
    )

    assert request.max_output_chars == DEFAULT_MAX_OUTPUT_CHARS
    assert (
        NarrationRequest(
            session_id="session-a",
            save_id="Save 1",
            location="Whiterun",
            game_time="18:00",
            events=[gameplay_event("location_arrival", "The Dragonborn enters Whiterun.")],
            max_output_chars=MAX_OUTPUT_CHARS_LIMIT,
        ).max_output_chars
        == MAX_OUTPUT_CHARS_LIMIT
    )
    assert (
        len(
            NarrationRequest(
                session_id="session-a",
                save_id="Save 1",
                location="Whiterun",
                game_time="18:00",
                events=[
                    gameplay_event("location_arrival", f"Whiterun event {index}")
                    for index in range(MAX_GAMEPLAY_EVENTS)
                ],
            ).events
        )
        == MAX_GAMEPLAY_EVENTS
    )

    with pytest.raises(ValidationError):
        NarrationRequest(
            session_id="session-a",
            save_id="Save 1",
            location="Whiterun",
            game_time="18:00",
            events=[gameplay_event("location_arrival", "The Dragonborn enters Whiterun.")],
            max_output_chars=MAX_OUTPUT_CHARS_LIMIT + 1,
        )

    with pytest.raises(ValidationError):
        NarrationRequest(
            session_id="session-a",
            save_id="Save 1",
            location="Whiterun",
            game_time="4E 201, Last Seed 17, evening",
            events=[gameplay_event("location_arrival", "The Dragonborn enters Whiterun.")],
        )

    with pytest.raises(ValidationError):
        NarrationRequest(
            session_id="session-a",
            save_id="Save 1",
            location="Whiterun",
            game_time="18:00",
            events=[],
        )

    with pytest.raises(ValidationError):
        NarrationRequest(
            session_id="session-a",
            save_id="Save 1",
            location="Whiterun",
            game_time="18:00",
            events=[
                gameplay_event("location_arrival", f"Whiterun event {index}")
                for index in range(MAX_GAMEPLAY_EVENTS + 1)
            ],
        )


def test_agent_config_loads_toml(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agent.toml"
    config_path.write_text(
        """
        [agent]
        model = "test-model"
        reasoning_effort = "minimal"
        max_turns = 2

        [agent.context.compaction]
        max_serialized_chars = 50000
        tail_turns = 3

        [retrieval]
        candidate_limit = 8
        return_limit = 3
        """,
        encoding="utf-8",
    )

    config = load_agent_config(config_path, secrets_root=tmp_path)

    assert config.agent.model == "test-model"
    assert config.agent.reasoning_effort == "minimal"
    assert config.agent.max_turns == EXPECTED_CONFIG_MAX_TURNS
    assert (
        config.agent.context.compaction.max_serialized_chars
        == EXPECTED_CUSTOM_CONTEXT_MAX_SERIALIZED_CHARS
    )
    assert config.agent.context.compaction.tail_turns == EXPECTED_CUSTOM_CONTEXT_TAIL_TURNS
    assert config.retrieval.candidate_limit == EXPECTED_CONFIG_CANDIDATE_LIMIT
    assert config.retrieval.return_limit == EXPECTED_CONFIG_RETURN_LIMIT


def test_narrator_service_renders_request_for_runner(tmp_path: Path) -> None:
    runner = RecordingRunner(
        "[speak with dry amusement in a low voice and measured pace] A dry sentence, naturally."
    )
    request = NarrationRequest(
        session_id="session-a",
        save_id="Save 1",
        location="Dragonsreach",
        game_time="20:30",
        events=[
            gameplay_event(
                "inventory_theft",
                "The Dragonborn steals every cheese wheel in Dragonsreach.",
            )
        ],
        max_output_chars=200,
    )

    response = asyncio.run(
        NarratorService(
            runner,
            voiceover=FakeVoiceOver(),
            voiceover_dir=tmp_path / "voiceover",
            telemetry=AgentTelemetry(),
            state_store=FakeFlowLogger(),
            model="test-model",
            strip_audio_markup_for_subtitles=True,
        ).narrate(request)
    )
    assert runner.request is not None
    prompt = render_agent_input(runner.request)

    assert (
        response.text
        == "[speak with dry amusement in a low voice and measured pace] A dry sentence, naturally."
    )
    assert response.subtitle_text == "A dry sentence, naturally."
    assert response.model == "test-model"
    assert response.voiceover.url == f"/voiceover/{response.run_id}.wav"
    assert "Compose Cassian Veyr's next narration response" in prompt
    assert "session-a" not in prompt
    assert "Save 1" not in prompt
    assert EVENT_TIME.isoformat() not in prompt
    assert "location: Dragonsreach" in prompt
    assert "in_game_time: 20:30" in prompt
    assert "new events to narrate" in prompt
    assert "1. event_type: inventory_theft" in prompt
    assert "event_type: inventory_theft\nevent_payload:" in prompt
    assert '"description":"The Dragonborn steals every cheese wheel in Dragonsreach."' in prompt
    assert "game_context" not in prompt
    assert "observed_event" not in prompt
    assert "response_contract" not in prompt
    assert "maximum_length" not in prompt


def test_narrator_service_treats_flow_logging_as_best_effort(tmp_path: Path) -> None:
    response = asyncio.run(
        NarratorService(
            RecordingRunner("The line survives the ledger."),
            voiceover=FakeVoiceOver(),
            voiceover_dir=tmp_path / "voiceover",
            telemetry=AgentTelemetry(),
            state_store=FailingFlowLogger(),
            model="test-model",
        ).narrate(narration_request())
    )

    assert response.text == "The line survives the ledger."
    assert response.voiceover.url == f"/voiceover/{response.run_id}.wav"


def test_render_event_batch_preserves_chronological_order() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "The Dragonborn enters Riverwood."),
            gameplay_event("dialogue_transcript", "Alvor: You should go to Whiterun."),
        ]
    )

    rendered = render_event_batch(request)

    assert rendered == (
        "new events to narrate:\n"
        "1. event_type: location_arrival\n"
        'event_payload: {"description":"The Dragonborn enters Riverwood."}\n\n'
        "2. event_type: dialogue_transcript\n"
        'event_payload: {"description":"Alvor: You should go to Whiterun."}'
    )


def test_render_event_batch_puts_new_events_before_previous_context() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "The Dragonborn enters Riverwood."),
            gameplay_event("book_read", "The Dragonborn reads Oghma Infinium."),
        ]
    ).model_copy(update={"new_event_start_index": 2})

    rendered = render_event_batch(request)

    assert rendered.index("new events to narrate") < rendered.index("previous context events")
    assert rendered.index("2. event_type: book_read") < rendered.index(
        "1. event_type: location_arrival"
    )


def test_render_agent_input_emphasizes_new_events_over_previous_context() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "The Dragonborn enters Riverwood."),
            gameplay_event("book_read", "The Dragonborn reads Oghma Infinium."),
        ]
    ).model_copy(update={"new_event_start_index": 2})

    prompt = render_agent_input(request)

    assert "Narrate the new events only" in prompt
    assert prompt.index("new events to narrate") < prompt.index("previous context events")


def test_render_durable_event_batch_input_commits_only_new_events() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "The Dragonborn enters Riverwood."),
            gameplay_event("book_read", "The Dragonborn reads Oghma Infinium."),
        ]
    ).model_copy(update={"new_event_start_index": 2})

    prompt = render_durable_event_batch_input(request)

    assert "Gameplay event batch answered by Cassian Veyr." in prompt
    assert "new events answered" in prompt
    assert "2. event_type: book_read" in prompt
    assert "The Dragonborn reads Oghma Infinium." in prompt
    assert "The Dragonborn enters Riverwood." not in prompt
    assert "previous context events" not in prompt
    assert "Compose Cassian Veyr" not in prompt


def test_render_scratch_agent_input_includes_prefetched_knowledge() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", f"Whiterun event {index}")
            for index in range(MAX_GAMEPLAY_EVENTS)
        ]
    )

    prompt = render_scratch_agent_input(
        request,
        search_query="Whiterun",
        prefetched_knowledge='{"hits":[]}',
    )

    assert render_agent_input(request) in prompt
    assert "Retrieval search query:\nWhiterun" in prompt
    assert "Prefetched knowledge from the local RAG index" in prompt
    assert '{"hits":[]}' in prompt


def test_render_rag_query_selection_input_uses_only_event_batch() -> None:
    request = narration_request()

    prompt = render_rag_query_selection_input(request)

    assert "Choose one RAG search query" in prompt
    assert "new events to narrate" in prompt
    assert "event_type: dragon_attack" in prompt
    assert request.session_id not in prompt
    assert request.save_id not in prompt
    assert request.location not in prompt
    assert request.game_time not in prompt
    assert EVENT_TIME.isoformat() not in prompt


def test_render_rag_query_selection_input_marks_previous_and_new_events() -> None:
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "Riverwood"),
            gameplay_event("book_read", "Oghma Infinium"),
        ],
    )
    request = request.model_copy(update={"new_event_start_index": 2})

    prompt = render_rag_query_selection_input(request)

    assert "new_event_index_range" not in prompt
    assert "Pick the query from the new events to narrate" in prompt
    assert prompt.index("new events to narrate") < prompt.index("previous context events")
    assert "previous context events" in prompt
    assert "new events to narrate" in prompt
    assert "1. event_type: location_arrival" in prompt
    assert "2. event_type: book_read" in prompt


def test_openai_narrator_skips_prefetch_for_unknown_search_text(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    request = narration_request(events=[gameplay_event("world.location", "unknown")])
    knowledge = FakeFeatureStore()
    observed: dict[str, object] = {}

    async def fake_run(
        agent: object,
        input: str,
        *,
        max_turns: int,
        session: ScratchAgentSession,
    ) -> SimpleNamespace:
        del agent, max_turns, session
        observed["input"] = input
        return SimpleNamespace(final_output="The thread is thin, and best left unpulled.")

    monkeypatch.setattr(
        "narraitor.agent.service.Runner.run",
        staticmethod(fake_run),
    )
    narrator = OpenAIAgentsNarrator(
        AgentConfig(storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb")),
        dependencies=fake_narrator_dependencies(
            tmp_path / "agent.duckdb",
            feature_store=knowledge,
            rag_query_selector=FakeRagQuerySelector(query="unknown"),
        ),
    )

    try:
        output = asyncio.run(narrator.run(request, run_id="test-run"))
    finally:
        narrator.close()

    assert output == "The thread is thin, and best left unpulled."
    assert knowledge.queries == []
    assert '"query":"unknown","hits":[]' in cast(str, observed["input"])


def test_openai_narrator_uses_scratch_session_and_commits_only_durable_context(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    knowledge = FakeFeatureStore()
    observed: dict[str, object] = {}

    async def fake_run(
        agent: object,
        input: str,
        *,
        max_turns: int,
        session: ScratchAgentSession,
    ) -> SimpleNamespace:
        del agent, max_turns
        observed["input"] = input
        observed["initial_session_items"] = await session.get_items()
        await session.add_items([tool_output_item("transient retrieval details")])
        return SimpleNamespace(final_output="The road to Whiterun gets louder.")

    monkeypatch.setattr(
        "narraitor.agent.service.Runner.run",
        staticmethod(fake_run),
    )
    narrator = OpenAIAgentsNarrator(
        AgentConfig(
            storage=AgentStorageConfig(duckdb_path=db_path),
        ),
        dependencies=fake_narrator_dependencies(
            db_path,
            feature_store=knowledge,
            rag_query_selector=FakeRagQuerySelector(query="Whiterun"),
        ),
    )

    try:
        output = asyncio.run(narrator.run(request, run_id="test-run"))
    finally:
        narrator.close()

    assert output == "The road to Whiterun gets louder."
    assert knowledge.queries == ["Whiterun"]
    assert "Prefetched knowledge" in cast(str, observed["input"])
    assert "Skyrim:Whiterun" in cast(str, observed["input"])
    assert observed["initial_session_items"] == []

    store = DuckDBAgentContextStore(db_path)
    try:
        entries = asyncio.run(store.get_entries(request.session_id))
        stored = asyncio.run(store.get_items(request.session_id))
    finally:
        store.close()

    assert [entry.kind for entry in entries] == ["event", "assistant"]
    assert "Prefetched knowledge" not in str(stored)
    assert "transient retrieval details" not in str(stored)
    assert request.events[0].payload["description"] in str(stored)
    assert "The road to Whiterun gets louder." in str(stored)


def test_openai_narrator_commits_only_new_batch_to_canonical_context(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request(
        events=[
            gameplay_event("location_arrival", "The Dragonborn enters Riverwood."),
            gameplay_event("book_read", "The Dragonborn reads Oghma Infinium."),
        ]
    ).model_copy(update={"new_event_start_index": 2})
    observed: dict[str, object] = {}

    async def fake_run(
        agent: object,
        input: str,
        *,
        max_turns: int,
        session: ScratchAgentSession,
    ) -> SimpleNamespace:
        del agent, max_turns, session
        observed["input"] = input
        return SimpleNamespace(final_output="A book, naturally, chooses the dangerous reader.")

    monkeypatch.setattr(
        "narraitor.agent.service.Runner.run",
        staticmethod(fake_run),
    )
    narrator = OpenAIAgentsNarrator(
        AgentConfig(storage=AgentStorageConfig(duckdb_path=db_path)),
        dependencies=fake_narrator_dependencies(
            db_path,
            rag_query_selector=FakeRagQuerySelector(query="Oghma Infinium"),
        ),
    )

    try:
        output = asyncio.run(narrator.run(request, run_id="test-run"))
    finally:
        narrator.close()

    assert output == "A book, naturally, chooses the dangerous reader."
    assert "The Dragonborn enters Riverwood." in cast(str, observed["input"])
    assert "The Dragonborn reads Oghma Infinium." in cast(str, observed["input"])

    store = DuckDBAgentContextStore(db_path)
    try:
        stored = asyncio.run(store.get_items(request.session_id))
    finally:
        store.close()

    assert "The Dragonborn reads Oghma Infinium." in str(stored)
    assert "The Dragonborn enters Riverwood." not in str(stored)
    assert "Compose Cassian Veyr" not in str(stored)


def test_openai_narrator_forces_checkpoint_after_committed_turn(
    tmp_path: Path,
    monkeypatch: Any,
) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request(
        events=[
            gameplay_event("location_arrival", f"Whiterun event {index}")
            for index in range(MAX_GAMEPLAY_EVENTS)
        ]
    )
    compactor = FakeContextCompactor([compaction_item(COMPACTED_CONTEXT_TEXT)])

    async def fake_run(
        agent: object,
        input: str,
        *,
        max_turns: int,
        session: ScratchAgentSession,
    ) -> SimpleNamespace:
        del agent, input, max_turns, session
        return SimpleNamespace(final_output="The road narrows.")

    monkeypatch.setattr(
        "narraitor.agent.service.Runner.run",
        staticmethod(fake_run),
    )
    narrator = OpenAIAgentsNarrator(
        AgentConfig(storage=AgentStorageConfig(duckdb_path=db_path)),
        dependencies=fake_narrator_dependencies(db_path, context_compactor=compactor),
    )

    try:
        output = asyncio.run(narrator.run(request, run_id="test-run"))
    finally:
        narrator.close()

    store = DuckDBAgentContextStore(db_path)
    try:
        entries = asyncio.run(store.get_entries(request.session_id))
        stored = asyncio.run(store.get_items(request.session_id))
    finally:
        store.close()

    assert output == "The road narrows."
    assert [entry.kind for entry in entries] == ["compaction"]
    assert stored == [compaction_item(COMPACTED_CONTEXT_TEXT)]
    assert request.events[0].payload["description"] in str(compactor.items_seen)
    assert "The road narrows." in str(compactor.items_seen)


def test_agent_api_health_and_skyrim_event(tmp_path: Path) -> None:
    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
    )
    client = TestClient(
        create_app(
            FakeNarrator(),
            config=config,
        )
    )

    health = client.get("/healthz")
    event_response = client.post(
        "/v1/skyrim/events",
        json={
            "session_id": "session-a",
            "save_id": "Save 1",
            "location": "Riverwood",
            "game_time": "09:00",
            "event": {
                "type": "dragon_attack",
                "search_text": "Riverwood",
                "payload": {"description": "A dragon attacks Riverwood."},
            },
            "max_output_chars": 120,
        },
    )

    assert health.status_code == HTTP_NO_CONTENT
    assert health.content == b""
    assert event_response.status_code == HTTP_NO_CONTENT
    assert event_response.content == b""


def test_agent_api_validates_empty_event(tmp_path: Path) -> None:
    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
    )
    client = TestClient(
        create_app(
            FakeNarrator(),
            config=config,
        )
    )

    response = client.post(
        "/v1/skyrim/events",
        json={
            "session_id": "",
            "save_id": "Save 1",
            "location": "Riverwood",
            "game_time": "09:00",
            "event": {
                "type": "dragon_attack",
                "search_text": "Riverwood",
                "payload": {"description": "A dragon attacks Riverwood."},
            },
        },
    )

    assert response.status_code == HTTP_UNPROCESSABLE_ENTITY


class RecordingRunner:
    def __init__(self, output: str) -> None:
        self._output = output
        self.request: NarrationRequest | None = None

    async def run(self, request: NarrationRequest, *, run_id: str) -> str:
        assert run_id
        self.request = request
        return self._output

    def close(self) -> None:
        pass


class FakeNarrator:
    async def narrate(self, request: NarrationRequest) -> NarrationResponse:
        assert request.events[0].payload["description"] == "A dragon attacks Riverwood."
        return NarrationResponse(
            run_id="fake-run",
            text="Not ideal for Riverwood's property values.",
            subtitle_text="Not ideal for Riverwood's property values.",
            model="fake-model",
            voiceover=fake_voiceover_response(),
        )

    def close(self) -> None:
        pass


class FakeFeatureStore:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search_json(self, query: str) -> str:
        self.queries.append(query)
        return '{"hits":[{"document_id":"Skyrim:Whiterun","text":"Whiterun context"}]}'

    def tools(self) -> list[Tool]:
        return []

    def close(self) -> None:
        pass


class FakeRagQuerySelector:
    def __init__(self, *, query: str = "Whiterun") -> None:
        self.query = query
        self.requests: list[NarrationRequest] = []

    async def select(self, request: NarrationRequest, *, run_id: str) -> str:
        assert run_id
        self.requests.append(request)
        return self.query


def fake_narrator_dependencies(
    db_path: Path,
    *,
    feature_store: FakeFeatureStore | None = None,
    context_compactor: AgentContextCompactor | None = None,
    rag_query_selector: FakeRagQuerySelector | None = None,
) -> OpenAIAgentsNarratorDependencies:
    return OpenAIAgentsNarratorDependencies(
        instructions="fixture",
        feature_store=feature_store or FakeFeatureStore(),
        state_store=DuckDBAgentContextStore(db_path),
        context_compactor=context_compactor or FakeContextCompactor(),
        rag_query_selector=rag_query_selector or FakeRagQuerySelector(),
        telemetry=AgentTelemetry(),
    )


class FakeFlowLogger(AgentFlowLogger):
    def __init__(self) -> None:
        self.steps: list[tuple[str, str]] = []
        self.completed: list[str] = []
        self.failed: list[str] = []

    async def start_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        event_input: str,
    ) -> None:
        del request, event_input
        self.steps.append((run_id, "start"))

    async def record_step(  # noqa: PLR0913
        self,
        run_id: str,
        *,
        kind: FlowStepKind,
        title: str,
        input: object = None,
        output: object = None,
        elapsed_ms: int | None = None,
    ) -> None:
        del title, input, output, elapsed_ms
        self.steps.append((run_id, kind))

    async def complete_run(
        self,
        run_id: str,
        *,
        voiceover: NarrationVoiceOver,
    ) -> None:
        del voiceover
        self.completed.append(run_id)

    async def fail_run(self, run_id: str, *, error: str) -> None:
        del error
        self.failed.append(run_id)


class FailingFlowLogger(AgentFlowLogger):
    async def start_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        event_input: str,
    ) -> None:
        del request, run_id, event_input
        raise RuntimeError("flow store unavailable")

    async def record_step(  # noqa: PLR0913
        self,
        run_id: str,
        *,
        kind: FlowStepKind,
        title: str,
        input: object = None,
        output: object = None,
        elapsed_ms: int | None = None,
    ) -> None:
        del run_id, kind, title, input, output, elapsed_ms
        raise RuntimeError("flow store unavailable")

    async def complete_run(
        self,
        run_id: str,
        *,
        voiceover: NarrationVoiceOver,
    ) -> None:
        del run_id, voiceover
        raise RuntimeError("flow store unavailable")

    async def fail_run(self, run_id: str, *, error: str) -> None:
        del run_id, error
        raise RuntimeError("flow store unavailable")


class FakeContextCompactor(AgentContextCompactor):
    def __init__(self, compacted_items: Sequence[TResponseInputItem] = ()) -> None:
        self.compacted_items = list(compacted_items)
        self.items_seen: list[TResponseInputItem] = []

    async def compact(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem],
    ) -> list[TResponseInputItem]:
        del session_id
        self.items_seen = list(items)
        return self.compacted_items or list(items)


class FakeVoiceOver:
    def create_wav(self, text: str, output_path: Path) -> VoiceOverResult:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(b"RIFF")
        return VoiceOverResult(
            path=output_path,
            model="gpt-4o-mini-tts",
            voice="cedar",
            size_bytes=4,
            text_chars=len(text),
            duration_ms=1000,
        )


def fake_voiceover_response() -> Any:
    return {
        "path": "voiceover/fake.wav",
        "url": "/voiceover/fake.wav",
        "model": "gpt-4o-mini-tts",
        "voice": "cedar",
        "format": "wav",
        "sample_rate_hz": 48_000,
        "size_bytes": 4,
        "text_chars": 42,
        "duration_ms": 1000,
    }


def narration_request(events: list[GameplayEvent] | None = None) -> NarrationRequest:
    return NarrationRequest(
        session_id="session-a",
        save_id="Save 1",
        location="Whiterun Plains",
        game_time="18:00",
        events=events
        or [
            gameplay_event(
                "dragon_attack",
                "A dragon attacks near Whiterun.",
            )
        ],
        max_output_chars=200,
    )


def gameplay_event(event_type: str, data: str) -> GameplayEvent:
    return GameplayEvent(
        type=event_type,
        search_text="Whiterun" if "Whiterun" in data else data,
        payload={"description": data},
        time=EVENT_TIME,
    )


def tool_output_item(output: str) -> TResponseInputItem:
    return cast(
        TResponseInputItem,
        {
            "type": "function_call_output",
            "call_id": "call_fixture",
            "output": output,
        },
    )


def compaction_item(text: str) -> TResponseInputItem:
    return cast(
        TResponseInputItem,
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        },
    )
