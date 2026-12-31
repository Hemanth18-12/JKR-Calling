"""Real Sarvam text-to-speech client for the live real-call path — replaces
Twilio's built-in <Say>, which cannot pronounce Telugu/Hindi at all. See
docs.sarvam.ai (Bulbul model) for the REST contract this mirrors.
"""

import base64
import logging

from app.live_providers.speech_diagnostics import (
    log_provider_failure,
    pcm_to_wav,
    provider_error_from_exception,
)

from app.live_providers._shared_http import get_shared_http_client
from app.live_providers._speech_common import clean_text_for_tts, openai_speech_key, require_wav, supports_tts_language

logger = logging.getLogger(__name__)


class NotConfiguredError(RuntimeError):
    """Raised when SARVAM_TTS_API_KEY is absent and no fallback TTS is available."""


async def _fallback_synthesize_openai(*, text: str, language_code: str, raise_on_error: bool = False) -> bytes | None:
    if not supports_tts_language("openai", language_code):
        return None
    openai_api_key = openai_speech_key()
    if not openai_api_key:
        return None
    cleaned_text = clean_text_for_tts(text, language_code)
    try:
        client = get_shared_http_client()
        response = await client.post(
            "https://api.openai.com/v1/audio/speech",
            headers={"Authorization": f"Bearer {openai_api_key}", "Content-Type": "application/json"},
            json={"model": "tts-1-hd", "input": cleaned_text, "voice": "nova", "speed": 0.92, "response_format": "pcm"},
            timeout=25.0,
        )
        response.raise_for_status()
        audio = require_wav(pcm_to_wav(response.content))
        logger.info("OpenAI TTS-HD fallback successfully synthesized audio (%d bytes)", len(audio))
        return audio
    except Exception as exc:
        log_provider_failure(logger, "openai_tts", exc)
        if raise_on_error:
            raise provider_error_from_exception("openai_tts", exc) from exc
        return None


class SarvamTTS:
    def __init__(self, *, api_key: str, speaker: str = "kavitha", model: str = "bulbul:v3", pace: float = 1.0):
        if not api_key and not openai_speech_key():
            raise NotConfiguredError("Neither SARVAM_TTS_API_KEY nor OPENAI_API_KEY is set")
        self._api_key = api_key
        self._speaker = speaker
        self._model = model
        self._pace = pace

    async def synthesize(self, *, text: str, language_code: str, allow_openai_fallback: bool = True) -> bytes:
        """Returns raw WAV bytes for the given text. Falls back to OpenAI TTS-HD
        if Sarvam is unavailable or out of credits."""
        cleaned_text = clean_text_for_tts(text, language_code)
        last_error: Exception | None = None
        if self._api_key:
            try:
                client = get_shared_http_client()
                response = await client.post(
                    "https://api.sarvam.ai/text-to-speech",
                    headers={"api-subscription-key": self._api_key, "Content-Type": "application/json"},
                    json={"text": cleaned_text, "language_code": language_code, "speaker": self._speaker, "model": self._model, "pace": self._pace, "output_audio_codec": "wav"},
                    timeout=15.0,
                )
                response.raise_for_status()
                data = response.json()
                return require_wav(base64.b64decode(data["audios"][0], validate=True))
            except Exception as exc:
                log_provider_failure(logger, "sarvam_tts", exc)
                last_error = provider_error_from_exception("sarvam_tts", exc)

        if not allow_openai_fallback:
            raise last_error or RuntimeError("Sarvam primary synthesis failed")
        fallback = await _fallback_synthesize_openai(text=text, language_code=language_code)
        if fallback is not None:
            return fallback

        detail = f" ({last_error})" if last_error else ""
        raise RuntimeError(f"Both Sarvam TTS and OpenAI TTS fallback failed to synthesize speech{detail}") from last_error

