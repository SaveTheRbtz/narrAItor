"""Typed voice-over primitives for generated narration audio."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, StringConstraints, model_validator

type VoiceOverProvider = Literal["inworld", "openai"]
type SpeechModel = Literal["inworld-tts-2", "gpt-4o-mini-tts"]
type SpeechFormat = Literal["wav"]
type InworldDeliveryMode = Literal["STABLE", "BALANCED", "CREATIVE"]
type BuiltInVoice = Literal[
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "marin",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
    "cedar",
]

SpeechVoice = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
SpeechText = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]
SpeechInstructions = Annotated[str, StringConstraints(min_length=1, strip_whitespace=True)]

OPENAI_SPEECH_MODEL: SpeechModel = "gpt-4o-mini-tts"
INWORLD_SPEECH_MODEL: SpeechModel = "inworld-tts-2"
DEFAULT_VOICEOVER_PROVIDER: VoiceOverProvider = "inworld"
DEFAULT_SPEECH_MODEL: SpeechModel = INWORLD_SPEECH_MODEL
DEFAULT_SPEECH_VOICE = "default-v511m5uwufh4hfltowhoxw__design-voice-4b7ef8e7"
DEFAULT_SPEECH_FORMAT: SpeechFormat = "wav"
DEFAULT_SPEECH_SPEED = 1.0
DEFAULT_INWORLD_DELIVERY_MODE: InworldDeliveryMode = "CREATIVE"
DEFAULT_SPEECH_INSTRUCTIONS: SpeechInstructions = (
    "speak as an old wise narrator in a low thoughtful voice with deliberate pauses "
    "calm curiosity and quiet dry wit"
)
DEFAULT_VOICEOVER_OUTPUT_DIR = Path("data/voiceover/lab")
OPENAI_BUILT_IN_VOICES = {
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "fable",
    "marin",
    "nova",
    "onyx",
    "sage",
    "shimmer",
    "verse",
    "cedar",
}


class VoiceOverConfig(BaseModel):
    """Configuration for request/response text-to-speech voice over."""

    model_config = ConfigDict(frozen=True)

    provider: VoiceOverProvider = DEFAULT_VOICEOVER_PROVIDER
    model: SpeechModel = DEFAULT_SPEECH_MODEL
    voice: SpeechVoice = DEFAULT_SPEECH_VOICE
    instructions: SpeechInstructions = DEFAULT_SPEECH_INSTRUCTIONS
    speed: PositiveFloat = Field(default=DEFAULT_SPEECH_SPEED, ge=0.25, le=4.0)
    delivery_mode: InworldDeliveryMode = DEFAULT_INWORLD_DELIVERY_MODE
    output_dir: Path = DEFAULT_VOICEOVER_OUTPUT_DIR

    @model_validator(mode="after")
    def validate_provider_model_pair(self) -> VoiceOverConfig:
        """Keep provider-specific model and voice choices explicit."""
        if self.provider == "inworld" and self.model != INWORLD_SPEECH_MODEL:
            raise ValueError("InWorld voiceover must use inworld-tts-2.")
        if self.provider == "openai":
            if self.model != OPENAI_SPEECH_MODEL:
                raise ValueError("OpenAI voiceover must use gpt-4o-mini-tts.")
            if self.voice not in OPENAI_BUILT_IN_VOICES:
                raise ValueError("OpenAI voiceover voice must be a supported built-in voice.")
        return self


class VoiceOverRequest(BaseModel):
    """One text-to-speech request."""

    model_config = ConfigDict(frozen=True)

    text: SpeechText
    output_path: Path


class VoiceOverResult(BaseModel):
    """Generated WAV metadata."""

    model_config = ConfigDict(frozen=True)

    path: Path
    model: SpeechModel
    voice: SpeechVoice
    format: SpeechFormat = DEFAULT_SPEECH_FORMAT
    size_bytes: int = Field(ge=1)
    text_chars: int = Field(ge=1)
    duration_ms: int = Field(ge=1)


class WavVoiceOver(Protocol):
    """Boundary for creating WAV files from narration text."""

    def create_wav(self, text: str, output_path: Path) -> VoiceOverResult: ...
