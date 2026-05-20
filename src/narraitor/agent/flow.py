"""Typed playthrough state views for the narrator agent UI."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from narraitor.agent.models import NarrationRequest, NarrationVoiceOver

type FlowRunStatus = Literal["running", "completed", "failed"]
type FlowStepKind = Literal[
    "event_batch",
    "selector",
    "rag",
    "prompt",
    "model",
    "context",
    "voiceover",
    "error",
]


class AgentFlowLogger(Protocol):
    """Durable recorder for one narrator run.

    Implemented by the canonical agent state store. These methods record the transient
    scratch evidence that the model used, while the final event/assistant items remain
    canonical context rows.
    """

    async def start_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        event_input: str,
    ) -> None: ...

    async def record_step(  # noqa: PLR0913
        self,
        run_id: str,
        *,
        kind: FlowStepKind,
        title: str,
        input: object = None,
        output: object = None,
        elapsed_ms: int | None = None,
    ) -> None: ...

    async def complete_run(
        self,
        run_id: str,
        *,
        voiceover: NarrationVoiceOver,
    ) -> None: ...

    async def fail_run(self, run_id: str, *, error: str) -> None: ...


class AgentFlowEvent(BaseModel):
    """Public API model for one raw Skyrim event."""

    model_config = ConfigDict(frozen=True)

    row_id: int
    session_id: str
    save_id: str
    sequence: int
    event_type: str
    source: str
    scope: str
    search_text: str
    location: str
    game_time: str
    payload: object
    time: datetime


class AgentFlowRun(BaseModel):
    """Public API model for one narration run."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    session_id: str
    save_id: str
    status: FlowRunStatus
    created_at: datetime
    completed_at: datetime | None
    location: str
    game_time: str
    event_count: int
    new_event_start_index: int
    request: NarrationRequest
    event_input: str
    response_text: str | None
    voiceover: NarrationVoiceOver | None
    error: str | None


class AgentFlowStep(BaseModel):
    """Public API model for one inspectable run step."""

    model_config = ConfigDict(frozen=True)

    step_index: int
    kind: FlowStepKind
    title: str
    time: datetime
    elapsed_ms: int | None
    input: object
    output: object


class AgentFlowRunDetail(BaseModel):
    """Public API model for one run plus its steps."""

    model_config = ConfigDict(frozen=True)

    run: AgentFlowRun
    steps: list[AgentFlowStep]


class AgentFlowSessionSummary(BaseModel):
    """Public API model for the session sidebar."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    save_id: str
    last_seen_at: datetime
    event_count: int
    run_count: int
    latest_response: str | None = None
