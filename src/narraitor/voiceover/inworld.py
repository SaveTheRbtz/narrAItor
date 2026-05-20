"""InWorld-backed text-to-speech voice-over implementation."""

from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Final

import httpx

from narraitor.voiceover.models import VoiceOverConfig, VoiceOverRequest, VoiceOverResult
from narraitor.voiceover.wav import resample_wav, wav_duration_ms

INWORLD_API_KEY_ENV: Final = "INWORLD_API_KEY"
INWORLD_TTS_ENDPOINT: Final = "https://api.inworld.ai/tts/v1/voice"
MAX_INWORLD_SYNTHESIS_TEXT_CHARS: Final = 2000
INWORLD_OUTPUT_SAMPLE_RATE_HZ: Final = 48_000


class InworldTTSVoiceOver:
    """Generate WAV narration files with InWorld Realtime TTS."""

    def __init__(
        self,
        config: VoiceOverConfig,
        *,
        api_key: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self._config = config
        self._api_key = api_key or os.environ.get(INWORLD_API_KEY_ENV)
        if not self._api_key:
            raise RuntimeError(f"{INWORLD_API_KEY_ENV} is required for InWorld voiceover.")
        self._client = client or httpx.Client(timeout=httpx.Timeout(60.0))

    def create_wav(self, text: str, output_path: Path) -> VoiceOverResult:
        """Create one WAV file for narration text."""
        request = VoiceOverRequest(text=text, output_path=output_path)
        request.output_path.parent.mkdir(parents=True, exist_ok=True)

        validate_inworld_text(request.text)
        response = self._client.post(
            INWORLD_TTS_ENDPOINT,
            headers={
                "Authorization": f"Basic {self._api_key}",
                "Content-Type": "application/json",
            },
            json={
                "text": request.text,
                "voiceId": self._config.voice,
                "modelId": self._config.model,
                "audioConfig": {
                    "audioEncoding": "WAV",
                    "sampleRateHertz": INWORLD_OUTPUT_SAMPLE_RATE_HZ,
                },
                "deliveryMode": self._config.delivery_mode,
                "applyTextNormalization": "ON",
            },
        )
        response.raise_for_status()
        payload = response.json()
        audio_content = payload.get("audioContent")
        if not isinstance(audio_content, str):
            raise ValueError("InWorld TTS response did not include audioContent.")

        audio = resample_wav(base64.b64decode(audio_content, validate=True))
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


def validate_inworld_text(text: str) -> None:
    """Validate the non-streaming InWorld synthesis text size."""
    if len(text) > MAX_INWORLD_SYNTHESIS_TEXT_CHARS:
        raise ValueError(
            "InWorld TTS input exceeds the 2,000 character non-streaming synthesis limit."
        )
