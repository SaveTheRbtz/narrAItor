import asyncio
import json
import os
import sys
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from agents import Tool
from agents.items import TResponseInputItem
from fastapi.testclient import TestClient

from narraitor.agent.app import create_app
from narraitor.agent.config import AgentConfig, AgentStorageConfig, load_secret_env_files
from narraitor.agent.context import (
    AgentContextCompactor,
    DuckDBAgentContextStore,
)
from narraitor.agent.models import GameplayEvent, NarrationRequest, NarrationResponse
from narraitor.agent.prompt import load_narrator_prompt
from narraitor.agent.service import (
    NarratorService,
    OpenAIAgentsNarrator,
    OpenAIAgentsNarratorDependencies,
    OpenAIRagQuerySelector,
)
from narraitor.agent.stats import AgentTelemetry
from narraitor.skyrim.events import SkyrimEventAccumulator
from narraitor.skyrim.stats import SkyrimEventTelemetry
from narraitor.voiceover import VoiceOverResult

HTTP_OK = 200
HTTP_ACCEPTED = 202
HTTP_NO_CONTENT = 204
MAX_LIVE_NARRATION_LENGTH = 800
EVENT_TIME = datetime.fromisoformat("2026-05-15T12:30:00")
LIVE_SESSION_ID = "live-multi-round"

load_secret_env_files()


@pytest.mark.skipif(
    os.environ.get("NARRAITOR_RUN_LIVE_AGENT_TESTS") != "1" or not os.environ.get("OPENAI_API_KEY"),
    reason="set NARRAITOR_RUN_LIVE_AGENT_TESTS=1 and OPENAI_API_KEY to run live agent smoke tests",
)
def test_live_openai_agent_runs_multiple_event_rounds(tmp_path: Path) -> None:
    db_path = tmp_path / "agent.duckdb"
    config = AgentConfig(storage=AgentStorageConfig(duckdb_path=db_path))
    feature_store = LiveFeatureStore()
    state_store = DuckDBAgentContextStore(db_path)
    service = NarratorService(
        OpenAIAgentsNarrator(
            config,
            dependencies=OpenAIAgentsNarratorDependencies(
                instructions=load_narrator_prompt(),
                feature_store=feature_store,
                state_store=state_store,
                context_compactor=NoopContextCompactor(),
                rag_query_selector=OpenAIRagQuerySelector(config),
                telemetry=AgentTelemetry(),
            ),
        ),
        voiceover=FakeVoiceOver(),
        voiceover_dir=tmp_path / "voiceover",
        telemetry=AgentTelemetry(),
        state_store=state_store,
        model=config.agent.model,
    )
    transcript: list[dict[str, object]] = []
    requests = live_requests()

    app = create_app(service, config=config, state_store=state_store)
    app.state.skyrim_events = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        state_store,
        quiet_seconds=0.0,
    )
    with TestClient(app) as client:
        for request in requests:
            payload = live_event_payload(request)
            http_response = client.post("/v1/skyrim/events", json=payload)
            assert http_response.status_code == HTTP_NO_CONTENT, http_response.text

            http_response = client.post(
                "/v1/skyrim/narration/poll",
                json={
                    "session_id": request.session_id,
                    "save_id": request.save_id,
                    "location": request.location,
                    "game_time": request.game_time,
                    "max_output_chars": request.max_output_chars,
                },
            )
            assert http_response.status_code == HTTP_ACCEPTED, http_response.text
            http_response = wait_for_ready_response(
                client,
                {
                    "session_id": request.session_id,
                    "save_id": request.save_id,
                    "location": request.location,
                    "game_time": request.game_time,
                    "max_output_chars": request.max_output_chars,
                },
            )
            assert http_response.status_code == HTTP_OK, http_response.text

            response = NarrationResponse.model_validate(http_response.json())
            assert response.model == config.agent.model
            assert response.text
            assert response.subtitle_text == response.text
            assert response.voiceover.url.startswith("/voiceover/")
            assert len(response.text) <= MAX_LIVE_NARRATION_LENGTH
            transcript.append({"request": payload, "response": response.model_dump(mode="json")})
            ack_response = client.post(
                "/v1/skyrim/narration/ack",
                json={
                    "session_id": request.session_id,
                    "save_id": request.save_id,
                    "run_id": response.run_id,
                    "status": "started",
                },
            )
            assert ack_response.status_code == HTTP_NO_CONTENT

    store = DuckDBAgentContextStore(db_path)
    try:
        entries = [entry.kind for entry in asyncio.run(store.get_entries(LIVE_SESSION_ID))]
    finally:
        store.close()

    assert entries == ["event", "assistant", "event", "assistant", "event", "assistant"]
    assert len(feature_store.queries) == len(requests)
    assert all(query for query in feature_store.queries)
    sys.stdout.write(
        f"\nLIVE_AGENT_TRANSCRIPT_JSON=\n{json.dumps(transcript, indent=2, ensure_ascii=False)}\n"
    )


def live_requests() -> list[NarrationRequest]:
    return [
        NarrationRequest(
            session_id=LIVE_SESSION_ID,
            save_id="Live Smoke Save",
            location="Riverwood",
            game_time="08:30",
            events=[
                GameplayEvent(
                    type="location_arrival",
                    search_text="Riverwood",
                    payload={
                        "description": (
                            "The Dragonborn reaches Riverwood after escaping Helgen. "
                            "Alvor is outside by the forge, and villagers are still "
                            "rattled by rumors of a dragon."
                        )
                    },
                    time=EVENT_TIME,
                )
            ],
            max_output_chars=320,
        ),
        NarrationRequest(
            session_id=LIVE_SESSION_ID,
            save_id="Live Smoke Save",
            location="Riverwood",
            game_time="10:30",
            events=[
                GameplayEvent(
                    type="npc_conversation",
                    search_text="Alvor Whiterun",
                    payload={
                        "description": (
                            "Alvor warns the Dragonborn that Whiterun needs to hear "
                            "about the dragon. The player accepts the errand but first "
                            "checks the forge."
                        )
                    },
                    time=EVENT_TIME,
                )
            ],
            max_output_chars=320,
        ),
        NarrationRequest(
            session_id=LIVE_SESSION_ID,
            save_id="Live Smoke Save",
            location="Road to Whiterun",
            game_time="12:00",
            events=[
                GameplayEvent(
                    type="travel_departure",
                    search_text="Whiterun",
                    payload={
                        "description": (
                            "The Dragonborn leaves Riverwood for Whiterun with Alvor's "
                            "warning still fresh. A wolf howls somewhere off the road."
                        )
                    },
                    time=EVENT_TIME,
                )
            ],
            max_output_chars=320,
        ),
    ]


def wait_for_ready_response(
    client: TestClient,
    payload: dict[str, object],
    *,
    attempts: int = 200,
) -> Any:
    for _ in range(attempts):
        response = client.post("/v1/skyrim/narration/poll", json=payload)
        if response.status_code == HTTP_OK:
            return response
        assert response.status_code == HTTP_ACCEPTED, response.text
        time.sleep(0.05)
    raise AssertionError("live narration response did not become ready")


def live_event_payload(request: NarrationRequest) -> dict[str, object]:
    event = request.events[-1]
    return {
        "session_id": request.session_id,
        "save_id": request.save_id,
        "location": request.location,
        "game_time": request.game_time,
        "event": {
            "type": event.type,
            "search_text": event.search_text,
            "payload": event.payload,
        },
        "max_output_chars": request.max_output_chars,
    }


class LiveFeatureStore:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search_json(self, query: str) -> str:
        self.queries.append(query)
        return json.dumps(
            {
                "hits": [
                    {
                        "document_id": "Skyrim:Riverwood",
                        "title": "Riverwood",
                        "text": (
                            "Riverwood is a small lumber village south of Whiterun. "
                            "Alvor is the local blacksmith."
                        ),
                    },
                    {
                        "document_id": "Skyrim:Whiterun",
                        "title": "Whiterun",
                        "text": (
                            "Whiterun is the hold capital that receives the first dragon warning."
                        ),
                    },
                ]
            }
        )

    def tools(self) -> list[Tool]:
        return []

    def close(self) -> None:
        pass


class NoopContextCompactor(AgentContextCompactor):
    async def compact(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem],
    ) -> list[TResponseInputItem]:
        del session_id
        return list(items)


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
