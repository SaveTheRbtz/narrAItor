import asyncio
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import cast

from agents.items import TResponseInputItem
from pydantic import ValidationError

from narraitor.agent.context import (
    AgentContextRecord,
    DuckDBAgentContextStore,
    ScratchAgentSession,
    assistant_response_item,
    event_input_item,
)
from narraitor.agent.models import GameplayEvent, NarrationRequest

EVENT_TIME = datetime.fromisoformat("2026-05-15T12:30:00")


def test_scratch_agent_session_keeps_transient_run_items_in_memory() -> None:
    first = input_item("user", "canonical")
    scratch = ScratchAgentSession("session-a", [first])
    tool_output = tool_output_item("temporary retrieval result")

    asyncio.run(scratch.add_items([tool_output]))

    assert asyncio.run(scratch.get_items()) == [first, tool_output]
    assert asyncio.run(scratch.get_items(limit=1)) == [tool_output]
    assert asyncio.run(scratch.pop_item()) == tool_output
    assert asyncio.run(scratch.get_items()) == [first]


def test_duckdb_agent_context_store_commits_only_event_and_assistant(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "agent.duckdb"
    request = narration_request(
        session_id="session-a",
        save_id="Save 1",
        data="Dragon near Whiterun",
    )

    store = DuckDBAgentContextStore(db_path)
    try:
        asyncio.run(
            store.commit_turn(
                request,
                run_id="run-a",
                event_text="event text",
                assistant_text="assistant text",
            )
        )
    finally:
        store.close()

    reopened = DuckDBAgentContextStore(db_path)
    try:
        entries = asyncio.run(reopened.get_entries("session-a"))
        assert [entry.kind for entry in entries] == ["event", "assistant"]
        assert asyncio.run(reopened.get_items("session-a")) == [
            event_input_item("event text"),
            assistant_response_item("assistant text"),
        ]
        assert asyncio.run(reopened.get_items("session-a", limit=1)) == [
            assistant_response_item("assistant text")
        ]
    finally:
        reopened.close()


def test_duckdb_agent_context_store_partitions_by_session_not_save(tmp_path: Path) -> None:
    store = DuckDBAgentContextStore(tmp_path / "agent.duckdb")
    try:
        asyncio.run(
            store.commit_turn(
                narration_request(session_id="session-a", save_id="Save 1", data="first"),
                run_id="run-a",
                event_text="first",
                assistant_text="first response",
            )
        )
        asyncio.run(
            store.commit_turn(
                narration_request(session_id="session-b", save_id="Save 1", data="second"),
                run_id="run-b",
                event_text="second",
                assistant_text="second response",
            )
        )

        assert asyncio.run(store.get_items("session-a")) == [
            event_input_item("first"),
            assistant_response_item("first response"),
        ]
        assert asyncio.run(store.get_items("session-b")) == [
            event_input_item("second"),
            assistant_response_item("second response"),
        ]
    finally:
        store.close()


def test_duckdb_agent_context_store_compacts_checkpoint_plus_tail(tmp_path: Path) -> None:
    store = DuckDBAgentContextStore(tmp_path / "agent.duckdb")
    request = narration_request(session_id="session-a", save_id="Save 1", data="turn")
    compactor = FakeCompactor([input_item("assistant", "compacted state")])

    try:
        for index in range(3):
            asyncio.run(
                store.commit_turn(
                    narration_request(
                        session_id="session-a",
                        save_id="Save 1",
                        data=f"turn {index}",
                    ),
                    run_id=f"run-{index}",
                    event_text=f"event {index}",
                    assistant_text=f"response {index}",
                )
            )

        compacted = asyncio.run(
            store.compact_if_needed(
                request,
                max_serialized_chars=1,
                tail_turns=1,
                compactor=compactor,
            )
        )

        entries = asyncio.run(store.get_entries("session-a"))
        assert compacted
        assert [entry.kind for entry in entries] == ["compaction", "event", "assistant"]
        assert asyncio.run(store.get_items("session-a")) == [
            input_item("assistant", "compacted state"),
            event_input_item("event 2"),
            assistant_response_item("response 2"),
        ]
        assert compactor.items_seen == [
            event_input_item("event 0"),
            assistant_response_item("response 0"),
            event_input_item("event 1"),
            assistant_response_item("response 1"),
        ]
    finally:
        store.close()


def test_agent_context_record_validates_and_materializes_arrow() -> None:
    request = narration_request(session_id="session-a", save_id="Save 1", data="fixture")
    row = AgentContextRecord.from_context_item(
        request=request,
        row_id=1,
        kind="event",
        item=input_item("user", "first"),
    )

    table = AgentContextRecord.to_arrow_table([row])

    assert table.column_names == [
        "session_id",
        "save_id",
        "row_id",
        "run_id",
        "kind",
        "type",
        "data",
        "time",
        "context_item",
        "active",
    ]
    assert table.column("session_id").to_pylist() == ["session-a"]
    assert table.column("kind").to_pylist() == ["event"]


def test_agent_context_record_rejects_invalid_rows() -> None:
    request = narration_request(session_id="session-a", save_id="Save 1", data="fixture")

    try:
        AgentContextRecord.from_context_item(
            request=request,
            row_id=0,
            kind="event",
            item=input_item("user", "first"),
        )
    except ValidationError as exc:
        assert "row_id" in str(exc)
    else:
        raise AssertionError("invalid row should fail validation")


class FakeCompactor:
    def __init__(self, result: list[TResponseInputItem]) -> None:
        self._result = result
        self.items_seen: list[TResponseInputItem] = []

    async def compact(
        self,
        session_id: str,
        items: Sequence[TResponseInputItem],
    ) -> list[TResponseInputItem]:
        assert session_id == "session-a"
        self.items_seen = list(items)
        return self._result


def input_item(role: str, text: str) -> TResponseInputItem:
    return cast(
        TResponseInputItem,
        {
            "type": "message",
            "role": role,
            "content": [{"type": "input_text", "text": text}],
        },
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


def narration_request(session_id: str, save_id: str, data: str) -> NarrationRequest:
    return NarrationRequest(
        session_id=session_id,
        save_id=save_id,
        location="Whiterun",
        game_time="18:00",
        events=[
            GameplayEvent(
                type="fixture",
                search_text=data,
                payload={"description": data},
                time=EVENT_TIME,
            )
        ],
    )
