"""Inworld AI batch/HTTP-streaming TTS client (`inworld-tts-2-flash` / `inworld-tts-2`).

Official API contract:
- Endpoint: POST https://api.inworld.ai/tts/v1/voice:stream
- Auth: Authorization: Basic <BASE64_STANDARD_API_KEY> (never double-encode!)
- Response: NDJSON lines carrying result.audioContent (base64 audio chunk)
- Output: LINEAR16 PCM wrapped in a valid RIFF/WAV header for JKR batch playback,
  or raw 8 kHz MULAW via synthesize_mulaw().
- Languages: 200+ languages including te, hi, en in TTS-2 / TTS-2 Flash.
"""

from __future__ import annotations

import base64
import json
import logging
import os

from app.live_providers._shared_http import get_shared_http_client
from app.live_providers._speech_common import basic_auth_header, clean_text_for_tts, require_wav
from app.live_providers.speech_diagnostics import (
    log_provider_failure,
    pcm_to_wav,
    provider_error_from_exception,
)

logger = logging.getLogger(__name__)

INWORLD_TTS_STREAM_URL = "https://api.inworld.ai/tts/v1/voice:stream"
DEFAULT_INWORLD_TTS_MODEL = "inworld-tts-2-flash"
DEFAULT_INWORLD_TTS_VOICE = "Riya"


class NotConfiguredError(RuntimeError):
    """Raised when INWORLD_API_KEY is absent."""


def _map_language_code(code: str) -> str:
    clean = (code or "en").lower().strip()
    if clean.startswith("te"):
        return "te"
    if clean.startswith("hi"):
        return "hi"
    if clean.startswith("en"):
        return "en"
    return clean.split("-")[0]


def _extract_audio_chunks_from_ndjson(body_text: str) -> bytes:
    """Decode base64 result.audioContent chunks from Inworld NDJSON response."""
    chunks: list[bytes] = []
    for raw_line in body_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        msg = json.loads(line)
        if not isinstance(msg, dict):
            continue
        if msg.get("error"):
            err = msg["error"]
            detail = err.get("message") if isinstance(err, dict) else str(err)
            raise RuntimeError(f"Inworld TTS stream error: {detail}")
        result = msg.get("result") or msg
        audio_b64 = result.get("audioContent") if isinstance(result, dict) else None
        if isinstance(audio_b64, str) and audio_b64:
            chunks.append(base64.b64decode(audio_b64))
    return b"".join(chunks)


class InworldTTS:
    """Batch-compatible Inworld TTS client returning 8 kHz WAV bytes."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_INWORLD_TTS_MODEL,
        voice_id: str | None = None,
        pace: float = 1.0,
    ) -> None:
        key = (api_key or os.getenv("INWORLD_API_KEY", "")).strip()
        if not key:
            raise NotConfiguredError("INWORLD_API_KEY is not set")
        self._api_key = key
        self._model = model or DEFAULT_INWORLD_TTS_MODEL
        self._voice_id = (voice_id or os.getenv("INWORLD_TTS_VOICE_ID") or DEFAULT_INWORLD_TTS_VOICE).strip()
        self._pace = pace

    async def synthesize(
        self,
        *,
        text: str,
        language_code: str,
        allow_openai_fallback: bool = False,  # noqa: ARG002 — kept for interface parity
    ) -> bytes:
        cleaned_text = clean_text_for_tts(text, language_code)
        if not cleaned_text.strip():
            raise ValueError("Cannot synthesize empty text")

        payload: dict[str, object] = {
            "text": cleaned_text,
            "voiceId": self._voice_id,
            "language": _map_language_code(language_code),
            "modelId": self._model,
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": 8000,
            },
        }
        if self._pace != 1.0:
            payload["audioConfig"] = {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": 8000,
                "speakingRate": max(0.5, min(1.5, self._pace)),
            }

        try:
            client = get_shared_http_client()
            response = await client.post(
                INWORLD_TTS_STREAM_URL,
                headers={
                    "Authorization": basic_auth_header(self._api_key),
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=15.0,
            )
            response.raise_for_status()
            pcm_bytes = _extract_audio_chunks_from_ndjson(response.text)
            if not pcm_bytes:
                raise ValueError("Inworld TTS returned empty audio stream")
            # Strip RIFF header if provider returned a WAV container inside LINEAR16.
            if pcm_bytes.startswith(b"RIFF"):
                return require_wav(pcm_bytes)
            wav_bytes = require_wav(pcm_to_wav(pcm_bytes, sample_rate=8000))
            logger.info(
                "Inworld TTS synthesized audio (%d bytes, model=%s, lang=%s)",
                len(wav_bytes),
                self._model,
                _map_language_code(language_code),
            )
            return wav_bytes
        except Exception as exc:
            log_provider_failure(logger, "inworld_tts", exc)
            raise provider_error_from_exception("inworld_tts", exc) from exc
