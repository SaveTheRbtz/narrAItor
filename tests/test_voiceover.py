from __future__ import annotations

import base64
import json
import wave
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from narraitor.voiceover import (
    DEFAULT_INWORLD_DELIVERY_MODE,
    DEFAULT_SPEECH_INSTRUCTIONS,
    DEFAULT_SPEECH_SPEED,
    DEFAULT_SPEECH_VOICE,
    DEFAULT_VOICEOVER_PROVIDER,
    InworldTTSVoiceOver,
    OpenAITTSVoiceOver,
    VoiceOverConfig,
)
from narraitor.voiceover.inworld import validate_inworld_text

EXPECTED_OUTPUT_SAMPLE_RATE = 48_000
EXPECTED_SAMPLE_WIDTH_BYTES = 2
EXPECTED_FAKE_DURATION_MS = 1


def test_voiceover_config_defaults_to_inworld_tts_2() -> None:
    config = VoiceOverConfig()

    assert config.provider == DEFAULT_VOICEOVER_PROVIDER
    assert config.model == "inworld-tts-2"
    assert config.voice == DEFAULT_SPEECH_VOICE
    assert config.instructions == DEFAULT_SPEECH_INSTRUCTIONS
    assert "old wise narrator" in config.instructions
    assert "deliberate pauses" in config.instructions
    assert config.delivery_mode == DEFAULT_INWORLD_DELIVERY_MODE
    assert config.speed == DEFAULT_SPEECH_SPEED


def test_openai_voiceover_config_rejects_unsupported_voice() -> None:
    untrusted_voice: Any = "wizard"

    with pytest.raises(ValidationError):
        VoiceOverConfig(provider="openai", model="gpt-4o-mini-tts", voice=untrusted_voice)


def test_voiceover_config_rejects_mismatched_provider_model() -> None:
    legacy_model: Any = "tts-1"

    with pytest.raises(ValidationError):
        VoiceOverConfig(model=legacy_model)

    with pytest.raises(ValidationError):
        VoiceOverConfig(provider="inworld", model="gpt-4o-mini-tts")


def test_inworld_text_validation_enforces_non_streaming_input_limit() -> None:
    validate_inworld_text("A short narration.")

    with pytest.raises(ValueError, match="2,000 character"):
        validate_inworld_text("x" * 2001)


def test_inworld_tts_voiceover_writes_wav_file(tmp_path: Path) -> None:
    transport = httpx.MockTransport(FakeInworldHandler())
    client = httpx.Client(transport=transport)
    voiceover = InworldTTSVoiceOver(VoiceOverConfig(), api_key="secret", client=client)
    text = (
        "[say quietly in a low tone with deliberate pauses] Dragonsreach receives you in firelight."
    )

    result = voiceover.create_wav(text, tmp_path / "line.wav")

    assert result.path == tmp_path / "line.wav"
    assert result.model == "inworld-tts-2"
    assert result.voice == DEFAULT_SPEECH_VOICE
    assert result.format == "wav"
    assert result.text_chars == len(text)
    wav = (tmp_path / "line.wav").read_bytes()
    assert result.size_bytes == len(wav)
    assert result.duration_ms == EXPECTED_FAKE_DURATION_MS
    with wave.open(str(tmp_path / "line.wav"), "rb") as saved_wav:
        assert saved_wav.getframerate() == EXPECTED_OUTPUT_SAMPLE_RATE
        assert saved_wav.getnchannels() == 1
        assert saved_wav.getsampwidth() == EXPECTED_SAMPLE_WIDTH_BYTES


def test_openai_tts_voiceover_writes_wav_file(tmp_path: Path) -> None:
    creator = FakeSpeechCreator()
    voiceover = OpenAITTSVoiceOver(
        VoiceOverConfig(provider="openai", model="gpt-4o-mini-tts", voice="onyx"),
        client=FakeSpeechClient(creator),
    )

    result = voiceover.create_wav("Dragonsreach receives you in firelight.", tmp_path / "line.wav")

    assert result.path == tmp_path / "line.wav"
    assert result.model == "gpt-4o-mini-tts"
    assert result.voice == "onyx"
    assert result.format == "wav"
    assert result.text_chars == len("Dragonsreach receives you in firelight.")
    wav = (tmp_path / "line.wav").read_bytes()
    assert result.size_bytes == len(wav)
    assert result.duration_ms == EXPECTED_FAKE_DURATION_MS
    assert int.from_bytes(wav[4:8], "little") == len(wav) - 8
    with wave.open(str(tmp_path / "line.wav"), "rb") as saved_wav:
        assert saved_wav.getframerate() == EXPECTED_OUTPUT_SAMPLE_RATE
        assert saved_wav.getnchannels() == 1
        assert saved_wav.getsampwidth() == EXPECTED_SAMPLE_WIDTH_BYTES
        assert saved_wav.getnframes() == len(FAKE_WAV_PAYLOAD) // EXPECTED_SAMPLE_WIDTH_BYTES * 2
    assert creator.request == {
        "model": "gpt-4o-mini-tts",
        "voice": "onyx",
        "input": "Dragonsreach receives you in firelight.",
        "instructions": DEFAULT_SPEECH_INSTRUCTIONS,
        "response_format": "wav",
        "speed": 1.0,
    }


FAKE_WAV_PAYLOAD = b"\x00\x00\x01\x00\x02\x00\x03\x00"
FAKE_INWORLD_WAV_BYTES = (
    b"RIFF"
    + (36 + len(FAKE_WAV_PAYLOAD)).to_bytes(4, "little")
    + b"WAVE"
    + b"fmt "
    + (16).to_bytes(4, "little")
    + (1).to_bytes(2, "little")
    + (1).to_bytes(2, "little")
    + (48_000).to_bytes(4, "little")
    + (96_000).to_bytes(4, "little")
    + (2).to_bytes(2, "little")
    + (16).to_bytes(2, "little")
    + b"data"
    + len(FAKE_WAV_PAYLOAD).to_bytes(4, "little")
    + FAKE_WAV_PAYLOAD
)
FAKE_OPENAI_WAV_BYTES = (
    b"RIFF"
    + (0xFFFFFFFF).to_bytes(4, "little")
    + b"WAVE"
    + b"fmt "
    + (16).to_bytes(4, "little")
    + (1).to_bytes(2, "little")
    + (1).to_bytes(2, "little")
    + (24_000).to_bytes(4, "little")
    + (48_000).to_bytes(4, "little")
    + (2).to_bytes(2, "little")
    + (16).to_bytes(2, "little")
    + b"data"
    + (0xFFFFFFFF).to_bytes(4, "little")
    + FAKE_WAV_PAYLOAD
)


class FakeInworldHandler:
    def __init__(self) -> None:
        self.request: dict[str, Any] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.request = json.loads(request.content)
        assert request.headers["Authorization"] == "Basic secret"
        expected_text = (
            "[say quietly in a low tone with deliberate pauses] "
            "Dragonsreach receives you in firelight."
        )
        assert self.request == {
            "text": expected_text,
            "voiceId": DEFAULT_SPEECH_VOICE,
            "modelId": "inworld-tts-2",
            "audioConfig": {
                "audioEncoding": "WAV",
                "sampleRateHertz": 48000,
            },
            "deliveryMode": "CREATIVE",
            "applyTextNormalization": "ON",
        }
        return httpx.Response(
            200,
            json={
                "audioContent": base64.b64encode(FAKE_INWORLD_WAV_BYTES).decode("ascii"),
                "usage": {
                    "processedCharactersCount": len(self.request["text"]),
                    "modelId": "inworld-tts-2",
                },
            },
        )


class FakeSpeechResponse:
    def read(self) -> bytes:
        return FAKE_OPENAI_WAV_BYTES


class FakeSpeechCreator:
    def __init__(self) -> None:
        self.request: dict[str, str | float] = {}

    def create(  # noqa: PLR0913 - Mirrors the OpenAI SDK speech API.
        self,
        *,
        model: str,
        voice: str,
        input: str,
        instructions: str,
        response_format: str,
        speed: float,
    ) -> FakeSpeechResponse:
        self.request = {
            "model": model,
            "voice": voice,
            "input": input,
            "instructions": instructions,
            "response_format": response_format,
            "speed": speed,
        }
        return FakeSpeechResponse()


class FakeSpeechAPI:
    def __init__(self, creator: FakeSpeechCreator) -> None:
        self._creator = creator

    def create(  # noqa: PLR0913 - Mirrors the OpenAI SDK speech API.
        self,
        *,
        model: str,
        voice: str,
        input: str,
        instructions: str,
        response_format: str,
        speed: float,
    ) -> FakeSpeechResponse:
        return self._creator.create(
            model=model,
            voice=voice,
            input=input,
            instructions=instructions,
            response_format=response_format,
            speed=speed,
        )


class FakeAudioAPI:
    def __init__(self, creator: FakeSpeechCreator) -> None:
        self.speech = FakeSpeechAPI(creator)


class FakeSpeechClient:
    def __init__(self, creator: FakeSpeechCreator) -> None:
        self.audio = FakeAudioAPI(creator)
