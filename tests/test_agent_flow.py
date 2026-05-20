import asyncio
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from narraitor.agent.app import create_app
from narraitor.agent.config import AgentConfig, AgentRuntimeConfig, AgentStorageConfig
from narraitor.agent.context import DuckDBAgentContextStore
from narraitor.agent.models import (
    GameplayEvent,
    NarrationRequest,
    NarrationResponse,
    NarrationVoiceOver,
)
from narraitor.skyrim import SkyrimEvent, SkyrimEventSubmissionRequest

EVENT_TIME = datetime.fromisoformat("2026-05-15T12:30:00")
HTTP_OK = 200
HTTP_CONFLICT = 409
EXPECTED_BUFFERED_EVENT_COUNT = 2


def test_agent_flow_store_records_events_runs_and_steps(tmp_path: Path) -> None:
    store = DuckDBAgentContextStore(tmp_path / "agent.duckdb")
    request = narration_request()

    try:
        asyncio.run(
            store.record_skyrim_event(
                event_submission(),
                sequence=1,
            )
        )
        asyncio.run(store.start_run(request, run_id="run-a", event_input="event input"))
        asyncio.run(
            store.commit_turn(
                request,
                run_id="run-a",
                event_text="event input",
                assistant_text="A useful line.",
            )
        )
        asyncio.run(
            store.record_step(
                "run-a",
                kind="selector",
                title="Selected RAG search query",
                input={"prompt": "choose"},
                output={"search_query": "Whiterun"},
                elapsed_ms=12,
            )
        )
        asyncio.run(
            store.complete_run(
                "run-a",
                voiceover=voiceover(),
            )
        )

        sessions = asyncio.run(store.list_sessions())
        runs = asyncio.run(store.list_runs("session-a"))
        events = asyncio.run(store.list_events("session-a"))
        detail = asyncio.run(store.get_run("run-a"))
    finally:
        store.close()

    assert [session.session_id for session in sessions] == ["session-a"]
    assert sessions[0].event_count == 1
    assert sessions[0].run_count == 1
    assert runs[0].status == "completed"
    assert runs[0].response_text == "A useful line."
    assert events[0].search_text == "Whiterun"
    assert detail is not None
    assert [step.kind for step in detail.steps] == ["event_batch", "selector"]
    assert detail.steps[1].output == {"search_query": "Whiterun"}


def test_agent_flow_store_step_indexes_survive_empty_runs_and_reopen(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(store.start_run(request, run_id="empty-run", event_input="event input"))
        asyncio.run(store.start_run(request, run_id="run-a", event_input="event input"))
        asyncio.run(
            store.record_step(
                "run-a",
                kind="selector",
                title="Selected RAG search query",
            )
        )
    finally:
        store.close()

    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(
            store.record_step(
                "run-a",
                kind="rag",
                title="Prefetched local RAG evidence",
            )
        )
        empty_detail = asyncio.run(store.get_run("empty-run"))
        detail = asyncio.run(store.get_run("run-a"))
    finally:
        store.close()

    assert empty_detail is not None
    assert [step.kind for step in empty_detail.steps] == ["event_batch"]
    assert detail is not None
    assert [step.step_index for step in detail.steps] == [1, 2, 3]


def test_agent_startup_marks_running_batches_failed(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(store.start_run(request, run_id="run-a", event_input="event input"))
    finally:
        store.close()

    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )
    app = create_app(FakeNarrator(), config=config)

    with TestClient(app) as client:
        runs_response = client.get("/api/playthrough/runs")
        detail_response = client.get("/api/playthrough/runs/run-a")

    assert runs_response.status_code == HTTP_OK
    assert detail_response.status_code == HTTP_OK
    run = runs_response.json()[0]
    detail = detail_response.json()
    assert run["status"] == "failed"
    assert run["completed_at"] is not None
    assert run["error"] == "Backend restarted before this narration batch completed."
    assert [step["kind"] for step in detail["steps"]] == ["event_batch", "error"]
    assert detail["steps"][1]["output"] == {
        "error": "Backend restarted before this narration batch completed."
    }


def test_agent_startup_marks_buffered_events_failed_for_retry(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(
            store.record_skyrim_event(
                event_submission(search_text="Whiterun", description="The Dragonborn enters."),
                sequence=1,
            )
        )
        asyncio.run(
            store.record_skyrim_event(
                event_submission(search_text="Oghma Infinium", description="A book is opened."),
                sequence=2,
            )
        )
    finally:
        store.close()

    narrator = RecordingNarrator()
    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )
    app = create_app(narrator, config=config)

    with TestClient(app) as client:
        runs_response = client.get("/api/playthrough/runs")
        run = runs_response.json()[0]
        detail_response = client.get(f"/api/playthrough/runs/{run['run_id']}")
        retry_response = client.post(f"/api/playthrough/runs/{run['run_id']}/retry")

    assert runs_response.status_code == HTTP_OK
    assert detail_response.status_code == HTTP_OK
    assert retry_response.status_code == HTTP_OK
    assert run["status"] == "failed"
    assert run["error"] == "Backend restarted before these buffered events were narrated."
    assert run["event_count"] == EXPECTED_BUFFERED_EVENT_COUNT
    assert run["new_event_start_index"] == 1
    detail = detail_response.json()
    assert [step["kind"] for step in detail["steps"]] == ["event_batch", "error"]
    assert detail["steps"][1]["output"] == {
        "error": "Backend restarted before these buffered events were narrated."
    }
    assert narrator.requests
    assert [event.search_text for event in narrator.requests[0].events] == [
        "Whiterun",
        "Oghma Infinium",
    ]


def test_agent_startup_does_not_duplicate_stale_buffered_run(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(store.record_skyrim_event(event_submission(), sequence=1))
    finally:
        store.close()

    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )

    with TestClient(create_app(FakeNarrator(), config=config)) as client:
        first_response = client.get("/api/playthrough/runs")
    with TestClient(create_app(FakeNarrator(), config=config)) as client:
        second_response = client.get("/api/playthrough/runs")

    assert first_response.status_code == HTTP_OK
    assert second_response.status_code == HTTP_OK
    assert len(first_response.json()) == 1
    assert len(second_response.json()) == 1


def test_agent_flow_runs_api_defaults_to_twenty_runs(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    store = DuckDBAgentContextStore(db_path)
    try:
        for index in range(25):
            asyncio.run(store.start_run(request, run_id=f"run-{index}", event_input="event input"))
    finally:
        store.close()

    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )
    app = create_app(FakeNarrator(), config=config)

    with TestClient(app) as client:
        default_response = client.get("/api/playthrough/runs")
        explicit_response = client.get("/api/playthrough/runs?limit=25")

    assert default_response.status_code == HTTP_OK
    assert explicit_response.status_code == HTTP_OK
    assert len(default_response.json()) == 20
    assert len(explicit_response.json()) == 25


def test_agent_root_serves_spa_and_flow_api(tmp_path: Path) -> None:
    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
    )
    app = create_app(FakeNarrator(), config=config)

    with TestClient(app) as client:
        root = client.get("/")
        sessions = client.get("/api/playthrough/sessions")

    assert root.status_code == HTTP_OK
    assert "Cassian Flow" in root.text
    assert sessions.status_code == HTTP_OK
    assert sessions.json() == []


def test_agent_flow_retry_failed_run_uses_original_request(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(store.start_run(request, run_id="run-a", event_input="event input"))
        asyncio.run(store.fail_run("run-a", error="voiceover failed"))
    finally:
        store.close()

    narrator = RecordingNarrator()
    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )
    app = create_app(narrator, config=config)

    with TestClient(app) as client:
        response = client.post("/api/playthrough/runs/run-a/retry")

    assert response.status_code == HTTP_OK
    assert response.json()["text"] == "Retried line."
    assert narrator.requests == [request]


def test_agent_flow_retry_rejects_completed_run(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request()
    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(store.start_run(request, run_id="run-a", event_input="event input"))
        asyncio.run(
            store.complete_run(
                "run-a",
                voiceover=voiceover(),
            )
        )
    finally:
        store.close()

    config = AgentConfig(
        agent=AgentRuntimeConfig(model="fake-model"),
        storage=AgentStorageConfig(duckdb_path=db_path),
    )
    app = create_app(FakeNarrator(), config=config)

    with TestClient(app) as client:
        response = client.post("/api/playthrough/runs/run-a/retry")

    assert response.status_code == HTTP_CONFLICT
    assert response.json()["detail"] == "Only failed narration runs can be retried."


def narration_request() -> NarrationRequest:
    return NarrationRequest(
        session_id="session-a",
        save_id="Save 1",
        location="Whiterun",
        game_time="18:00",
        events=[
            GameplayEvent(
                type="location_arrival",
                search_text="Whiterun",
                payload={"description": "The Dragonborn enters Whiterun."},
                time=EVENT_TIME,
            )
        ],
    )


def event_submission(
    *,
    search_text: str = "Whiterun",
    description: str = "The Dragonborn enters Whiterun.",
) -> SkyrimEventSubmissionRequest:
    return SkyrimEventSubmissionRequest(
        session_id="session-a",
        save_id="Save 1",
        location="Whiterun",
        game_time="18:00",
        event=SkyrimEvent(
            type="location_arrival",
            search_text=search_text,
            payload={"description": description},
        ),
    )


def voiceover() -> NarrationVoiceOver:
    return NarrationVoiceOver(
        path=Path("voiceover/run-a.wav"),
        url="/voiceover/run-a.wav",
        model="gpt-4o-mini-tts",
        voice="cedar",
        format="wav",
        sample_rate_hz=48_000,
        size_bytes=4,
        text_chars=14,
        duration_ms=1000,
    )


class FakeNarrator:
    async def narrate(self, request: NarrationRequest) -> NarrationResponse:
        del request
        return NarrationResponse(
            run_id="fake-run",
            text="A useful line.",
            subtitle_text="A useful line.",
            model="fake-model",
            voiceover=voiceover(),
        )

    def close(self) -> None:
        pass


class RecordingNarrator:
    def __init__(self) -> None:
        self.requests: list[NarrationRequest] = []

    async def narrate(self, request: NarrationRequest) -> NarrationResponse:
        self.requests.append(request)
        return NarrationResponse(
            run_id="retry-run",
            text="Retried line.",
            subtitle_text="Retried line.",
            model="fake-model",
            voiceover=voiceover(),
        )

    def close(self) -> None:
        pass
