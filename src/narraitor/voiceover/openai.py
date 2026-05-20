"""OpenAI-backed text-to-speech voice-over implementation."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, cast

from openai import OpenAI

from narraitor.voiceover.models import (
    DEFAULT_SPEECH_FORMAT,
    VoiceOverConfig,
    VoiceOverRequest,
    VoiceOverResult,
)
from narraitor.voiceover.wav import finalize_wav_header, resample_wav, wav_duration_ms


class SpeechResponse(Protocol):
    """Buffered binary speech response returned by the OpenAI SDK."""

    def read(self) -> bytes: ...


class SpeechAPI(Protocol):
    """Speech API namespace."""

    def create(  # noqa: PLR0913 - Mirrors the OpenAI SDK speech API.
        self,
        *,
        model: str,
        voice: str,
        input: str,
        instructions: str,
        response_format: str,
        speed: float,
    ) -> SpeechResponse: ...


class AudioAPI(Protocol):
    """Audio API namespace."""

    @property
    def speech(self) -> SpeechAPI: ...


class SpeechClient(Protocol):
    """OpenAI client subset used for speech generation."""

    @property
    def audio(self) -> AudioAPI: ...


class OpenAITTSVoiceOver:
    """Generate WAV narration files with OpenAI's Audio Speech API."""

    def __init__(self, config: VoiceOverConfig, client: SpeechClient | None = None) -> None:
        self._config = config
        self._client = client or cast(SpeechClient, OpenAI())

    def create_wav(self, text: str, output_path: Path) -> VoiceOverResult:
        """Create one WAV file for narration text."""
        request = VoiceOverRequest(text=text, output_path=output_path)
        request.output_path.parent.mkdir(parents=True, exist_ok=True)
        response = self._client.audio.speech.create(
            model=self._config.model,
            voice=self._config.voice,
            input=request.text,
            instructions=self._config.instructions,
            response_format=DEFAULT_SPEECH_FORMAT,
            speed=float(self._config.speed),
        )
        audio = resample_wav(finalize_wav_header(response.read()))
        request.output_path.write_bytes(audio)

        size_bytes = request.output_path.stat().st_size
        return VoiceOverResult(
            path=request.output_path,
            model=self._config.model,
            voice=self._config.voice,
            size_bytes=size_bytes,
            text_chars=len(request.text),
            duration_ms=wav_duration_ms(audio),
        )
