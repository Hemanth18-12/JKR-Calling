"""Provider failure diagnostics and PCM conversion without exposing secrets."""
from __future__ import annotations

import io
import logging
import wave


def log_provider_failure(logger: logging.Logger, provider: str, exc: Exception) -> None:
    # Do not log bodies, headers, URLs, API keys, or customer text.
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    logger.warning("Speech provider=%s error=%s http_status=%s", provider, type(exc).__name__, status)


def pcm_to_wav(pcm: bytes, *, sample_rate: int = 24000) -> bytes:
    """OpenAI PCM output is signed 16-bit little-endian mono at 24 kHz."""
    if not pcm or len(pcm) % 2 or sample_rate <= 0:
        raise ValueError("Invalid PCM speech response")
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm)
    return output.getvalue()
