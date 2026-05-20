"""DuckDB-backed canonical agent context and scratch SDK sessions."""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol, Self, cast
from uuid import UUID

import duckdb
import pyarrow as pa
from agents.items import TResponseInputItem
from agents.memory import OpenAIResponsesCompactionSession, SessionABC, SessionSettings
from agents.memory.session_settings import resolve_session_limit
from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt

from narraitor.agent.flow import (
    AgentFlowEvent,
    AgentFlowRun,
    AgentFlowRunDetail,
    AgentFlowSessionSummary,
    AgentFlowStep,
    FlowRunStatus,
    FlowStepKind,
)
from narraitor.agent.models import NarrationRequest, NarrationVoiceOver
from narraitor.skyrim.models import SkyrimEventSubmissionRequest

_EVENTS_TABLE = "agent_context_events"
_SKYRIM_EVENTS_TABLE = "agent_skyrim_events"
_RUNS_TABLE = "agent_runs"
_STEPS_TABLE = "agent_run_steps"

_SESSION_ID = "session_id"
_SAVE_ID = "save_id"
_ROW_ID = "row_id"
_RUN_ID = "run_id"
_KIND = "kind"
_TYPE = "type"
_DATA = "data"
_TIME = "time"
_CONTEXT_ITEM = "context_item"
_ACTIVE = "active"
_SEQUENCE = "sequence"
_EVENT_TYPE = "event_type"
_SOURCE = "source"
_SCOPE = "scope"
_SEARCH_TEXT = "search_text"
_LOCATION = "location"
_GAME_TIME = "game_time"
_PAYLOAD_JSON = "payload_json"
_STATUS = "status"
_CREATED_AT = "created_at"
_COMPLETED_AT = "completed_at"
_EVENT_COUNT = "event_count"
_NEW_EVENT_START_INDEX = "new_event_start_index"
_VOICEOVER_JSON = "voiceover_json"
_ERROR = "error"
_STEP_INDEX = "step_index"
_TITLE = "title"
_ELAPSED_MS = "elapsed_ms"
_INPUT_JSON = "input_json"
_OUTPUT_JSON = "output_json"

type AgentContextKind = Literal["event", "assistant", "compaction"]
type DuckDBScalar = str | int | bool | datetime | Decimal | UUID | None


class AgentContextCompactor(Protocol):
    """Compacts replay-safe Responses input items into shorter context items."""

    async def compact(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem],
    ) -> list[TResponseInputItem]: ...


@dataclass(frozen=True)
class AgentContextEntry:
    """Logical active context row loaded from DuckDB."""

    session_id: str
    save_id: str
    row_id: int
    run_id: str | None
    kind: AgentContextKind
    type: str
    data: str
    time: datetime
    item: TResponseInputItem


class AgentContextRecord(BaseModel):
    """Validated physical row stored in DuckDB for one canonical context item."""

    model_config = ConfigDict(frozen=True)

    session_id: str = Field(min_length=1)
    save_id: str = Field(min_length=1)
    row_id: int = Field(ge=1)
    run_id: str | None = None
    kind: AgentContextKind
    type: str = Field(min_length=1)
    data: str = Field(min_length=1)
    time: datetime
    context_item: str = Field(min_length=1)
    active: bool = True

    @classmethod
    def from_context_item(
        cls,
        *,
        request: NarrationRequest,
        row_id: int,
        kind: AgentContextKind,
        item: TResponseInputItem,
        run_id: str | None = None,
    ) -> Self:
        """Build a validated DuckDB context row from narration metadata and an SDK item."""
        return cls(
            session_id=request.session_id,
            save_id=request.save_id,
            row_id=row_id,
            run_id=run_id,
            kind=kind,
            type=request.context_type,
            data=request.context_data,
            time=request.event_time,
            context_item=_dump_context_item(item),
        )

    @classmethod
    def from_entry(cls, *, entry: AgentContextEntry, row_id: int) -> Self:
        """Build a replacement physical row while preserving logical entry metadata."""
        return cls(
            session_id=entry.session_id,
            save_id=entry.save_id,
            row_id=row_id,
            run_id=entry.run_id,
            kind=entry.kind,
            type=entry.type,
            data=entry.data,
            time=entry.time,
            context_item=_dump_context_item(entry.item),
        )

    @classmethod
    def to_arrow_table(cls, rows: Sequence[Self]) -> pa.Table:
        """Materialize validated rows for DuckDB insertion."""
        return pa.Table.from_pylist(
            [row.model_dump(mode="python") for row in rows],
            schema=cls.arrow_schema(),
        )

    @staticmethod
    def arrow_schema() -> pa.Schema:
        """Physical Arrow schema used for the DuckDB relation."""
        return pa.schema(
            [
                pa.field(_SESSION_ID, pa.string()),
                pa.field(_SAVE_ID, pa.string()),
                pa.field(_ROW_ID, pa.int64()),
                pa.field(_RUN_ID, pa.string()),
                pa.field(_KIND, pa.string()),
                pa.field(_TYPE, pa.string()),
                pa.field(_DATA, pa.string()),
                pa.field(_TIME, pa.timestamp("us")),
                pa.field(_CONTEXT_ITEM, pa.string()),
                pa.field(_ACTIVE, pa.bool_()),
            ]
        )


class SkyrimEventRecord(BaseModel):
    """Raw Skyrim event accepted by the backend."""

    model_config = ConfigDict(frozen=True)

    row_id: int = Field(ge=1)
    session_id: str = Field(min_length=1)
    save_id: str = Field(min_length=1)
    sequence: int = Field(ge=1)
    event_type: str = Field(min_length=1)
    source: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    search_text: str = Field(min_length=1)
    location: str = Field(min_length=1)
    game_time: str = Field(min_length=1)
    payload_json: str = Field(min_length=1)
    time: datetime

    @classmethod
    def from_submission(
        cls,
        request: SkyrimEventSubmissionRequest,
        *,
        row_id: int,
        sequence: int,
    ) -> Self:
        return cls(
            row_id=row_id,
            session_id=request.session_id,
            save_id=request.save_id,
            sequence=sequence,
            event_type=request.event.type,
            source=request.event.source,
            scope=request.event.scope,
            search_text=request.event.search_text,
            location=request.location,
            game_time=request.game_time,
            payload_json=_dump_json(request.event.payload),
            time=request.event.to_gameplay_event().time,
        )

    def to_public(self) -> AgentFlowEvent:
        return AgentFlowEvent(
            row_id=self.row_id,
            session_id=self.session_id,
            save_id=self.save_id,
            sequence=self.sequence,
            event_type=self.event_type,
            source=self.source,
            scope=self.scope,
            search_text=self.search_text,
            location=self.location,
            game_time=self.game_time,
            payload=_load_json(self.payload_json),
            time=self.time,
        )

    @classmethod
    def to_arrow_table(cls, rows: Sequence[Self]) -> pa.Table:
        return pa.Table.from_pylist(
            [row.model_dump(mode="python") for row in rows],
            schema=cls.arrow_schema(),
        )

    @staticmethod
    def arrow_schema() -> pa.Schema:
        return pa.schema(
            [
                pa.field(_ROW_ID, pa.int64()),
                pa.field(_SESSION_ID, pa.string()),
                pa.field(_SAVE_ID, pa.string()),
                pa.field(_SEQUENCE, pa.int64()),
                pa.field(_EVENT_TYPE, pa.string()),
                pa.field(_SOURCE, pa.string()),
                pa.field(_SCOPE, pa.string()),
                pa.field(_SEARCH_TEXT, pa.string()),
                pa.field(_LOCATION, pa.string()),
                pa.field(_GAME_TIME, pa.string()),
                pa.field(_PAYLOAD_JSON, pa.string()),
                pa.field(_TIME, pa.timestamp("us")),
            ]
        )


class AgentRunRecord(BaseModel):
    """Run metadata; canonical event/assistant text stays in context rows."""

    model_config = ConfigDict(frozen=True)

    run_id: str = Field(min_length=1)
    session_id: str = Field(min_length=1)
    save_id: str = Field(min_length=1)
    status: FlowRunStatus
    created_at: datetime
    completed_at: datetime | None = None
    location: str = Field(min_length=1)
    game_time: str = Field(min_length=1)
    event_count: int = Field(ge=1)
    new_event_start_index: int = Field(ge=1)
    voiceover_json: str | None = None
    error: str | None = None

    @classmethod
    def from_request(cls, request: NarrationRequest, *, run_id: str) -> Self:
        return cls(
            run_id=run_id,
            session_id=request.session_id,
            save_id=request.save_id,
            status="running",
            created_at=_now(),
            location=request.location,
            game_time=request.game_time,
            event_count=len(request.events),
            new_event_start_index=request.new_event_start_index,
        )

    @classmethod
    def to_arrow_table(cls, rows: Sequence[Self]) -> pa.Table:
        return pa.Table.from_pylist(
            [row.model_dump(mode="python") for row in rows],
            schema=cls.arrow_schema(),
        )

    @staticmethod
    def arrow_schema() -> pa.Schema:
        return pa.schema(
            [
                pa.field(_RUN_ID, pa.string()),
                pa.field(_SESSION_ID, pa.string()),
                pa.field(_SAVE_ID, pa.string()),
                pa.field(_STATUS, pa.string()),
                pa.field(_CREATED_AT, pa.timestamp("us")),
                pa.field(_COMPLETED_AT, pa.timestamp("us")),
                pa.field(_LOCATION, pa.string()),
                pa.field(_GAME_TIME, pa.string()),
                pa.field(_EVENT_COUNT, pa.int64()),
                pa.field(_NEW_EVENT_START_INDEX, pa.int64()),
                pa.field(_VOICEOVER_JSON, pa.string()),
                pa.field(_ERROR, pa.string()),
            ]
        )


class AgentRunStepRecord(BaseModel):
    """Scratch evidence captured for UI inspection."""

    model_config = ConfigDict(frozen=True)

    row_id: int = Field(ge=1)
    run_id: str = Field(min_length=1)
    step_index: int = Field(ge=1)
    kind: FlowStepKind
    title: str = Field(min_length=1)
    time: datetime
    elapsed_ms: NonNegativeInt | None = None
    input_json: str = Field(min_length=1)
    output_json: str = Field(min_length=1)

    @classmethod
    def build(  # noqa: PLR0913
        cls,
        *,
        row_id: int,
        run_id: str,
        step_index: int,
        kind: FlowStepKind,
        title: str,
        input: object,
        output: object,
        elapsed_ms: int | None,
    ) -> Self:
        return cls(
            row_id=row_id,
            run_id=run_id,
            step_index=step_index,
            kind=kind,
            title=title,
            time=_now(),
            elapsed_ms=elapsed_ms,
            input_json=_dump_json(input),
            output_json=_dump_json(output),
        )

    def to_public(self) -> AgentFlowStep:
        return AgentFlowStep(
            step_index=self.step_index,
            kind=self.kind,
            title=self.title,
            time=self.time,
            elapsed_ms=self.elapsed_ms,
            input=_load_json(self.input_json),
            output=_load_json(self.output_json),
        )

    @classmethod
    def to_arrow_table(cls, rows: Sequence[Self]) -> pa.Table:
        return pa.Table.from_pylist(
            [row.model_dump(mode="python") for row in rows],
            schema=cls.arrow_schema(),
        )

    @staticmethod
    def arrow_schema() -> pa.Schema:
        return pa.schema(
            [
                pa.field(_ROW_ID, pa.int64()),
                pa.field(_RUN_ID, pa.string()),
                pa.field(_STEP_INDEX, pa.int64()),
                pa.field(_KIND, pa.string()),
                pa.field(_TITLE, pa.string()),
                pa.field(_TIME, pa.timestamp("us")),
                pa.field(_ELAPSED_MS, pa.int64()),
                pa.field(_INPUT_JSON, pa.string()),
                pa.field(_OUTPUT_JSON, pa.string()),
            ]
        )


class ScratchAgentSession(SessionABC):
    """In-memory Agents SDK session for one disposable narration run."""

    session_id: str
    session_settings: SessionSettings | None

    def __init__(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem] = (),
        session_settings: SessionSettings | None = None,
    ) -> None:
        self.session_id = session_id
        self.session_settings = session_settings or SessionSettings()
        self._items = list(items)

    async def get_items(self, limit: int | None = None) -> list[TResponseInputItem]:
        """Return scratch context items in chronological order."""
        session_limit = resolve_session_limit(limit, self.session_settings)
        if session_limit is None:
            return list(self._items)
        return self._items[-session_limit:]

    async def add_items(self, items: list[TResponseInputItem]) -> None:
        """Append transient run items to this scratch session."""
        self._items.extend(items)

    async def pop_item(self) -> TResponseInputItem | None:
        """Remove and return the newest scratch item."""
        if not self._items:
            return None
        return self._items.pop()

    async def clear_session(self) -> None:
        """Clear all scratch items."""
        self._items.clear()


class OpenAIResponsesContextCompactor:
    """Canonical context compactor backed by the Agents SDK Responses compaction adapter."""

    def __init__(self, model: str) -> None:
        self._model = model

    async def compact(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem],
    ) -> list[TResponseInputItem]:
        """Compact canonical context items using responses.compact in input mode."""
        scratch = ScratchAgentSession(session_id, items)
        session = OpenAIResponsesCompactionSession(
            session_id,
            scratch,
            model=self._model,
            compaction_mode="input",
            should_trigger_compaction=_always_compact,
        )
        await session.run_compaction(
            {
                "compaction_mode": "input",
                "force": True,
                "store": False,
            }
        )
        return await scratch.get_items()


class DuckDBAgentContextStore:
    """Persistent agent state store partitioned by agent session id.

    Canonical replay items, accepted Skyrim events, run metadata, and scratch run evidence
    live behind one DuckDB connection so the UI is a view over the same state the agent uses.
    """

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._lock = threading.RLock()
        self._closed = False
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = duckdb.connect(self.db_path)
        self._initialize()
        self._next_row_id = self._read_next_row_id()
        self._next_skyrim_event_row_id = self._read_table_next_row_id(_SKYRIM_EVENTS_TABLE)
        self._next_step_row_id = self._read_table_next_row_id(_STEPS_TABLE)
        self._next_step_index_by_run = self._read_next_step_indices()

    def close(self) -> None:
        """Close the DuckDB connection."""
        with self._lock:
            if self._closed:
                return
            self._connection.close()
            self._closed = True

    async def get_items(
        self,
        session_id: str,
        limit: int | None = None,
    ) -> list[TResponseInputItem]:
        """Return active canonical context items for a session in chronological order."""
        entries = await self.get_entries(session_id, limit)
        return [entry.item for entry in entries]

    async def get_entries(
        self,
        session_id: str,
        limit: int | None = None,
    ) -> list[AgentContextEntry]:
        """Return active canonical context entries for a session in chronological order."""
        return await asyncio.to_thread(self._get_entries_sync, session_id, limit)

    async def active_serialized_chars(self, session_id: str) -> int:
        """Return the current serialized context size for active canonical rows."""
        return await asyncio.to_thread(self._active_serialized_chars_sync, session_id)

    async def commit_turn(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        event_text: str,
        assistant_text: str,
    ) -> None:
        """Commit one durable gameplay event plus final narration response."""
        await asyncio.to_thread(self._commit_turn_sync, request, run_id, event_text, assistant_text)

    async def record_skyrim_event(
        self,
        request: SkyrimEventSubmissionRequest,
        *,
        sequence: int,
    ) -> None:
        """Store one raw Skyrim event accepted by the backend."""
        await asyncio.to_thread(self._record_skyrim_event_sync, request, sequence)

    async def start_run(
        self,
        request: NarrationRequest,
        *,
        run_id: str,
        event_input: str,
    ) -> None:
        """Create one run metadata row and record its initial event-batch breadcrumb."""
        await asyncio.to_thread(self._start_run_sync, request, run_id, event_input)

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
        """Append scratch evidence for one narration run."""
        await asyncio.to_thread(
            self._record_step_sync,
            run_id,
            kind,
            title,
            input,
            output,
            elapsed_ms,
        )

    async def complete_run(
        self,
        run_id: str,
        *,
        voiceover: NarrationVoiceOver,
    ) -> None:
        """Mark a run complete and attach voiceover metadata."""
        await asyncio.to_thread(self._complete_run_sync, run_id, voiceover)

    async def fail_run(self, run_id: str, *, error: str) -> None:
        """Mark a run failed."""
        await asyncio.to_thread(self._fail_run_sync, run_id, error)

    async def fail_running_runs(self, *, error: str) -> int:
        """Fail stale in-progress runs left behind by an earlier backend process."""
        return await asyncio.to_thread(self._fail_running_runs_sync, error)

    async def list_sessions(self) -> list[AgentFlowSessionSummary]:
        """Return known playthrough sessions for the UI sidebar."""
        return await asyncio.to_thread(self._list_sessions_sync)

    async def list_events(
        self,
        session_id: str | None = None,
        *,
        limit: int = 200,
    ) -> list[AgentFlowEvent]:
        """Return recent raw Skyrim events."""
        return await asyncio.to_thread(self._list_events_sync, session_id, limit)

    async def list_runs(
        self,
        session_id: str | None = None,
        *,
        limit: int = 100,
    ) -> list[AgentFlowRun]:
        """Return recent narration runs."""
        return await asyncio.to_thread(self._list_runs_sync, session_id, limit)

    async def get_run(self, run_id: str) -> AgentFlowRunDetail | None:
        """Return one narration run plus its scratch evidence."""
        return await asyncio.to_thread(self._get_run_sync, run_id)

    async def compact_if_needed(
        self,
        request: NarrationRequest,
        *,
        max_serialized_chars: int,
        tail_turns: int,
        compactor: AgentContextCompactor,
    ) -> bool:
        """Compact active canonical context if it exceeds the serialized-size budget."""
        if await self.active_serialized_chars(request.session_id) <= max_serialized_chars:
            return False

        return await self.compact(request, tail_turns=tail_turns, compactor=compactor)

    async def compact(
        self,
        request: NarrationRequest,
        *,
        tail_turns: int,
        compactor: AgentContextCompactor,
    ) -> bool:
        """Force a canonical context checkpoint with the requested recent turn tail."""
        entries = await self.get_entries(request.session_id)
        tail_entries = _tail_entries(entries, tail_turns)
        tail_row_ids = {entry.row_id for entry in tail_entries}
        entries_to_compact = [entry for entry in entries if entry.row_id not in tail_row_ids]
        if not entries_to_compact:
            return False

        compacted_items = await compactor.compact(
            request.session_id,
            [entry.item for entry in entries_to_compact],
        )
        if not compacted_items:
            return False

        await asyncio.to_thread(
            self._replace_active_entries_sync,
            request,
            compacted_items,
            tail_entries,
        )
        return True

    def _initialize(self) -> None:
        with self._lock:
            if not self._table_exists(_EVENTS_TABLE):
                self._connection.from_arrow(AgentContextRecord.to_arrow_table([])).create(
                    _EVENTS_TABLE
                )
            if not self._table_exists(_SKYRIM_EVENTS_TABLE):
                self._connection.from_arrow(SkyrimEventRecord.to_arrow_table([])).create(
                    _SKYRIM_EVENTS_TABLE
                )
            if not self._table_exists(_RUNS_TABLE):
                self._connection.from_arrow(AgentRunRecord.to_arrow_table([])).create(_RUNS_TABLE)
            if not self._table_exists(_STEPS_TABLE):
                self._connection.from_arrow(AgentRunStepRecord.to_arrow_table([])).create(
                    _STEPS_TABLE
                )

    def _get_entries_sync(
        self,
        session_id: str,
        limit: int | None,
    ) -> list[AgentContextEntry]:
        self._ensure_open()
        with self._lock:
            relation = self._active_session_events(session_id).sort(_column(_ROW_ID).asc())
            if limit is not None:
                relation = (
                    relation.sort(_column(_ROW_ID).desc()).limit(limit).sort(_column(_ROW_ID).asc())
                )
            rows = relation.project(
                *_context_columns(),
            ).fetchall()
        return [_entry_from_row(row) for row in rows]

    def _active_serialized_chars_sync(self, session_id: str) -> int:
        self._ensure_open()
        with self._lock:
            rows = (
                self._active_session_events(session_id).project(_column(_CONTEXT_ITEM)).fetchall()
            )
        return sum(len(cast(str, context_item)) for (context_item,) in rows)

    def _commit_turn_sync(
        self,
        request: NarrationRequest,
        run_id: str,
        event_text: str,
        assistant_text: str,
    ) -> None:
        self._ensure_open()
        with self._lock:
            records = [
                AgentContextRecord.from_context_item(
                    request=request,
                    row_id=self._next_row_id,
                    kind="event",
                    item=event_input_item(event_text),
                    run_id=run_id,
                ),
                AgentContextRecord.from_context_item(
                    request=request,
                    row_id=self._next_row_id + 1,
                    kind="assistant",
                    item=assistant_response_item(assistant_text),
                    run_id=run_id,
                ),
            ]
            self._insert_records(records)

    def _record_skyrim_event_sync(
        self,
        request: SkyrimEventSubmissionRequest,
        sequence: int,
    ) -> None:
        self._ensure_open()
        with self._lock:
            record = SkyrimEventRecord.from_submission(
                request,
                row_id=self._next_skyrim_event_row_id,
                sequence=sequence,
            )
            self._connection.from_arrow(SkyrimEventRecord.to_arrow_table([record])).insert_into(
                _SKYRIM_EVENTS_TABLE
            )
            self._next_skyrim_event_row_id += 1

    def _start_run_sync(self, request: NarrationRequest, run_id: str, event_input: str) -> None:
        self._ensure_open()
        with self._lock:
            record = AgentRunRecord.from_request(request, run_id=run_id)
            self._connection.from_arrow(AgentRunRecord.to_arrow_table([record])).insert_into(
                _RUNS_TABLE
            )
            self._next_step_index_by_run[run_id] = 1
            self._record_step_sync(
                run_id,
                "event_batch",
                "Received narration event batch",
                request.model_dump(mode="json"),
                {"event_input": event_input},
                None,
            )

    def _record_step_sync(  # noqa: PLR0913
        self,
        run_id: str,
        kind: FlowStepKind,
        title: str,
        input: object,
        output: object,
        elapsed_ms: int | None,
    ) -> None:
        self._ensure_open()
        with self._lock:
            step_index = self._next_step_index_by_run.get(run_id)
            if step_index is None:
                step_index = self._read_next_step_index(run_id)
            step = AgentRunStepRecord.build(
                row_id=self._next_step_row_id,
                run_id=run_id,
                step_index=step_index,
                kind=kind,
                title=title,
                input=input,
                output=output,
                elapsed_ms=elapsed_ms,
            )
            self._connection.from_arrow(AgentRunStepRecord.to_arrow_table([step])).insert_into(
                _STEPS_TABLE
            )
            self._next_step_row_id += 1
            self._next_step_index_by_run[run_id] = step_index + 1

    def _complete_run_sync(self, run_id: str, voiceover: NarrationVoiceOver) -> None:
        self._ensure_open()
        with self._lock:
            self._runs().update(
                {
                    _STATUS: _value("completed"),
                    _COMPLETED_AT: _value(_now()),
                    _VOICEOVER_JSON: _value(_dump_json(voiceover.model_dump(mode="json"))),
                    _ERROR: _value(None),
                },
                condition=_column(_RUN_ID) == _value(run_id),
            )

    def _fail_run_sync(self, run_id: str, error: str) -> None:
        self._ensure_open()
        with self._lock:
            self._runs().update(
                {
                    _STATUS: _value("failed"),
                    _COMPLETED_AT: _value(_now()),
                    _ERROR: _value(error),
                },
                condition=_column(_RUN_ID) == _value(run_id),
            )

    def _fail_running_runs_sync(self, error: str) -> int:
        self._ensure_open()
        with self._lock:
            run_ids = [
                cast(str, row[0])
                for row in (
                    self._runs()
                    .filter(_column(_STATUS) == _value("running"))
                    .project(_column(_RUN_ID))
                    .fetchall()
                )
            ]
            if not run_ids:
                return 0

            self._runs().update(
                {
                    _STATUS: _value("failed"),
                    _COMPLETED_AT: _value(_now()),
                    _ERROR: _value(error),
                },
                condition=_column(_STATUS) == _value("running"),
            )
            for run_id in run_ids:
                self._record_step_sync(
                    run_id,
                    "error",
                    "Backend startup marked stale run failed",
                    None,
                    {"error": error},
                    None,
                )
            return len(run_ids)

    def _list_sessions_sync(self) -> list[AgentFlowSessionSummary]:
        self._ensure_open()
        sessions: dict[str, AgentFlowSessionSummary] = {}
        with self._lock:
            event_records = [
                record.to_public() for record in self._skyrim_event_records(None, 5000)
            ]
            runs = self._public_runs(None, 1000)

        for event in event_records:
            current = sessions.get(event.session_id)
            if current is None:
                sessions[event.session_id] = AgentFlowSessionSummary(
                    session_id=event.session_id,
                    save_id=event.save_id,
                    last_seen_at=event.time,
                    event_count=1,
                    run_count=0,
                )
                continue
            sessions[event.session_id] = current.model_copy(
                update={
                    "save_id": event.save_id,
                    "last_seen_at": max(current.last_seen_at, event.time),
                    "event_count": current.event_count + 1,
                }
            )

        for run in runs:
            last_seen_at = run.completed_at or run.created_at
            current = sessions.get(run.session_id)
            if current is None:
                sessions[run.session_id] = AgentFlowSessionSummary(
                    session_id=run.session_id,
                    save_id=run.save_id,
                    last_seen_at=last_seen_at,
                    event_count=0,
                    run_count=1,
                    latest_response=run.response_text,
                )
                continue
            sessions[run.session_id] = current.model_copy(
                update={
                    "save_id": run.save_id,
                    "last_seen_at": max(current.last_seen_at, last_seen_at),
                    "run_count": current.run_count + 1,
                    "latest_response": run.response_text or current.latest_response,
                }
            )

        return sorted(sessions.values(), key=lambda item: item.last_seen_at, reverse=True)

    def _list_events_sync(self, session_id: str | None, limit: int) -> list[AgentFlowEvent]:
        self._ensure_open()
        with self._lock:
            records = self._skyrim_event_records(session_id, limit)
        return [record.to_public() for record in records]

    def _list_runs_sync(self, session_id: str | None, limit: int) -> list[AgentFlowRun]:
        self._ensure_open()
        with self._lock:
            return self._public_runs(session_id, limit)

    def _get_run_sync(self, run_id: str) -> AgentFlowRunDetail | None:
        self._ensure_open()
        with self._lock:
            row = (
                self._runs()
                .filter(_column(_RUN_ID) == _value(run_id))
                .project(*_run_columns())
                .fetchone()
            )
            if row is None:
                return None
            run = self._run_to_public(_run_record_from_row(row))
            step_rows = (
                self._steps()
                .filter(_column(_RUN_ID) == _value(run_id))
                .sort(_column(_STEP_INDEX).asc())
                .project(*_step_columns())
                .fetchall()
            )
        return AgentFlowRunDetail(
            run=run,
            steps=[_step_record_from_row(row).to_public() for row in step_rows],
        )

    def _public_runs(self, session_id: str | None, limit: int) -> list[AgentFlowRun]:
        return [self._run_to_public(record) for record in self._run_records(session_id, limit)]

    def _run_to_public(self, run: AgentRunRecord) -> AgentFlowRun:
        event_entry = self._run_context_entry(run.run_id, "event")
        assistant_entry = self._run_context_entry(run.run_id, "assistant")
        event_batch_step = self._first_step(run.run_id, "event_batch")
        event_input = _context_text(event_entry) or _step_event_input(event_batch_step)
        response_text = _context_text(assistant_entry)
        request = _step_input(event_batch_step)
        return AgentFlowRun(
            run_id=run.run_id,
            session_id=run.session_id,
            save_id=run.save_id,
            status=run.status,
            created_at=run.created_at,
            completed_at=run.completed_at,
            location=run.location,
            game_time=run.game_time,
            event_count=run.event_count,
            new_event_start_index=run.new_event_start_index,
            request=request,
            event_input=event_input,
            response_text=response_text,
            voiceover=(
                NarrationVoiceOver.model_validate(_load_json(run.voiceover_json))
                if run.voiceover_json
                else None
            ),
            error=run.error,
        )

    def _run_context_entry(
        self,
        run_id: str,
        kind: AgentContextKind,
    ) -> AgentContextEntry | None:
        row = (
            self._events()
            .filter((_column(_RUN_ID) == _value(run_id)) & (_column(_KIND) == _value(kind)))
            .sort(_column(_ROW_ID).desc())
            .limit(1)
            .project(*_context_columns())
            .fetchone()
        )
        return _entry_from_row(row) if row else None

    def _first_step(self, run_id: str, kind: FlowStepKind) -> AgentRunStepRecord | None:
        row = (
            self._steps()
            .filter((_column(_RUN_ID) == _value(run_id)) & (_column(_KIND) == _value(kind)))
            .sort(_column(_STEP_INDEX).asc())
            .limit(1)
            .project(*_step_columns())
            .fetchone()
        )
        return _step_record_from_row(row) if row else None

    def _replace_active_entries_sync(
        self,
        request: NarrationRequest,
        compacted_items: Sequence[TResponseInputItem],
        tail_entries: Sequence[AgentContextEntry],
    ) -> None:
        self._ensure_open()
        with self._lock:
            self._events().update(
                {_ACTIVE: False},
                condition=self._session_filter(request.session_id),
            )
            compacted_records = [
                AgentContextRecord.from_context_item(
                    request=request,
                    row_id=row_id,
                    kind="compaction",
                    item=item,
                )
                for row_id, item in zip(
                    range(self._next_row_id, self._next_row_id + len(compacted_items)),
                    compacted_items,
                    strict=True,
                )
            ]
            self._insert_records(
                [
                    *compacted_records,
                    *[
                        AgentContextRecord.from_entry(
                            entry=entry,
                            row_id=row_id,
                        )
                        for row_id, entry in zip(
                            range(
                                self._next_row_id + len(compacted_records),
                                self._next_row_id + len(compacted_records) + len(tail_entries),
                            ),
                            tail_entries,
                            strict=True,
                        )
                    ],
                ]
            )

    def _insert_records(self, records: Sequence[AgentContextRecord]) -> None:
        if not records:
            return
        self._connection.from_arrow(AgentContextRecord.to_arrow_table(records)).insert_into(
            _EVENTS_TABLE
        )
        self._next_row_id += len(records)

    def _skyrim_event_records(
        self,
        session_id: str | None,
        limit: int,
    ) -> list[SkyrimEventRecord]:
        relation = self._skyrim_events().sort(_column(_ROW_ID).desc()).limit(limit)
        if session_id is not None:
            relation = (
                self._skyrim_events()
                .filter(_column(_SESSION_ID) == _value(session_id))
                .sort(_column(_ROW_ID).desc())
                .limit(limit)
            )
        return [
            _skyrim_event_record_from_row(row)
            for row in relation.project(*_skyrim_event_columns()).fetchall()
        ]

    def _run_records(
        self,
        session_id: str | None,
        limit: int,
    ) -> list[AgentRunRecord]:
        relation = self._runs().sort(_column(_CREATED_AT).desc()).limit(limit)
        if session_id is not None:
            relation = (
                self._runs()
                .filter(_column(_SESSION_ID) == _value(session_id))
                .sort(_column(_CREATED_AT).desc())
                .limit(limit)
            )
        return [_run_record_from_row(row) for row in relation.project(*_run_columns()).fetchall()]

    def _read_next_row_id(self) -> int:
        self._ensure_open()
        with self._lock:
            row = self._events().max(_ROW_ID).fetchone()
        max_row_id = cast(int | None, row[0] if row is not None else None)
        if max_row_id is None:
            return 1
        return max_row_id + 1

    def _read_table_next_row_id(self, table_name: str) -> int:
        self._ensure_open()
        with self._lock:
            row = (
                self._connection.table(table_name)
                .sort(_column(_ROW_ID).desc())
                .limit(1)
                .project(_column(_ROW_ID))
                .fetchone()
            )
        if row is None:
            return 1
        return cast(int, row[0]) + 1

    def _read_next_step_indices(self) -> dict[str, int]:
        self._ensure_open()
        with self._lock:
            rows = self._steps().project(_column(_RUN_ID), _column(_STEP_INDEX)).fetchall()

        next_indices: dict[str, int] = {}
        for row in rows:
            run_id = cast(str | None, row[0])
            step_index = cast(int | None, row[1])
            if run_id is None or step_index is None:
                continue
            next_indices[run_id] = max(next_indices.get(run_id, 1), step_index + 1)
        return next_indices

    def _read_next_step_index(self, run_id: str) -> int:
        row = (
            self._steps()
            .filter(_column(_RUN_ID) == _value(run_id))
            .sort(_column(_STEP_INDEX).desc())
            .limit(1)
            .project(_column(_STEP_INDEX))
            .fetchone()
        )
        if row is None:
            return 1
        return cast(int, row[0]) + 1

    def _events(self) -> duckdb.DuckDBPyRelation:
        return self._connection.table(_EVENTS_TABLE)

    def _skyrim_events(self) -> duckdb.DuckDBPyRelation:
        return self._connection.table(_SKYRIM_EVENTS_TABLE)

    def _runs(self) -> duckdb.DuckDBPyRelation:
        return self._connection.table(_RUNS_TABLE)

    def _steps(self) -> duckdb.DuckDBPyRelation:
        return self._connection.table(_STEPS_TABLE)

    def _session_events(self, session_id: str) -> duckdb.DuckDBPyRelation:
        return self._events().filter(self._session_filter(session_id))

    def _active_session_events(self, session_id: str) -> duckdb.DuckDBPyRelation:
        return self._session_events(session_id).filter(_column(_ACTIVE) == _value(True))

    def _session_filter(self, session_id: str) -> duckdb.Expression:
        return _column(_SESSION_ID) == _value(session_id)

    def _table_exists(self, table_name: str) -> bool:
        try:
            self._connection.table(table_name).limit(0).fetchall()
        except duckdb.CatalogException:
            return False
        return True

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("DuckDBAgentContextStore is closed.")


def event_input_item(text: str) -> TResponseInputItem:
    """Build the durable user input item for one gameplay event."""
    return cast(TResponseInputItem, {"role": "user", "content": text})


def assistant_response_item(text: str) -> TResponseInputItem:
    """Build the durable assistant response item for one narration output."""
    return cast(
        TResponseInputItem,
        {
            "type": "message",
            "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        },
    )


def _tail_entries(entries: Sequence[AgentContextEntry], tail_turns: int) -> list[AgentContextEntry]:
    if tail_turns <= 0:
        return []
    durable_tail = [entry for entry in entries if entry.kind in {"event", "assistant"}][
        -(tail_turns * 2) :
    ]
    tail_row_ids = {entry.row_id for entry in durable_tail}
    return [entry for entry in entries if entry.row_id in tail_row_ids]


def _entry_from_row(row: tuple[object, ...]) -> AgentContextEntry:
    return AgentContextEntry(
        session_id=cast(str, row[0]),
        save_id=cast(str, row[1]),
        row_id=cast(int, row[2]),
        run_id=cast(str | None, row[3]),
        kind=cast(AgentContextKind, row[4]),
        type=cast(str, row[5]),
        data=cast(str, row[6]),
        time=cast(datetime, row[7]),
        item=cast(TResponseInputItem, json.loads(cast(str, row[8]))),
    )


def _dump_context_item(item: TResponseInputItem) -> str:
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"))


def _context_columns() -> list[duckdb.Expression]:
    return [
        _column(_SESSION_ID),
        _column(_SAVE_ID),
        _column(_ROW_ID),
        _column(_RUN_ID),
        _column(_KIND),
        _column(_TYPE),
        _column(_DATA),
        _column(_TIME),
        _column(_CONTEXT_ITEM),
    ]


def _skyrim_event_columns() -> list[duckdb.Expression]:
    return [
        _column(_ROW_ID),
        _column(_SESSION_ID),
        _column(_SAVE_ID),
        _column(_SEQUENCE),
        _column(_EVENT_TYPE),
        _column(_SOURCE),
        _column(_SCOPE),
        _column(_SEARCH_TEXT),
        _column(_LOCATION),
        _column(_GAME_TIME),
        _column(_PAYLOAD_JSON),
        _column(_TIME),
    ]


def _run_columns() -> list[duckdb.Expression]:
    return [
        _column(_RUN_ID),
        _column(_SESSION_ID),
        _column(_SAVE_ID),
        _column(_STATUS),
        _column(_CREATED_AT),
        _column(_COMPLETED_AT),
        _column(_LOCATION),
        _column(_GAME_TIME),
        _column(_EVENT_COUNT),
        _column(_NEW_EVENT_START_INDEX),
        _column(_VOICEOVER_JSON),
        _column(_ERROR),
    ]


def _step_columns() -> list[duckdb.Expression]:
    return [
        _column(_ROW_ID),
        _column(_RUN_ID),
        _column(_STEP_INDEX),
        _column(_KIND),
        _column(_TITLE),
        _column(_TIME),
        _column(_ELAPSED_MS),
        _column(_INPUT_JSON),
        _column(_OUTPUT_JSON),
    ]


def _skyrim_event_record_from_row(row: tuple[object, ...]) -> SkyrimEventRecord:
    return SkyrimEventRecord(
        row_id=cast(int, row[0]),
        session_id=cast(str, row[1]),
        save_id=cast(str, row[2]),
        sequence=cast(int, row[3]),
        event_type=cast(str, row[4]),
        source=cast(str, row[5]),
        scope=cast(str, row[6]),
        search_text=cast(str, row[7]),
        location=cast(str, row[8]),
        game_time=cast(str, row[9]),
        payload_json=cast(str, row[10]),
        time=cast(datetime, row[11]),
    )


def _run_record_from_row(row: tuple[object, ...]) -> AgentRunRecord:
    return AgentRunRecord(
        run_id=cast(str, row[0]),
        session_id=cast(str, row[1]),
        save_id=cast(str, row[2]),
        status=cast(FlowRunStatus, row[3]),
        created_at=cast(datetime, row[4]),
        completed_at=cast(datetime | None, row[5]),
        location=cast(str, row[6]),
        game_time=cast(str, row[7]),
        event_count=cast(int, row[8]),
        new_event_start_index=cast(int, row[9]),
        voiceover_json=cast(str | None, row[10]),
        error=cast(str | None, row[11]),
    )


def _step_record_from_row(row: tuple[object, ...]) -> AgentRunStepRecord:
    return AgentRunStepRecord(
        row_id=cast(int, row[0]),
        run_id=cast(str, row[1]),
        step_index=cast(int, row[2]),
        kind=cast(FlowStepKind, row[3]),
        title=cast(str, row[4]),
        time=cast(datetime, row[5]),
        elapsed_ms=cast(int | None, row[6]),
        input_json=cast(str, row[7]),
        output_json=cast(str, row[8]),
    )


def _context_text(entry: AgentContextEntry | None) -> str | None:
    if entry is None:
        return None
    item = cast(Mapping[str, object], entry.item)
    if item.get("role") == "user":
        content = item.get("content", "")
        return content if isinstance(content, str) else str(content)
    content = item.get("content")
    if isinstance(content, list):
        for raw_part in cast(list[object], content):
            if isinstance(raw_part, Mapping):
                part = cast(Mapping[str, object], raw_part)
                text = part.get("text")
                if isinstance(text, str):
                    return text
    return str(item)


def _step_input(step: AgentRunStepRecord | None) -> NarrationRequest:
    if step is None:
        raise ValueError("narration run is missing its event batch step.")
    return NarrationRequest.model_validate(_load_json(step.input_json))


def _step_event_input(step: AgentRunStepRecord | None) -> str:
    if step is None:
        return ""
    output = _load_json(step.output_json)
    if isinstance(output, Mapping):
        output_mapping = cast(Mapping[str, object], output)
        event_input = output_mapping.get("event_input")
        if isinstance(event_input, str):
            return event_input
    return ""


def _dump_json(value: object) -> str:
    return json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )


def _load_json(value: str) -> object:
    return json.loads(value)


def _jsonable(value: object) -> object:
    result: object
    if isinstance(value, BaseModel):
        result = _jsonable(value.model_dump(mode="json", exclude_none=True))
    elif isinstance(value, Mapping):
        mapping = cast(Mapping[object, object], value)
        result = {str(key): _jsonable(item) for key, item in mapping.items()}
    elif isinstance(value, list | tuple):
        sequence = cast(list[object] | tuple[object, ...], value)
        result = [_jsonable(item) for item in sequence]
    elif isinstance(value, Path):
        result = str(value)
    elif isinstance(value, str | int | float | bool) or value is None:
        result = value
    else:
        result = str(value)
    return result


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _column(name: str) -> duckdb.Expression:
    return duckdb.ColumnExpression(name)


def _value(value: DuckDBScalar) -> duckdb.Expression:
    return duckdb.ConstantExpression(value)


def _always_compact(_context: dict[str, Any]) -> bool:
    return True
