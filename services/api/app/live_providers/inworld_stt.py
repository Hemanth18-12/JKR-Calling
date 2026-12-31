"""Inworld AI batch STT client (`inworld/inworld-stt-1.5`).

Official docs confirm ~30 languages for Inworld STT including Hindi (`hi`)
and English (`en`). Telugu (`te` / `te-IN`) is NOT confirmed in Inworld's
30-language STT matrix, so this client explicitly raises UnsupportedLanguageError
for Telugu so callers never silently route Telugu audio to an incompatible STT.
"""

from __future__ import annotations

import base64
import logging
import os
from dataclasses import dataclass

from app.live_providers._shared_http import get_shared_http_client
from app.live_providers._speech_common import basic_auth_header
from app.live_providers.speech_diagnostics import log_provider_failure, provider_error_from_exception

logger = logging.getLogger(__name__)

INWORLD_STT_URL = "https://api.inworld.ai/stt/v1/transcribe"
DEFAULT_INWORLD_STT_MODEL = "inworld/inworld-stt-1.5"

# Confirmed Indian/global languages supported by JKR Calling on Inworld STT.
# Telugu ("te") is intentionally excluded until officially documented by Inworld.
SUPPORTED_JKR_LANGUAGES = frozenset({"hi", "en"})


class NotConfiguredError(RuntimeError):
    """Raised when INWORLD_API_KEY is absent."""


class UnsupportedLanguageError(ValueError):
    """Raised when a language (such as Telugu) is not supported by Inworld STT."""


@dataclass(frozen=True)
class InworldSttTranscript:
    text: str
    detected_language_code: str | None
    language_probability: float | None
    raw_response: dict
    provider: str = "inworld"


def supports_language(language_code: str) -> bool:
    prefix = (language_code or "").strip().lower().split("-")[0]
    return prefix in SUPPORTED_JKR_LANGUAGES


class InworldSTT:
    """Batch HTTP STT client for Inworld AI (non-Telugu languages only)."""

    def __init__(self, *, api_key: str | None = None, model: str = DEFAULT_INWORLD_STT_MODEL) -> None:
        key = (api_key or os.getenv("INWORLD_API_KEY", "")).strip()
        if not key:
            raise NotConfiguredError("INWORLD_API_KEY is not set")
        self._api_key = key
        self._model = model or DEFAULT_INWORLD_STT_MODEL

    async def transcribe(self, *, audio_bytes: bytes, language_code: str) -> InworldSttTranscript:
        prefix = (language_code or "").strip().lower().split("-")[0]
        if not supports_language(language_code):
            raise UnsupportedLanguageError(
                f"Inworld STT does not have confirmed support for language '{language_code}'."
            )
        payload = {
            "transcribeConfig": {
                "modelId": self._model,
                "language": prefix,
            },
            "audioData": {
                "content": base64.b64encode(audio_bytes).decode("ascii"),
            },
        }
        try:
            client = get_shared_http_client()
            response = await client.post(
                INWORLD_STT_URL,
                headers={
                    "Authorization": basic_auth_header(self._api_key),
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=15.0,
            )
            response.raise_for_status()
            data = response.json()
            transcript = ""
            if isinstance(data.get("transcript"), str):
                transcript = data["transcript"]
            elif isinstance(data.get("transcription"), dict):
                transcript = str(data["transcription"].get("transcript") or "")
            elif isinstance(data.get("results"), list) and data["results"]:
                first = data["results"][0]
                if isinstance(first, dict):
                    transcript = str(first.get("transcript") or "")
            transcript = transcript.strip()
            if not transcript:
                raise ValueError("Inworld STT returned an empty transcript")
            return InworldSttTranscript(
                text=transcript,
                detected_language_code=data.get("language") or prefix,
                language_probability=None,
                raw_response=data,
            )
        except UnsupportedLanguageError:
            raise
        except Exception as exc:
            log_provider_failure(logger, "inworld_stt", exc)
            raise provider_error_from_exception("inworld_stt", exc) from exc
