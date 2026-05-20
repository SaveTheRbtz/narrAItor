"""FastAPI application for narrator agent calls."""

import json
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Protocol, cast
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from narraitor.agent.config import AgentConfig, load_agent_config
from narraitor.agent.context import DuckDBAgentContextStore
from narraitor.agent.flow import (
    AgentFlowEvent,
    AgentFlowRun,
    AgentFlowRunDetail,
    AgentFlowSessionSummary,
)
from narraitor.agent.models import (
    MAX_GAMEPLAY_EVENTS,
    GameplayEvent,
    NarrationRequest,
    NarrationResponse,
)
from narraitor.agent.prompt import render_agent_input
from narraitor.agent.service import AgentRunError, NarratorService
from narraitor.skyrim import (
    SkyrimEventSubmissionRequest,
    SkyrimNarrationAckRequest,
    SkyrimNarrationPollRequest,
)
from narraitor.skyrim.events import SkyrimEventAccumulator, estimate_narration_active_seconds
from narraitor.skyrim.narration import SkyrimNarrationCoordinator
from narraitor.skyrim.stats import SkyrimEventTelemetry
from narraitor.telemetry import instrument_fastapi_app

LOGGER = logging.getLogger(__name__)
FLOW_RUN_LIST_DEFAULT_LIMIT = 20
FLOW_RUN_LIST_MAX_LIMIT = 100
UI_DIR = Path(__file__).resolve().parent / "ui"
STALE_RUNNING_BATCH_ERROR = "Backend restarted before this narration batch completed."
STALE_BUFFERED_BATCH_ERROR = "Backend restarted before these buffered events were narrated."


class Narrator(Protocol):
    """Minimal app-facing narrator dependency."""

    async def narrate(self, request: NarrationRequest) -> NarrationResponse: ...

    def close(self) -> None: ...


class EventAccumulator(Protocol):
    """Minimal Skyrim event accumulator dependency."""

    async def submit_event(self, request: SkyrimEventSubmissionRequest) -> None: ...

    async def poll_narration(
        self, request: SkyrimNarrationPollRequest
    ) -> NarrationRequest | None: ...

    async def fail_response(self, session_id: str) -> None: ...

    async def finish_response(self, session_id: str, active_seconds: float) -> None: ...


def create_app(
    narrator: Narrator | None = None,
    *,
    config: AgentConfig | None = None,
    state_store: DuckDBAgentContextStore | None = None,
) -> FastAPI:
    """Create a configured FastAPI application."""
    resolved_config = config or load_agent_config()
    resolved_state_store = state_store or DuckDBAgentContextStore(
        resolved_config.storage.duckdb_path
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        try:
            failed_runs = await resolved_state_store.fail_running_runs(
                error=STALE_RUNNING_BATCH_ERROR,
            )
            if failed_runs:
                LOGGER.warning(
                    "agent startup marked stale running narration batches failed count=%s",
                    failed_runs,
                )
            failed_buffered_runs = await _fail_buffered_event_batches(resolved_state_store)
            if failed_buffered_runs:
                LOGGER.warning(
                    "agent startup marked stale buffered narration batches failed count=%s",
                    failed_buffered_runs,
                )
            yield
        finally:
            await cast(SkyrimNarrationCoordinator, app.state.skyrim_narrations).close()
            cast(Narrator, app.state.narrator).close()
            cast(DuckDBAgentContextStore, app.state.agent_state).close()

    app = FastAPI(
        title="narrAItor Agent",
        version="0.1.0",
        description="AI narrator web service backed by the OpenAI Agents SDK.",
        lifespan=lifespan,
    )
    resolved_config.voiceover.output_dir.mkdir(parents=True, exist_ok=True)
    app.mount(
        "/voiceover",
        StaticFiles(directory=resolved_config.voiceover.output_dir),
        name="voiceover",
    )
    app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")
    app.state.agent_state = resolved_state_store
    app.state.narrator = narrator or NarratorService.from_config(
        resolved_config,
        state_store=resolved_state_store,
    )
    app.state.skyrim_events = SkyrimEventAccumulator(
        SkyrimEventTelemetry(),
        resolved_state_store,
    )
    app.state.skyrim_narrations = SkyrimNarrationCoordinator()
    app.add_api_route(
        "/",
        index,
        methods=["GET"],
        response_class=HTMLResponse,
    )
    app.add_api_route(
        "/healthz",
        healthz,
        methods=["GET"],
        status_code=status.HTTP_204_NO_CONTENT,
    )
    app.add_api_route(
        "/v1/skyrim/events",
        submit_skyrim_event,
        methods=["POST"],
        status_code=status.HTTP_204_NO_CONTENT,
    )
    app.add_api_route(
        "/v1/skyrim/narration/poll",
        poll_skyrim_narration,
        methods=["POST"],
        response_model=NarrationResponse,
        status_code=status.HTTP_200_OK,
        responses={
            status.HTTP_202_ACCEPTED: {"description": "Narration generation is in progress."},
            status.HTTP_204_NO_CONTENT: {"description": "Narration is not ready."},
        },
    )
    app.add_api_route(
        "/v1/skyrim/narration/ack",
        acknowledge_skyrim_narration,
        methods=["POST"],
        status_code=status.HTTP_204_NO_CONTENT,
    )
    app.add_api_route(
        "/api/playthrough/sessions",
        list_flow_sessions,
        methods=["GET"],
        response_model=list[AgentFlowSessionSummary],
    )
    app.add_api_route(
        "/api/playthrough/events",
        list_flow_events,
        methods=["GET"],
        response_model=list[AgentFlowEvent],
    )
    app.add_api_route(
        "/api/playthrough/runs",
        list_flow_runs,
        methods=["GET"],
        response_model=list[AgentFlowRun],
    )
    app.add_api_route(
        "/api/playthrough/runs/{run_id}",
        get_flow_run,
        methods=["GET"],
        response_model=AgentFlowRunDetail,
    )
    app.add_api_route(
        "/api/playthrough/runs/{run_id}/retry",
        retry_flow_run,
        methods=["POST"],
        response_model=NarrationResponse,
        responses={
            status.HTTP_404_NOT_FOUND: {"description": "Run not found."},
            status.HTTP_409_CONFLICT: {"description": "Run is not failed."},
        },
    )
    instrument_fastapi_app(app)

    return app


async def _fail_buffered_event_batches(state_store: DuckDBAgentContextStore) -> int:
    """Convert pre-start raw event buffers into failed retryable narration runs."""
    failed_count = 0
    for session in await state_store.list_sessions():
        events = sorted(
            await state_store.list_events(session.session_id, limit=MAX_GAMEPLAY_EVENTS),
            key=lambda event: event.row_id,
        )
        if not events:
            continue

        runs = await state_store.list_runs(session.session_id, limit=100)
        latest_batched_row_id = _latest_batched_event_row_id(events, runs)
        buffered_events = [event for event in events if event.row_id > latest_batched_row_id]
        if not buffered_events:
            continue

        latest_event = buffered_events[-1]
        request = NarrationRequest(
            session_id=latest_event.session_id,
            save_id=latest_event.save_id,
            location=latest_event.location,
            game_time=latest_event.game_time,
            events=[_flow_event_to_gameplay_event(event) for event in buffered_events],
        )
        run_id = uuid4().hex
        await state_store.start_run(request, run_id=run_id, event_input=render_agent_input(request))
        await state_store.fail_run(run_id, error=STALE_BUFFERED_BATCH_ERROR)
        await state_store.record_step(
            run_id,
            kind="error",
            title="Backend startup marked buffered events failed",
            output={"error": STALE_BUFFERED_BATCH_ERROR},
        )
        failed_count += 1
    return failed_count


def _latest_batched_event_row_id(
    events: list[AgentFlowEvent],
    runs: list[AgentFlowRun],
) -> int:
    runs_by_newest = sorted(runs, key=lambda run: run.created_at, reverse=True)
    for run in runs_by_newest:
        latest_new_event = run.request.new_events[-1] if run.request.new_events else None
        if latest_new_event is None:
            continue
        for event in reversed(events):
            if _same_gameplay_event(event, latest_new_event):
                return event.row_id
    if not runs_by_newest:
        return 0
    return _latest_event_row_id_at_or_before(events, runs_by_newest[0].created_at) or 0


def _same_gameplay_event(event: AgentFlowEvent, gameplay_event: GameplayEvent) -> bool:
    return (
        event.event_type == gameplay_event.type
        and event.search_text == gameplay_event.search_text
        and event.time == gameplay_event.time
    )


def _latest_event_row_id_at_or_before(
    events: list[AgentFlowEvent],
    timestamp: datetime,
) -> int | None:
    timestamp_key = timestamp.timestamp()
    for event in reversed(events):
        if event.time.timestamp() <= timestamp_key:
            return event.row_id
    return None


def _flow_event_to_gameplay_event(event: AgentFlowEvent) -> GameplayEvent:
    event_payload: object = event.payload
    if isinstance(event_payload, dict):
        raw_payload = cast(dict[object, Any], event_payload)
        payload = {str(key): value for key, value in raw_payload.items()}
    else:
        payload = {"payload": event_payload}
    return GameplayEvent(
        type=event.event_type,
        search_text=event.search_text,
        payload=payload,
        time=event.time,
    )


async def index() -> HTMLResponse:
    """Serve the integrated narrator agent UI."""
    return HTMLResponse((UI_DIR / "index.html").read_text(encoding="utf-8"))


async def healthz() -> Response:
    """Return liveness through HTTP status only."""
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _narrator(request: Request) -> Narrator:
    return cast(Narrator, request.app.state.narrator)


def _skyrim_events(request: Request) -> EventAccumulator:
    return cast(EventAccumulator, request.app.state.skyrim_events)


def _skyrim_narrations(request: Request) -> SkyrimNarrationCoordinator:
    return cast(SkyrimNarrationCoordinator, request.app.state.skyrim_narrations)


def _agent_state(request: Request) -> DuckDBAgentContextStore:
    return cast(DuckDBAgentContextStore, request.app.state.agent_state)


async def submit_skyrim_event(
    payload: SkyrimEventSubmissionRequest,
    events: Annotated[EventAccumulator, Depends(_skyrim_events)],
) -> Response:
    """Accept one Skyrim event without triggering narration."""
    LOGGER.info(
        "skyrim event received "
        "session_id=%s save_id=%s event_type=%s "
        "source=%s scope=%s location=%s game_time=%s search_text=%s event_payload=%s",
        payload.session_id,
        payload.save_id,
        payload.event.type,
        payload.event.source,
        payload.event.scope,
        payload.location,
        payload.game_time,
        _log_text(payload.event.search_text),
        _log_json(payload.event.payload),
    )
    await events.submit_event(payload)
    LOGGER.debug(
        "skyrim event accepted session_id=%s event_type=%s search_text=%s event_payload=%s",
        payload.session_id,
        payload.event.type,
        _log_text(payload.event.search_text),
        _log_json(payload.event.payload),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def poll_skyrim_narration(
    payload: SkyrimNarrationPollRequest,
    service: Annotated[Narrator, Depends(_narrator)],
    events: Annotated[EventAccumulator, Depends(_skyrim_events)],
    narrations: Annotated[SkyrimNarrationCoordinator, Depends(_skyrim_narrations)],
) -> NarrationResponse | Response:
    """Return narration only when the backend event tail is ready."""
    LOGGER.debug(
        "skyrim narration poll received session_id=%s save_id=%s location=%s game_time=%s",
        payload.session_id,
        payload.save_id,
        payload.location,
        payload.game_time,
    )
    if ready_response := await narrations.ready_response(payload.session_id):
        LOGGER.info(
            "skyrim narration response delivered to poll "
            "run_id=%s session_id=%s voiceover_duration_ms=%s phrase=%s",
            ready_response.run_id,
            payload.session_id,
            ready_response.voiceover.duration_ms,
            _log_text(ready_response.subtitle_text),
        )
        return ready_response

    if await narrations.is_generating(payload.session_id):
        LOGGER.debug(
            "skyrim narration poll in progress session_id=%s",
            payload.session_id,
        )
        return Response(status_code=status.HTTP_202_ACCEPTED)

    request = await events.poll_narration(payload)
    if request is None:
        LOGGER.debug(
            "skyrim narration poll not ready session_id=%s",
            payload.session_id,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    generation_started = await narrations.start_generation(
        request,
        generate=lambda generated_request: _narrate(generated_request, service),
        fail_response=events.fail_response,
    )
    LOGGER.info(
        "skyrim narration generation %s session_id=%s event_count=%s new_event_start_index=%s",
        "started" if generation_started else "already_in_progress",
        payload.session_id,
        len(request.events),
        request.new_event_start_index,
    )
    return Response(status_code=status.HTTP_202_ACCEPTED)


async def acknowledge_skyrim_narration(
    payload: SkyrimNarrationAckRequest,
    events: Annotated[EventAccumulator, Depends(_skyrim_events)],
    narrations: Annotated[SkyrimNarrationCoordinator, Depends(_skyrim_narrations)],
) -> Response:
    """Accept Skyrim delivery feedback for a generated narration."""

    async def started(response: NarrationResponse) -> None:
        await events.finish_response(
            payload.session_id,
            estimate_narration_active_seconds(
                response.subtitle_text,
                response.voiceover.duration_ms,
            ),
        )

    acknowledged = await narrations.acknowledge(
        session_id=payload.session_id,
        run_id=payload.run_id,
        status=payload.status,
        started=started,
        failed=events.fail_response,
    )
    if acknowledged:
        LOGGER.info(
            "skyrim narration acknowledged run_id=%s session_id=%s save_id=%s status=%s",
            payload.run_id,
            payload.session_id,
            payload.save_id,
            payload.status,
        )
    else:
        LOGGER.warning(
            "skyrim narration acknowledgement ignored "
            "run_id=%s session_id=%s save_id=%s status=%s reason=unknown_or_stale_run",
            payload.run_id,
            payload.session_id,
            payload.save_id,
            payload.status,
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def list_flow_sessions(
    state_store: Annotated[DuckDBAgentContextStore, Depends(_agent_state)],
) -> list[AgentFlowSessionSummary]:
    """Return sessions seen by the playthrough state store."""
    return await state_store.list_sessions()


async def list_flow_events(
    state_store: Annotated[DuckDBAgentContextStore, Depends(_agent_state)],
    session_id: str | None = None,
    limit: int = 200,
) -> list[AgentFlowEvent]:
    """Return recent raw Skyrim events for one session or all sessions."""
    return await state_store.list_events(session_id, limit=limit)


async def list_flow_runs(
    state_store: Annotated[DuckDBAgentContextStore, Depends(_agent_state)],
    session_id: str | None = None,
    limit: Annotated[
        int,
        Query(ge=1, le=FLOW_RUN_LIST_MAX_LIMIT),
    ] = FLOW_RUN_LIST_DEFAULT_LIMIT,
) -> list[AgentFlowRun]:
    """Return recent narration runs for one session or all sessions."""
    return await state_store.list_runs(session_id, limit=limit)


async def get_flow_run(
    run_id: str,
    state_store: Annotated[DuckDBAgentContextStore, Depends(_agent_state)],
) -> AgentFlowRunDetail:
    """Return one narration run with all flow steps."""
    detail = await state_store.get_run(run_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    return detail


async def retry_flow_run(
    run_id: str,
    service: Annotated[Narrator, Depends(_narrator)],
    state_store: Annotated[DuckDBAgentContextStore, Depends(_agent_state)],
) -> NarrationResponse:
    """Retry a failed narration run from its original stored request."""
    detail = await state_store.get_run(run_id)
    if detail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.")
    if detail.run.status != "failed":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only failed narration runs can be retried.",
        )
    LOGGER.info(
        "retrying narration run run_id=%s session_id=%s event_count=%s new_event_start_index=%s",
        run_id,
        detail.run.session_id,
        len(detail.run.request.events),
        detail.run.request.new_event_start_index,
    )
    return await _narrate(detail.run.request, service)


async def _narrate(
    payload: NarrationRequest,
    service: Narrator,
) -> NarrationResponse:
    """Generate one narrator turn from a generic request."""
    try:
        return await service.narrate(payload)
    except AgentRunError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


def _log_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _log_text(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)
