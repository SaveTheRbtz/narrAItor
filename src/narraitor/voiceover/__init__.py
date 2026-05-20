"""Voice-over primitives for generated narrator audio."""

from narraitor.voiceover.factory import create_voiceover
from narraitor.voiceover.inworld import InworldTTSVoiceOver
from narraitor.voiceover.models import (
    DEFAULT_INWORLD_DELIVERY_MODE,
    DEFAULT_SPEECH_FORMAT,
    DEFAULT_SPEECH_INSTRUCTIONS,
    DEFAULT_SPEECH_MODEL,
    DEFAULT_SPEECH_SPEED,
    DEFAULT_SPEECH_VOICE,
    DEFAULT_VOICEOVER_OUTPUT_DIR,
    DEFAULT_VOICEOVER_PROVIDER,
    BuiltInVoice,
    InworldDeliveryMode,
    SpeechFormat,
    SpeechInstructions,
    SpeechModel,
    SpeechText,
    SpeechVoice,
    VoiceOverConfig,
    VoiceOverProvider,
    VoiceOverRequest,
    VoiceOverResult,
    WavVoiceOver,
)
from narraitor.voiceover.openai import OpenAITTSVoiceOver

__all__ = [
    "DEFAULT_INWORLD_DELIVERY_MODE",
    "DEFAULT_SPEECH_FORMAT",
    "DEFAULT_SPEECH_INSTRUCTIONS",
    "DEFAULT_SPEECH_MODEL",
    "DEFAULT_SPEECH_SPEED",
    "DEFAULT_SPEECH_VOICE",
    "DEFAULT_VOICEOVER_OUTPUT_DIR",
    "DEFAULT_VOICEOVER_PROVIDER",
    "BuiltInVoice",
    "InworldDeliveryMode",
    "InworldTTSVoiceOver",
    "OpenAITTSVoiceOver",
    "SpeechFormat",
    "SpeechInstructions",
    "SpeechModel",
    "SpeechText",
    "SpeechVoice",
    "VoiceOverConfig",
    "VoiceOverProvider",
    "VoiceOverRequest",
    "VoiceOverResult",
    "WavVoiceOver",
    "create_voiceover",
]
