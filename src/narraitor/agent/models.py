"""Public request/response models for narrator agent calls."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, model_validator

MAX_GAMEPLAY_EVENTS = 1000
DEFAULT_MAX_OUTPUT_CHARS = 2048
MAX_OUTPUT_CHARS = 10240
DEFAULT_VOICEOVER_SAMPLE_RATE_HZ = 48_000

type NonEmptyStr = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
type EventBatch = Annotated[
    list["GameplayEvent"],
    Field(min_length=1, max_length=MAX_GAMEPLAY_EVENTS),
]
type TimeOfDayStr = Annotated[
    str,
    StringConstraints(
        pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$",
        strip_whitespace=True,
    ),
]
type SpeechFormat = Literal["wav"]


class GameplayEvent(BaseModel):
    """One gameplay event emitted by the Skyrim integration."""

    model_config = ConfigDict(frozen=True)

    type: NonEmptyStr = Field(description="Gameplay event type.")
    search_text: NonEmptyStr = Field(description="Plain text used for automatic RAG prefetch.")
    payload: dict[str, Any] = Field(
        default_factory=dict[str, Any],
        description="Structured gameplay event details passed to the narrator.",
    )
    time: datetime = Field(description="Event timestamp.")

    @property
    def event_time(self) -> datetime:
        """Typed alias for code that should not refer to the JSON field named 'time'."""
        return self.time

    @property
    def context_data(self) -> str:
        """Compact text used for canonical context metadata."""
        return self.search_text


class NarrationRequest(BaseModel):
    """One narration turn requested by the game/backend."""

    model_config = ConfigDict(frozen=True)

    session_id: NonEmptyStr = Field(description="Agent session id used to partition context.")
    save_id: NonEmptyStr = Field(description="Skyrim save name recorded with the event batch.")
    location: NonEmptyStr = Field(description="Current in-game location visible to the narrator.")
    game_time: TimeOfDayStr = Field(
        description="Current in-game time of day in 24-hour HH:MM format."
    )
    events: EventBatch = Field(
        description="Chronological retained gameplay event context for this narration turn."
    )
    new_event_start_index: PositiveInt = Field(
        default=1,
        description="One-based index of the first event that has not been narrated yet.",
    )
    max_output_chars: PositiveInt = Field(
        default=DEFAULT_MAX_OUTPUT_CHARS,
        le=MAX_OUTPUT_CHARS,
        description="Soft output budget requested from the narrator.",
    )

    @model_validator(mode="after")
    def validate_new_event_start_index(self) -> Self:
        """The new-event boundary must point into the retained event list."""
        if self.new_event_start_index > len(self.events):
            raise ValueError("new_event_start_index cannot exceed the number of events.")
        return self

    @property
    def new_events(self) -> list[GameplayEvent]:
        """Events that have not yet been answered by a narration turn."""
        return self.events[self.new_event_start_index - 1 :]

    @property
    def previous_events(self) -> list[GameplayEvent]:
        """Retained context events that were already answered by earlier narration."""
        return self.events[: self.new_event_start_index - 1]

    @property
    def event_time(self) -> datetime:
        """Latest event timestamp in this narration turn."""
        return self.events[-1].event_time

    @property
    def context_type(self) -> str:
        """Compact type label for canonical context rows."""
        if len(self.events) == 1:
            return self.events[0].type
        return "event_batch"

    @property
    def context_data(self) -> str:
        """Compact data label for canonical context rows."""
        if len(self.events) == 1:
            return self.events[0].context_data
        return f"{len(self.events)} gameplay events"


class NarrationVoiceOver(BaseModel):
    """Voice-over artifact generated for one narration response."""

    model_config = ConfigDict(frozen=True)

    path: Path
    url: str
    model: NonEmptyStr
    voice: NonEmptyStr
    format: SpeechFormat = "wav"
    sample_rate_hz: PositiveInt = DEFAULT_VOICEOVER_SAMPLE_RATE_HZ
    size_bytes: PositiveInt
    text_chars: PositiveInt
    duration_ms: PositiveInt


class NarrationResponse(BaseModel):
    """Narration generated for one request."""

    model_config = ConfigDict(frozen=True)

    run_id: NonEmptyStr = Field(default_factory=lambda: uuid4().hex)
    text: NonEmptyStr
    subtitle_text: NonEmptyStr
    model: NonEmptyStr
    voiceover: NarrationVoiceOver
