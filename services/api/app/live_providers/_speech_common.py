"""Shared settings and input/output checks for batch speech providers."""
from __future__ import annotations

import io
import wave

from jkr_conversation.spoken_values import spoken_values

from app.config import Settings


def openai_speech_key() -> str:
    # Use the same aliases and root .env as the rest of the API.
    return Settings().openai_api_key


def clean_text_for_tts(text: str, language_code: str) -> str:
    cleaned = text.replace(" 's", "'s").replace(" '", "'")
    language = language_code.lower().split("-")[0]
    if language == "te":
        cleaned = cleaned.replace("AI assistantని", "AI అసిస్టెంట్‌ని")
        cleaned = cleaned.replace("AI assistant", "AI అసిస్టెంట్")
    from jkr_conversation.formatter import clean_spoken_text
    cleaned = clean_spoken_text(cleaned, language=language_code)
    return spoken_values(cleaned, language_code)


def require_wav(audio: bytes) -> bytes:
    """Reject a successful HTTP response that contains no usable PCM audio."""
    with wave.open(io.BytesIO(audio), "rb") as wav:
        if (
            wav.getnchannels() not in (1, 2)
            or wav.getframerate() <= 0
            or wav.getnframes() <= 0
            or len(wav.readframes(wav.getnframes()))
            != wav.getnframes() * wav.getnchannels() * wav.getsampwidth()
        ):
            raise ValueError("Speech provider returned empty or incomplete WAV audio")
    return audio


def select_tts_provider(settings: Settings) -> str:
    """Prefer the configured provider when available, not whichever key exists."""
    preferred = settings.tts_provider.casefold()
    cartesia = bool(settings.cartesia_api_key)
    sarvam = bool(settings.sarvam_tts_api_key or settings.sarvam_api_key)
    if preferred == "sarvam" and sarvam:
        return "sarvam"
    if preferred == "cartesia" and cartesia:
        return "cartesia"
    if cartesia:
        return "cartesia"
    if sarvam:
        return "sarvam"
    return "sarvam" if preferred != "cartesia" else "cartesia"
