"""Typed Skyrim integration models and agent-request adapters."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, PrivateAttr

from narraitor.agent.models import (
    GameplayEvent,
    NarrationRequest,
    NonEmptyStr,
    TimeOfDayStr,
)

type ActorSex = Literal["female", "male", "unknown"]
type EventScope = Literal["player", "tracked_actor", "nearby", "global"]
type EventSource = Literal["skse_cpp", "papyrus"]
type NarrationDeliveryStatus = Literal["started", "failed"]
DEFAULT_SKYRIM_MAX_OUTPUT_CHARS = 2048


class ActorRef(BaseModel):
    """Runtime actor identity from Skyrim."""

    model_config = ConfigDict(frozen=True)

    display_name: NonEmptyStr
    race: NonEmptyStr | None = None
    sex: ActorSex = "unknown"
    voice_type: NonEmptyStr | None = None


class DialogueLine(BaseModel):
    """One completed dialogue line."""

    model_config = ConfigDict(frozen=True)

    speaker: ActorRef
    text: NonEmptyStr
    time: datetime | None = None


class DialogueTranscript(BaseModel):
    """Dialogue transcript sent after the dialogue ends."""

    model_config = ConfigDict(frozen=True)

    participants: Annotated[list[ActorRef], Field(min_length=1)]
    lines: Annotated[list[DialogueLine], Field(min_length=1)]
    started_at: datetime | None = None
    ended_at: datetime

    def render(self) -> str:
        """Render transcript lines for the narrator event stream."""
        participants = ", ".join(actor.display_name for actor in self.participants)
        lines = "\n".join(f"{line.speaker.display_name}: {line.text}" for line in self.lines)
        return f"participants: {participants}\n{lines}"


class SkyrimEvent(BaseModel):
    """One event emitted by the SKSE/Papyrus bridge."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    _observed_at: datetime = PrivateAttr(default_factory=datetime.now)

    type: NonEmptyStr
    search_text: NonEmptyStr
    source: EventSource = "skse_cpp"
    scope: EventScope = "player"
    payload: dict[str, Any] = Field(default_factory=dict[str, Any])

    def to_gameplay_event(self) -> GameplayEvent:
        """Convert a Skyrim event to the source-agnostic agent event."""
        return GameplayEvent(
            type=self.type,
            search_text=self.search_text,
            payload=self.payload or {"description": self.search_text},
            time=self._observed_at,
        )


class SkyrimEventSubmissionRequest(BaseModel):
    """One observed event submitted by the Skyrim integration."""

    model_config = ConfigDict(frozen=True)

    session_id: NonEmptyStr
    save_id: NonEmptyStr
    location: NonEmptyStr
    game_time: TimeOfDayStr
    event: SkyrimEvent
    max_output_chars: PositiveInt = DEFAULT_SKYRIM_MAX_OUTPUT_CHARS

    def to_narration_request(
        self,
        events: list[SkyrimEvent],
        *,
        new_event_start_index: int = 1,
    ) -> NarrationRequest:
        """Create a generic narration request from the backend-selected event tail."""
        return NarrationRequest(
            session_id=self.session_id,
            save_id=self.save_id,
            location=self.location,
            game_time=self.game_time,
            events=[event.to_gameplay_event() for event in events],
            new_event_start_index=new_event_start_index,
            max_output_chars=self.max_output_chars,
        )


class SkyrimNarrationPollRequest(BaseModel):
    """Request from Skyrim asking whether a narration turn is ready."""

    model_config = ConfigDict(frozen=True)

    session_id: NonEmptyStr
    save_id: NonEmptyStr
    location: NonEmptyStr
    game_time: TimeOfDayStr
    max_output_chars: PositiveInt = DEFAULT_SKYRIM_MAX_OUTPUT_CHARS

    def to_narration_request(
        self,
        events: list[SkyrimEvent],
        *,
        new_event_start_index: int,
    ) -> NarrationRequest:
        """Create a generic narration request from the backend-selected event tail."""
        return NarrationRequest(
            session_id=self.session_id,
            save_id=self.save_id,
            location=self.location,
            game_time=self.game_time,
            events=[event.to_gameplay_event() for event in events],
            new_event_start_index=new_event_start_index,
            max_output_chars=self.max_output_chars,
        )


class SkyrimNarrationAckRequest(BaseModel):
    """Skyrim confirms whether a generated narration was accepted for playback."""

    model_config = ConfigDict(frozen=True)

    session_id: NonEmptyStr
    save_id: NonEmptyStr
    run_id: NonEmptyStr
    status: NarrationDeliveryStatus


def dialogue_transcript_event(
    transcript: DialogueTranscript,
) -> SkyrimEvent:
    """Build the canonical event for dialogue that has just ended."""
    return SkyrimEvent(
        type="dialogue_transcript",
        search_text=", ".join(actor.display_name for actor in transcript.participants),
        source="papyrus",
        scope="player",
        payload=transcript.model_dump(mode="json"),
    )
