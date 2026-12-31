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


DEFAULT_STT_ORDER: tuple[str, ...] = ("sarvam", "groq", "openai", "inworld")
DEFAULT_TTS_ORDER: tuple[str, ...] = ("sarvam", "cartesia", "inworld", "openai")
DEFAULT_LLM_ORDER: tuple[str, ...] = ("groq", "openai", "inworld")


def _present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _parse_order(raw: str | None, allowed: tuple[str, ...]) -> tuple[str, ...]:
    cleaned = (raw or "").strip()
    if len(cleaned) > 1 and cleaned[0] in ("'", '"') and cleaned[-1] == cleaned[0]:
        cleaned = cleaned[1:-1].strip()
    parsed: list[str] = []
    for token in cleaned.split(","):
        name = token.strip().casefold()
        if name in allowed and name not in parsed:
            parsed.append(name)
    return tuple(parsed) if parsed else allowed


def ordered_stt_providers(settings: Settings) -> tuple[str, ...]:
    if hasattr(settings, "parsed_provider_order"):
        return settings.parsed_provider_order("stt")
    return _parse_order(getattr(settings, "stt_provider_order", None), DEFAULT_STT_ORDER)


def ordered_llm_providers(settings: Settings) -> tuple[str, ...]:
    if hasattr(settings, "parsed_provider_order"):
        return settings.parsed_provider_order("llm")
    return _parse_order(getattr(settings, "llm_provider_order", None), DEFAULT_LLM_ORDER)


def ordered_tts_providers(settings: Settings) -> tuple[str, ...]:
    if hasattr(settings, "parsed_provider_order"):
        base = settings.parsed_provider_order("tts")
    else:
        base = _parse_order(getattr(settings, "tts_provider_order", None), DEFAULT_TTS_ORDER)
    preferred = (getattr(settings, "tts_provider", "") or "").strip().casefold()
    if preferred in DEFAULT_TTS_ORDER:
        return (preferred, *(p for p in base if p != preferred))
    return base


def supports_tts_language(provider: str, language_code: str) -> bool:
    """OpenAI's published TTS language list excludes Telugu, including mixed Telugu."""
    return provider != "openai" or language_code.lower().split("-")[0] != "te"


def tts_key_present(settings: Settings, provider: str) -> bool:
    if provider == "sarvam":
        return _present(getattr(settings, "sarvam_tts_api_key", "")) or _present(getattr(settings, "sarvam_api_key", ""))
    if provider == "cartesia":
        return _present(getattr(settings, "cartesia_api_key", ""))
    if provider == "inworld":
        return _present(getattr(settings, "inworld_api_key", ""))
    if provider == "openai":
        return _present(getattr(settings, "openai_api_key", ""))
    return False


def basic_auth_header(api_key: str) -> str:
    """Format an already-Base64 Standard API key as HTTP Basic auth without double-encoding."""
    cleaned = api_key.strip()
    if cleaned.lower().startswith("basic "):
        return f"Basic {cleaned[6:].strip()}"
    return f"Basic {cleaned}"


def select_tts_provider(settings: Settings) -> str:
    """Prefer the configured provider and fallback order when credentials are present."""
    order = ordered_tts_providers(settings)
    for name in order:
        if tts_key_present(settings, name):
            return name
    preferred = (getattr(settings, "tts_provider", "") or "").strip().casefold()
    if preferred in ("sarvam", "cartesia", "inworld"):
        return preferred
    return "sarvam"
