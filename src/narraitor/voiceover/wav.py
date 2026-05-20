"""WAV utilities shared by text-to-speech providers."""

from __future__ import annotations

import io
import math
import wave
from collections.abc import Callable
from typing import cast

import numpy as np
from scipy.signal import resample_poly  # type: ignore[import-untyped]

MAX_WAV_CHUNK_SIZE = 0xFFFFFFFF
MIN_WAV_HEADER_BYTES = 44
OUTPUT_SAMPLE_RATE = 48_000
PCM_SAMPLE_WIDTH_BYTES = 2
PCM_MAX_INT16 = 32767
PCM_MIN_INT16 = -32768
ResamplePoly = Callable[[np.ndarray, int, int], np.ndarray]
_resample_poly = cast(ResamplePoly, resample_poly)


def finalize_wav_header(audio: bytes) -> bytes:
    """Replace streamed WAV placeholder chunk sizes with concrete file sizes."""
    if len(audio) < MIN_WAV_HEADER_BYTES or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise ValueError("Speech response is not a WAV file.")
    riff_size = len(audio) - 8
    if riff_size > MAX_WAV_CHUNK_SIZE:
        raise ValueError("WAV response is too large to finalize as RIFF.")

    finalized = bytearray(audio)
    finalized[4:8] = riff_size.to_bytes(4, "little")
    offset = 12
    while offset + 8 <= len(finalized):
        chunk_id = bytes(finalized[offset : offset + 4])
        chunk_size = int.from_bytes(finalized[offset + 4 : offset + 8], "little")
        chunk_data_start = offset + 8
        if chunk_id == b"data":
            data_size = len(finalized) - chunk_data_start
            if data_size > MAX_WAV_CHUNK_SIZE:
                raise ValueError("WAV data chunk is too large to finalize as RIFF.")
            finalized[offset + 4 : offset + 8] = data_size.to_bytes(4, "little")
            return bytes(finalized)
        offset = chunk_data_start + chunk_size + (chunk_size % 2)

    raise ValueError("WAV response does not contain a data chunk.")


def resample_wav(audio: bytes, *, target_sample_rate: int = OUTPUT_SAMPLE_RATE) -> bytes:
    """Resample 16-bit PCM WAV audio with a polyphase anti-aliasing filter."""
    with wave.open(io.BytesIO(audio), "rb") as source:
        channels = source.getnchannels()
        sample_width = source.getsampwidth()
        sample_rate = source.getframerate()
        frame_count = source.getnframes()
        raw_frames = source.readframes(frame_count)

    if sample_width != PCM_SAMPLE_WIDTH_BYTES:
        raise ValueError("Only 16-bit PCM WAV audio can be resampled.")
    if sample_rate == target_sample_rate:
        return audio

    samples = np.frombuffer(raw_frames, dtype="<i2")
    if channels > 1:
        samples = samples.reshape((-1, channels))
    samples_float = samples.astype(np.float64)

    resampled = _resample_poly(samples_float, target_sample_rate, sample_rate)
    resampled_int16 = np.clip(
        np.rint(resampled),
        PCM_MIN_INT16,
        PCM_MAX_INT16,
    ).astype("<i2")

    output = io.BytesIO()
    with wave.open(output, "wb") as destination:
        destination.setnchannels(channels)
        destination.setsampwidth(sample_width)
        destination.setframerate(target_sample_rate)
        destination.writeframes(resampled_int16.tobytes())
    return output.getvalue()


def wav_duration_ms(audio: bytes) -> int:
    """Return a rounded-up WAV duration in milliseconds."""
    with wave.open(io.BytesIO(audio), "rb") as source:
        sample_rate = source.getframerate()
        frame_count = source.getnframes()
    if sample_rate <= 0 or frame_count <= 0:
        raise ValueError("WAV audio has no playable frames.")
    return max(1, math.ceil(frame_count * 1000 / sample_rate))
