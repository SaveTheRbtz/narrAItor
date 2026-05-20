"""Backend-side event tailing for the Skyrim bridge."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from time import monotonic
from typing import Protocol

from narraitor.agent.models import MAX_GAMEPLAY_EVENTS, NarrationRequest
from narraitor.skyrim.models import (
    SkyrimEvent,
    SkyrimEventSubmissionRequest,
    SkyrimNarrationPollRequest,
)
from narraitor.skyrim.stats import SkyrimEventTelemetryProtocol

SKYRIM_CONTEXT_EVENT_LIMIT = MAX_GAMEPLAY_EVENTS
SKYRIM_RETAINED_EVENTS_AFTER_COMPACTION = 100
SKYRIM_NARRATION_QUIET_SECONDS = 15.0
SKYRIM_MIN_ACTIVE_SECONDS = 3.5
SKYRIM_MAX_ESTIMATED_ACTIVE_SECONDS = 15.0
SKYRIM_ACTIVE_SECONDS_PER_CHAR = 0.045
SKYRIM_VOICEOVER_BUFFER_SECONDS = 0.5
LOGGER = logging.getLogger(__name__)


class SkyrimEventFlowLogger(Protocol):
    """Durable log for raw Skyrim events."""

    async def record_skyrim_event(
        self,
        request: SkyrimEventSubmissionRequest,
        *,
        sequence: int,
    ) -> None: ...


@dataclass
class _StoredSkyrimEvent:
    sequence: int
    event: SkyrimEvent


@dataclass
class _SessionEvents:
    events: list[_StoredSkyrimEvent] = field(default_factory=list[_StoredSkyrimEvent])
    next_sequence: int = 1
    last_event_at: float = 0.0
    last_narrated_sequence: int = 0
    in_flight: bool = False
    in_flight_latest_sequence: int = 0
    active_until: float = 0.0
    truncate_after_success: bool = False


class SkyrimEventAccumulator:
    """Keep recent events and expose explicit polling for narration readiness."""

    def __init__(  # noqa: PLR0913
        self,
        telemetry: SkyrimEventTelemetryProtocol,
        flow_logger: SkyrimEventFlowLogger,
        *,
        context_event_limit: int = SKYRIM_CONTEXT_EVENT_LIMIT,
        retained_event_count: int = SKYRIM_RETAINED_EVENTS_AFTER_COMPACTION,
        quiet_seconds: float = SKYRIM_NARRATION_QUIET_SECONDS,
        clock: Callable[[], float] = monotonic,
    ) -> None:
        if context_event_limit < 1:
            raise ValueError("context_event_limit must be positive.")
        if retained_event_count < 1:
            raise ValueError("retained_event_count must be positive.")
        if retained_event_count > context_event_limit:
            raise ValueError("retained_event_count cannot exceed context_event_limit.")
        if quiet_seconds < 0:
            raise ValueError("quiet_seconds cannot be negative.")

        self._context_event_limit = context_event_limit
        self._retained_event_count = retained_event_count
        self._quiet_seconds = quiet_seconds
        self._clock = clock
        self._telemetry = telemetry
        self._flow_logger = flow_logger
        self._sessions: dict[str, _SessionEvents] = {}
        self._lock = asyncio.Lock()

    async def submit_event(
        self,
        request: SkyrimEventSubmissionRequest,
    ) -> None:
        """Store one event without triggering narration."""
        with self._telemetry.submit(request) as observation:
            if _is_narrator_dialogue_feedback(request.event):
                observation.set_attribute("accepted", False)
                observation.set_attribute("skip_reason", "narrator_dialogue_feedback")
                LOGGER.info(
                    "skyrim event dropped "
                    "session_id=%s event_type=%s reason=%s "
                    "search_text=%s event_payload=%s",
                    request.session_id,
                    request.event.type,
                    "narrator_dialogue_feedback",
                    _log_text(request.event.search_text),
                    _log_json(request.event.payload),
                )
                return
            async with self._lock:
                state = self._sessions.setdefault(request.session_id, _SessionEvents())
                sequence = state.next_sequence
                state.next_sequence += 1
                state.events.append(_StoredSkyrimEvent(sequence=sequence, event=request.event))
                state.last_event_at = self._clock()
                self._telemetry.record_event(request)
                observation.set_attribute("tail_count", len(state.events))
                observation.set_attribute("event_sequence", sequence)
                LOGGER.debug(
                    "skyrim event accepted "
                    "session_id=%s event_type=%s sequence=%s "
                    "search_text=%s event_payload=%s tail_count=%s",
                    request.session_id,
                    request.event.type,
                    sequence,
                    _log_text(request.event.search_text),
                    _log_json(request.event.payload),
                    len(state.events),
                )
        await self._flow_logger.record_skyrim_event(request, sequence=sequence)

    async def poll_narration(
        self,
        request: SkyrimNarrationPollRequest,
    ) -> NarrationRequest | None:
        """Return a narration request only when this session is ready for one."""
        now = self._clock()
        with self._telemetry.poll(request) as observation:
            async with self._lock:
                state = self._sessions.get(request.session_id)
                if state is None or not state.events:
                    observation.set_attribute("ready", False)
                    observation.set_attribute("skip_reason", "empty_tail")
                    return None
                observation.set_attribute("tail_count", len(state.events))

                if state.in_flight:
                    observation.set_attribute("ready", False)
                    observation.set_attribute("skip_reason", "in_flight")
                    LOGGER.debug(
                        "skyrim narration poll not ready session_id=%s reason=in_flight",
                        request.session_id,
                    )
                    return None
                if now < state.active_until:
                    observation.set_attribute("ready", False)
                    observation.set_attribute("skip_reason", "active")
                    LOGGER.debug(
                        "skyrim narration poll not ready session_id=%s reason=active",
                        request.session_id,
                    )
                    return None

                latest_sequence = state.events[-1].sequence
                if latest_sequence <= state.last_narrated_sequence:
                    observation.set_attribute("ready", False)
                    observation.set_attribute("skip_reason", "no_new_events")
                    return None

                quiet_for = now - state.last_event_at
                if quiet_for < self._quiet_seconds:
                    observation.set_attribute("ready", False)
                    observation.set_attribute("skip_reason", "quiet_window")
                    observation.set_attribute("quiet_for_seconds", quiet_for)
                    LOGGER.debug(
                        "skyrim narration poll not ready "
                        "session_id=%s reason=quiet_window quiet_for=%.3f required=%.3f",
                        request.session_id,
                        quiet_for,
                        self._quiet_seconds,
                    )
                    return None

                retained_events = state.events[-self._context_event_limit :]
                new_event_start_index = _new_event_start_index(
                    retained_events,
                    state.last_narrated_sequence,
                )
                state.in_flight = True
                state.in_flight_latest_sequence = latest_sequence
                state.truncate_after_success = len(state.events) >= self._context_event_limit

                observation.set_attribute("ready", True)
                observation.set_attribute("event_count", len(retained_events))
                observation.set_attribute("new_event_start_index", new_event_start_index)
                observation.set_attribute("tail_limit_reached", state.truncate_after_success)
                self._telemetry.record_triggered(request, event_count=len(retained_events))
                LOGGER.info(
                    "skyrim narration poll ready "
                    "session_id=%s event_count=%s new_event_start_index=%s "
                    "latest_sequence=%s quiet_for=%.3f",
                    request.session_id,
                    len(retained_events),
                    new_event_start_index,
                    latest_sequence,
                    quiet_for,
                )
                return request.to_narration_request(
                    [stored.event for stored in retained_events],
                    new_event_start_index=new_event_start_index,
                )

    async def fail_response(self, session_id: str) -> None:
        """Clear an in-flight narration so a later poll can retry."""
        async with self._lock:
            if state := self._sessions.get(session_id):
                state.in_flight = False
                state.in_flight_latest_sequence = 0
                state.active_until = 0.0
                state.truncate_after_success = False
                LOGGER.info("skyrim narration gate cleared after failure session_id=%s", session_id)

    async def finish_response(self, session_id: str, active_seconds: float) -> None:
        """Keep the narration gate closed until this response should be done playing."""
        async with self._lock:
            if state := self._sessions.get(session_id):
                state.last_narrated_sequence = max(
                    state.last_narrated_sequence,
                    state.in_flight_latest_sequence,
                )
                state.in_flight = False
                state.in_flight_latest_sequence = 0
                if state.truncate_after_success:
                    state.events = state.events[-self._retained_event_count :]
                    state.truncate_after_success = False
                    self._telemetry.record_tail_compaction()
                    LOGGER.info(
                        "skyrim event tail compacted session_id=%s retained_events=%s",
                        session_id,
                        len(state.events),
                    )
                state.active_until = self._clock() + max(0.0, active_seconds)
                LOGGER.debug(
                    "skyrim narration gate extended "
                    "session_id=%s active_seconds=%.3f last_narrated_sequence=%s",
                    session_id,
                    active_seconds,
                    state.last_narrated_sequence,
                )


def _new_event_start_index(
    retained_events: list[_StoredSkyrimEvent],
    last_narrated_sequence: int,
) -> int:
    for index, stored in enumerate(retained_events, 1):
        if stored.sequence > last_narrated_sequence:
            return index
    return len(retained_events)


def _is_narrator_dialogue_feedback(event: SkyrimEvent) -> bool:
    if not event.type.startswith("dialogue"):
        return False

    speaker = str(event.payload.get("speaker", "")).strip().casefold()
    if speaker == "cassian veyr":
        return True

    speaker_editor_id = str(event.payload.get("speaker_editor_id", "")).strip().casefold()
    if speaker_editor_id == "narraitorcassianveyr":
        return True

    search_text = event.search_text.strip().casefold()
    return search_text.startswith(("cassian veyr ", "cassian veyr:"))


def estimate_narration_active_seconds(text: str, voiceover_duration_ms: int) -> float:
    """Estimate how long Skyrim should suppress new narration for this response."""
    if voiceover_duration_ms > 0:
        return max(
            SKYRIM_MIN_ACTIVE_SECONDS,
            voiceover_duration_ms / 1000 + SKYRIM_VOICEOVER_BUFFER_SECONDS,
        )
    return min(
        SKYRIM_MAX_ESTIMATED_ACTIVE_SECONDS,
        max(SKYRIM_MIN_ACTIVE_SECONDS, len(text) * SKYRIM_ACTIVE_SECONDS_PER_CHAR),
    )


def _log_json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))


def _log_text(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)
