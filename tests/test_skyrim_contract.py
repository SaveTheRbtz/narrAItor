from __future__ import annotations

import asyncio
import time
from collections.abc import Coroutine
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from narraitor.agent.app import create_app
from narraitor.agent.config import AgentConfig, AgentRuntimeConfig, AgentStorageConfig
from narraitor.agent.models import NarrationRequest, NarrationResponse, NarrationVoiceOver
from narraitor.skyrim import (
    ActorRef,
    DialogueLine,
    DialogueTranscript,
    SkyrimEvent,
    SkyrimEventSubmissionRequest,
    SkyrimNarrationPollRequest,
    dialogue_transcript_event,
)
from narraitor.skyrim.events import SkyrimEventAccumulator, estimate_narration_active_seconds
from narraitor.skyrim.stats import SkyrimEventTelemetry

EVENT_TIME = datetime.fromisoformat("2026-05-15T12:30:00")
HTTP_OK = 200
HTTP_ACCEPTED = 202
HTTP_NO_CONTENT = 204
EXPECTED_EVENT_COUNT_AFTER_COMPACTION = 2
EXPECTED_MIN_ACTIVE_SECONDS = 3.5
EXPECTED_MAX_ESTIMATED_ACTIVE_SECONDS = 15.0
EXPECTED_VOICEOVER_ACTIVE_SECONDS = 7.5


def test_skyrim_event_submission_converts_tail_to_agent_request() -> None:
    request = SkyrimEventSubmissionRequest(
        session_id="save-a",
        save_id="Save 42",
        location="Dragonsreach",
        game_time="13:00",
        event=SkyrimEvent(
            type="book_read",
            search_text="Oghma Infinium",
            payload={"title": "Oghma Infinium"},
        ),
    )

    agent_request = request.to_narration_request(
        [
            SkyrimEvent(
                type="book_read",
                search_text="Oghma Infinium",
                payload={"title": "Oghma Infinium"},
            )
        ]
    )

    assert agent_request.session_id == "save-a"
    assert agent_request.location == "Dragonsreach"
    assert agent_request.events[0].type == "book_read"
    assert agent_request.events[0].search_text == "Oghma Infinium"
    assert agent_request.events[0].payload == {"title": "Oghma Infinium"}
    assert agent_request.events[0].time is not None


def test_skyrim_event_api_schema_has_no_client_timestamp() -> None:
    properties = SkyrimEvent.model_json_schema()["properties"]
    assert "time" not in properties
    assert "data" not in properties
    assert "client_event_id" not in properties
    assert "search_text" in properties
    assert "payload" in properties


def test_skyrim_event_rejects_transport_ids() -> None:
    with pytest.raises(ValidationError):
        SkyrimEvent.model_validate(
            {
                "type": "dialogue.line",
                "search_text": "Suronii Vavas",
                "client_event_id": "257",
                "payload": {
                    "speaker": "Suronii Vavas",
                    "text": "I'm just a poor man trying to make a living...",
                },
            }
        )


def test_skyrim_event_payload_is_game_readable_data_sent_by_bridge() -> None:
    event = SkyrimEvent(
        type="dialogue.line",
        search_text="Suronii Vavas: I'm just a poor man trying to make a living...",
        payload={
            "speaker": "Suronii Vavas",
            "text": "I'm just a poor man trying to make a living...",
        },
    )

    assert event.payload == {
        "speaker": "Suronii Vavas",
        "text": "I'm just a poor man trying to make a living...",
    }
    assert event.to_gameplay_event().payload == event.payload


def test_skyrim_event_preserves_readable_quest_payload() -> None:
    event = SkyrimEvent(
        type="quest.objective",
        search_text="Speak to the Jarl",
        payload={
            "objective": "Speak to the Jarl",
            "quest_title": "Before the Storm",
            "state": "displayed",
        },
    )

    assert event.payload == {
        "objective": "Speak to the Jarl",
        "quest_title": "Before the Storm",
        "state": "displayed",
    }


def test_dialogue_transcript_event_renders_completed_dialogue() -> None:
    player = ActorRef(display_name="Dragonborn")
    alvor = ActorRef(display_name="Alvor")
    transcript = DialogueTranscript(
        participants=[player, alvor],
        lines=[
            DialogueLine(speaker=alvor, text="Whiterun needs to hear of this."),
            DialogueLine(speaker=player, text="Then I will go."),
        ],
        ended_at=EVENT_TIME,
    )

    event = dialogue_transcript_event(transcript)

    assert event.type == "dialogue_transcript"
    assert event.source == "papyrus"
    assert event.search_text == "Dragonborn, Alvor"
    assert event.payload["lines"][0]["text"] == "Whiterun needs to hear of this."


def test_skyrim_event_accumulator_submit_does_not_trigger_narration() -> None:
    flow_logger = RecordingEventFlowLogger()
    accumulator = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        flow_logger,
        context_event_limit=3,
        retained_event_count=2,
    )

    run(accumulator.submit_event(event_submission(0)))

    assert flow_logger.events == [("event 0", 1)]
    assert run(accumulator.poll_narration(poll_request())) is None


def test_skyrim_event_accumulator_drops_cassian_dialogue_feedback() -> None:
    flow_logger = RecordingEventFlowLogger()
    accumulator = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        flow_logger,
        context_event_limit=3,
        retained_event_count=2,
    )

    run(
        accumulator.submit_event(
            event_submission(
                0,
                event_type="dialogue.line",
                data="Cassian Veyr: A precise observation.",
                payload={
                    "speaker": "Cassian Veyr",
                    "text": "A precise observation.",
                    "source": "subtitle_manager",
                },
            )
        )
    )

    assert flow_logger.events == []


def test_skyrim_event_accumulator_poll_waits_for_quiet_window() -> None:
    clock = FakeClock()
    accumulator = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        RecordingEventFlowLogger(),
        context_event_limit=3,
        retained_event_count=2,
        quiet_seconds=15.0,
        clock=clock,
    )

    run(accumulator.submit_event(event_submission(0)))
    assert run(accumulator.poll_narration(poll_request())) is None

    clock.advance(15.0)
    request = run(accumulator.poll_narration(poll_request()))

    assert request is not None
    assert [event.search_text for event in request.events] == ["event 0"]
    assert request.events[0].payload == {"description": "event 0"}
    assert request.new_event_start_index == 1


def test_skyrim_event_accumulator_repeated_poll_without_new_events_returns_none() -> None:
    clock = FakeClock()
    accumulator = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        RecordingEventFlowLogger(),
        quiet_seconds=15.0,
        clock=clock,
    )

    run(accumulator.submit_event(event_submission(0)))
    clock.advance(15.0)
    request = run(accumulator.poll_narration(poll_request()))

    assert request is not None
    run(accumulator.finish_response("save-a", 0.0))
    assert run(accumulator.poll_narration(poll_request())) is None


def test_skyrim_event_accumulator_compacts_when_event_limit_is_reached() -> None:
    clock = FakeClock()
    accumulator = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        RecordingEventFlowLogger(),
        context_event_limit=3,
        retained_event_count=2,
        quiet_seconds=0.0,
        clock=clock,
    )

    run(accumulator.submit_event(event_submission(0)))
    request = run(accumulator.poll_narration(poll_request()))
    assert request is not None
    run(accumulator.finish_response("save-a", 0.0))
    run(accumulator.submit_event(event_submission(1)))
    run(accumulator.submit_event(event_submission(2)))
    run(accumulator.submit_event(event_submission(3)))
    request = run(accumulator.poll_narration(poll_request()))

    assert request is not None
    assert [event.search_text for event in request.events] == [
        "event 1",
        "event 2",
        "event 3",
    ]
    assert request.new_event_start_index == 1
    run(accumulator.finish_response("save-a", 0.0))

    run(accumulator.submit_event(event_submission(4)))
    request = run(accumulator.poll_narration(poll_request()))

    assert request is not None
    assert [event.search_text for event in request.events] == [
        "event 2",
        "event 3",
        "event 4",
    ]
    assert request.new_event_start_index == EXPECTED_EVENT_COUNT_AFTER_COMPACTION + 1


def test_narration_active_estimate_is_bounded() -> None:
    assert estimate_narration_active_seconds("short", 0) == EXPECTED_MIN_ACTIVE_SECONDS
    assert (
        estimate_narration_active_seconds("x" * 10_000, 0) == EXPECTED_MAX_ESTIMATED_ACTIVE_SECONDS
    )
    assert estimate_narration_active_seconds("short", 7000) == EXPECTED_VOICEOVER_ACTIVE_SECONDS


def test_skyrim_event_endpoint_accepts_events_and_poll_returns_when_ready(tmp_path: Path) -> None:
    clock = FakeClock()
    narrator = RecordingNarrator()
    app = create_app(
        narrator,
        config=AgentConfig(
            agent=AgentRuntimeConfig(model="fake-model"),
            storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
        ),
    )
    app.state.skyrim_events = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        app.state.agent_state,
        quiet_seconds=15.0,
        clock=clock,
    )
    client = TestClient(app)

    response = client.post(
        "/v1/skyrim/events",
        json=event_submission(0).model_dump(mode="json"),
    )

    assert response.status_code == HTTP_NO_CONTENT
    assert narrator.request is None

    response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )
    assert response.status_code == HTTP_NO_CONTENT

    clock.advance(15.0)
    response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )

    assert response.status_code == HTTP_ACCEPTED
    response = wait_for_ready_response(client, poll_request().model_dump(mode="json"))
    assert narrator.request is not None
    assert narrator.request.events[0].search_text == "event 0"
    assert response.json()["subtitle_text"] == "A precise observation."

    repeated_response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )
    assert repeated_response.status_code == HTTP_OK

    ack_response = client.post(
        "/v1/skyrim/narration/ack",
        json={
            "session_id": "save-a",
            "save_id": "Save 42",
            "run_id": response.json()["run_id"],
            "status": "started",
        },
    )
    assert ack_response.status_code == HTTP_NO_CONTENT
    response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )
    assert response.status_code == HTTP_NO_CONTENT


def test_skyrim_event_endpoint_uses_backend_timestamp(tmp_path: Path) -> None:
    clock = FakeClock()
    narrator = RecordingNarrator()
    app = create_app(
        narrator,
        config=AgentConfig(
            agent=AgentRuntimeConfig(model="fake-model"),
            storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
        ),
    )
    app.state.skyrim_events = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        app.state.agent_state,
        quiet_seconds=0.0,
        clock=clock,
    )
    client = TestClient(app)

    response = client.post(
        "/v1/skyrim/events",
        json={
            "session_id": "save-a",
            "save_id": "Save 42",
            "location": "Riverwood",
            "game_time": "09:00",
            "event": {
                "type": "location_arrival",
                "search_text": "Riverwood",
                "payload": {
                    "new_location": "Riverwood",
                    "old_location": "Helgen",
                },
            },
        },
    )

    assert response.status_code == HTTP_NO_CONTENT
    response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request(location="Riverwood", game_time="09:00").model_dump(mode="json"),
    )

    assert response.status_code == HTTP_ACCEPTED
    response = wait_for_ready_response(
        client,
        poll_request(location="Riverwood", game_time="09:00").model_dump(mode="json"),
    )
    assert narrator.request is not None
    assert narrator.request.events[0].time is not None


def test_skyrim_narration_failed_ack_allows_retry(tmp_path: Path) -> None:
    narrator = RecordingNarrator()
    app = create_app(
        narrator,
        config=AgentConfig(
            agent=AgentRuntimeConfig(model="fake-model"),
            storage=AgentStorageConfig(duckdb_path=tmp_path / "agent.duckdb"),
        ),
    )
    app.state.skyrim_events = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        app.state.agent_state,
        quiet_seconds=0.0,
    )
    client = TestClient(app)

    event_response = client.post(
        "/v1/skyrim/events",
        json=event_submission(0).model_dump(mode="json"),
    )
    assert event_response.status_code == HTTP_NO_CONTENT
    first_poll = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )
    assert first_poll.status_code == HTTP_ACCEPTED
    ready_response = wait_for_ready_response(client, poll_request().model_dump(mode="json"))

    ack_response = client.post(
        "/v1/skyrim/narration/ack",
        json={
            "session_id": "save-a",
            "save_id": "Save 42",
            "run_id": ready_response.json()["run_id"],
            "status": "failed",
        },
    )
    assert ack_response.status_code == HTTP_NO_CONTENT

    retry_response = client.post(
        "/v1/skyrim/narration/poll",
        json=poll_request().model_dump(mode="json"),
    )
    assert retry_response.status_code == HTTP_ACCEPTED


class RecordingNarrator:
    def __init__(self) -> None:
        self.request: NarrationRequest | None = None

    async def narrate(self, request: NarrationRequest) -> NarrationResponse:
        self.request = request
        return NarrationResponse(
            run_id="fake-run",
            text="A precise observation.",
            subtitle_text="A precise observation.",
            model="fake-model",
            voiceover=NarrationVoiceOver(
                path=Path("voiceover/fake.wav"),
                url="/voiceover/fake.wav",
                model="gpt-4o-mini-tts",
                voice="cedar",
                format="wav",
                sample_rate_hz=48_000,
                size_bytes=4,
                text_chars=22,
                duration_ms=1000,
            ),
        )

    def close(self) -> None:
        pass


def event_submission(
    index: int,
    *,
    event_type: str = "location_arrival",
    data: str | None = None,
    payload: dict[str, Any] | None = None,
) -> SkyrimEventSubmissionRequest:
    return SkyrimEventSubmissionRequest(
        session_id="save-a",
        save_id="Save 42",
        location="Riverwood",
        game_time="09:00",
        event=SkyrimEvent(
            type=event_type,
            search_text=data or f"event {index}",
            source="skse_cpp",
            scope="player",
            payload=payload or {},
        ),
    )


def poll_request(
    *,
    location: str = "Riverwood",
    game_time: str = "09:00",
) -> SkyrimNarrationPollRequest:
    return SkyrimNarrationPollRequest(
        session_id="save-a",
        save_id="Save 42",
        location=location,
        game_time=game_time,
    )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def run[T](awaitable: Coroutine[Any, Any, T]) -> T:
    return asyncio.run(awaitable)


class RecordingEventFlowLogger:
    def __init__(self) -> None:
        self.events: list[tuple[str, int]] = []

    async def record_skyrim_event(
        self,
        request: SkyrimEventSubmissionRequest,
        *,
        sequence: int,
    ) -> None:
        self.events.append((request.event.search_text, sequence))


def wait_for_ready_response(
    client: TestClient,
    payload: dict[str, Any],
    *,
    attempts: int = 50,
) -> Any:
    for _ in range(attempts):
        response = client.post("/v1/skyrim/narration/poll", json=payload)
        if response.status_code == HTTP_OK:
            return response
        assert response.status_code == HTTP_ACCEPTED, response.text
        time.sleep(0.01)
    raise AssertionError("narration response did not become ready")
