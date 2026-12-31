"""Real Sarvam speech-to-text client for the live real-call path — replaces
Twilio's built-in <Gather input="speech">, which can only recognize English
and returns nothing usable for Telugu/Hindi replies. See docs.sarvam.ai
(Saaras model) for the REST contract this mirrors.

`language_code` is a REQUIRED parameter, deliberately — this used to default
to "unknown" (auto-detect), which Sarvam's own docs say is less accurate
than a pinned code, and which was directly observed picking the wrong
language/script entirely mid-call (a Telugu-English conversation produced
one turn transcribed in Bengali script). Removing the default means a call
site can no longer silently regress back to "unknown". `mode="codemix"` is
Sarvam's mode built specifically for code-switched speech (e.g.
Telugu-English), matching this product's actual use case.
"""

import logging
import time

from app.live_providers.speech_diagnostics import log_provider_failure
from app.live_providers.speech_deadline import SpeechCircuit, SpeechDeadline
from dataclasses import dataclass

from app.live_providers._shared_http import get_shared_http_client
from app.live_providers._speech_common import openai_speech_key

logger = logging.getLogger(__name__)
_sarvam_circuit = SpeechCircuit()


class NotConfiguredError(RuntimeError):
    """Raised when SARVAM_API_KEY is absent and no fallback STT is available."""


@dataclass(frozen=True)
class SttTranscript:
    text: str
    detected_language_code: str | None
    language_probability: float | None
    raw_response: dict
    provider: str = "sarvam"


async def _fallback_transcribe_whisper(
    *, audio_bytes: bytes, language_code: str, filename: str = "recording.wav"
) -> SttTranscript | None:
    return await _whisper(audio_bytes, language_code, filename, openai_speech_key(), "whisper-1")


async def _whisper(audio_bytes, language_code, filename, openai_api_key, model):
    groq = model != "whisper-1"
    provider = "groq" if groq else "openai"
    if not openai_api_key:
        return None
    data = {"model": model, "response_format": "json"}
    language = language_code.lower().split("-")[0]
    if language in {"te", "hi", "en"}:
        data["language"] = language
    try:
        client = get_shared_http_client()
        response = await client.post(
            "https://api.groq.com/openai/v1/audio/transcriptions" if groq else "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {openai_api_key}"},
            data=data,
            files={"file": (filename, audio_bytes, "audio/wav")},
            timeout=15.0,
        )
        response.raise_for_status()
        res_data = response.json()
        transcript_text = res_data["text"]
        if not isinstance(transcript_text, str):
            raise ValueError("Invalid Whisper transcript")
        transcript_text = transcript_text.strip()
        if not transcript_text:
            raise ValueError("Whisper returned an empty transcript")
        logger.info("Whisper fallback transcription succeeded provider=%s", provider)
        return SttTranscript(
            text=transcript_text,
            detected_language_code=None,
            language_probability=None,
            raw_response=res_data, provider=provider,
        )
    except Exception as exc:
        log_provider_failure(logger, provider + "_stt", exc)
        return None


class SarvamSTT:
    def __init__(self, *, api_key: str, model: str | None = None):
        from app.config import Settings
        from app.live_providers._speech_common import ordered_stt_providers

        settings = Settings()
        self._groq = settings.groq_api_key if settings.groq_stt_fallback_enabled else ""
        self._groq_model = settings.groq_stt_model
        self._inworld = settings.inworld_api_key if getattr(settings, "inworld_stt_enabled", False) else ""
        self._inworld_model = getattr(settings, "inworld_stt_model", "inworld/inworld-stt-1.5")
        self._stt_order = ordered_stt_providers(settings)
        self.failure_status = None
        if self._groq and self._groq_model not in {"whisper-large-v3", "whisper-large-v3-turbo"}:
            raise ValueError("Unsupported Groq transcription model")
        if not api_key and not self._groq and not self._inworld and not openai_speech_key():
            raise NotConfiguredError("Neither SARVAM_API_KEY, GROQ_API_KEY, INWORLD_API_KEY, nor OPENAI_API_KEY is set")
        self._api_key = api_key
        self._model = model or getattr(settings, "sarvam_stt_model", "saaras:v4")

    async def transcribe(
        self, *, audio_bytes: bytes, language_code: str, filename: str = "recording.wav", mode: str = "codemix", allow_openai_fallback: bool = True
    ) -> SttTranscript:
        from app.live_providers.inworld_stt import InworldSTT, supports_language as inworld_supports

        budget = SpeechDeadline()
        openai_key = openai_speech_key()
        fallbacks: list[str] = []
        if allow_openai_fallback:
            for name in self._stt_order:
                if name == "groq" and self._groq:
                    fallbacks.append("groq")
                elif name == "inworld" and self._inworld and inworld_supports(language_code):
                    fallbacks.append("inworld")
                elif name == "openai" and openai_key:
                    fallbacks.append("openai")
        has_fallback = bool(fallbacks)
        if self._api_key and _sarvam_circuit.available():
            started = time.monotonic()
            async def primary() -> SttTranscript:
                client = get_shared_http_client()
                response = await client.post(
                    "https://api.sarvam.ai/speech-to-text",
                    headers={"api-subscription-key": self._api_key},
                    data={"language_code": language_code, "model": self._model, "mode": mode},
                    files={"file": (filename, audio_bytes, "audio/wav")},
                    timeout=15.0,
                )
                response.raise_for_status()
                data = response.json()
                transcript = data["transcript"]
                if not isinstance(transcript, str):
                    raise ValueError("Invalid Sarvam transcript")
                if not transcript.strip():
                    raise ValueError("Sarvam returned an empty transcript")
                return SttTranscript(
                    text=transcript.strip(),
                    detected_language_code=data.get("language_code"),
                    language_probability=data.get("language_probability"),
                    raw_response=data,
                )
            try:
                result = await budget.run(primary, has_alternate=has_fallback)
                _sarvam_circuit.success()
                return result
            except Exception as exc:
                _sarvam_circuit.failure(exc)
                self.failure_status = getattr(getattr(exc, "response", None), "status_code", None)
                log_provider_failure(logger, "sarvam_stt", exc)
            finally:
                logger.info("Speech STT route=sarvam elapsed_ms=%d",
                            int((time.monotonic() - started) * 1000))

        if not allow_openai_fallback:
            raise RuntimeError("Sarvam primary transcription failed")

        for idx, route in enumerate(fallbacks):
            started = time.monotonic()
            has_next = idx < len(fallbacks) - 1
            try:
                if route == "groq":
                    fallback = await budget.run(
                        lambda: _whisper(audio_bytes, language_code, filename, self._groq, self._groq_model),
                        has_alternate=has_next,
                    )
                elif route == "inworld":
                    async def _run_inworld() -> SttTranscript:
                        res = await InworldSTT(api_key=self._inworld, model=self._inworld_model).transcribe(
                            audio_bytes=audio_bytes, language_code=language_code,
                        )
                        return SttTranscript(
                            text=res.text,
                            detected_language_code=res.detected_language_code,
                            language_probability=res.language_probability,
                            raw_response=res.raw_response,
                            provider="inworld",
                        )
                    fallback = await budget.run(_run_inworld, has_alternate=has_next)
                else:
                    fallback = await budget.run(
                        lambda: _fallback_transcribe_whisper(
                            audio_bytes=audio_bytes, language_code=language_code, filename=filename,
                        ),
                        has_alternate=has_next,
                    )
                if fallback is not None:
                    return fallback
            except Exception as exc:
                log_provider_failure(logger, f"{route}_stt", exc)
            finally:
                logger.info("Speech STT route=%s elapsed_ms=%d", route,
                            int((time.monotonic() - started) * 1000))

        raise RuntimeError("Configured speech recognition routes failed")
