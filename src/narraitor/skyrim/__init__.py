"""Skyrim integration contracts for narrAItor."""

from narraitor.skyrim.models import (
    DEFAULT_SKYRIM_MAX_OUTPUT_CHARS,
    ActorRef,
    DialogueLine,
    DialogueTranscript,
    SkyrimEvent,
    SkyrimEventSubmissionRequest,
    SkyrimNarrationAckRequest,
    SkyrimNarrationPollRequest,
    dialogue_transcript_event,
)

__all__ = [
    "DEFAULT_SKYRIM_MAX_OUTPUT_CHARS",
    "ActorRef",
    "DialogueLine",
    "DialogueTranscript",
    "SkyrimEvent",
    "SkyrimEventSubmissionRequest",
    "SkyrimNarrationAckRequest",
    "SkyrimNarrationPollRequest",
    "dialogue_transcript_event",
]
