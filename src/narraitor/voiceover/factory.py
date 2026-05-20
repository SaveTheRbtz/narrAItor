"""Voice-over provider factory."""

from __future__ import annotations

from narraitor.voiceover.inworld import InworldTTSVoiceOver
from narraitor.voiceover.models import VoiceOverConfig, WavVoiceOver
from narraitor.voiceover.openai import OpenAITTSVoiceOver


def create_voiceover(config: VoiceOverConfig) -> WavVoiceOver:
    """Create the configured WAV text-to-speech backend."""
    match config.provider:
        case "inworld":
            return InworldTTSVoiceOver(config)
        case "openai":
            return OpenAITTSVoiceOver(config)
