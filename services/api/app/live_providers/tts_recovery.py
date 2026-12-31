"""Shared batch speech recovery with per-provider circuit breakers and structured diagnostics."""
from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from app.live_providers._speech_common import ordered_tts_providers, supports_tts_language, tts_key_present
from app.live_providers.cartesia_tts import CartesiaTTS, _fallback_synthesize_openai
from app.live_providers.inworld_tts import InworldTTS
from app.live_providers.sarvam_tts import SarvamTTS
from app.live_providers.speech_deadline import SpeechCircuit, SpeechDeadline
from app.live_providers.speech_diagnostics import (
    ProviderSpeechError,
    TTSAllRoutesFailedError,
    log_provider_failure,
    provider_error_from_exception,
)

logger = logging.getLogger(__name__)

_tts_circuits: dict[str, SpeechCircuit] = {}
DEFAULT_TTS_CIRCUIT_NAMES: tuple[str, ...] = ("sarvam_tts", "cartesia_tts", "inworld_tts", "openai_tts")


def get_tts_circuit(name: str) -> SpeechCircuit:
    circuit = _tts_circuits.get(name)
    if circuit is None:
        circuit = SpeechCircuit()
        _tts_circuits[name] = circuit
    return circuit


def reset_tts_circuits() -> None:
    _tts_circuits.clear()


def record_tts_failure(name: str, exc: Exception) -> ProviderSpeechError:
    err = provider_error_from_exception(name, exc)
    get_tts_circuit(name).failure(err)
    return err


def record_tts_success(name: str) -> None:
    get_tts_circuit(name).success()


def tts_circuit_status(providers: tuple[str, ...] = DEFAULT_TTS_CIRCUIT_NAMES) -> dict[str, dict]:
    """Secret-safe snapshot of per-provider TTS circuit health."""
    out: dict[str, dict] = {}
    for name in providers:
        c = _tts_circuits.get(name)
        if c is None:
            out[name] = {
                "state": "closed",
                "available": True,
                "cooldown_seconds": 0,
                "last_http_status": None,
                "last_category": None,
                "last_success_at": None,
                "last_failure_at": None,
            }
        else:
            out[name] = c.snapshot()
    return out


async def try_speech_routes(
    routes: list[tuple[str, Callable[[], Awaitable[bytes | None]]]], *,
    deadline: SpeechDeadline | None = None,
    circuits: dict[str, SpeechCircuit] | None = None,
) -> bytes:
    budget = deadline or SpeechDeadline()
    active_circuits = _tts_circuits if circuits is None else circuits
    failures: list[ProviderSpeechError] = []

    for index, (name, invoke) in enumerate(routes):
        circuit = active_circuits.get(name)
        if circuit is None:
            circuit = SpeechCircuit()
            active_circuits[name] = circuit
        if not circuit.available():
            cooldown = circuit.cooldown_remaining()
            err = ProviderSpeechError(
                name,
                status_code=circuit.last_status_code,
                category=circuit.last_category or "cooling_down",
                retryable=False,
                summary=f"{circuit.last_summary or 'unavailable'}, cooling down {cooldown}s",
            )
            failures.append(err)
            logger.info("Speech route skipped (circuit open): %s", err)
            continue

        started = time.monotonic()
        try:
            audio = await budget.run(invoke, has_alternate=index < len(routes) - 1)
            if audio:
                circuit.success()
                logger.info(
                    "Speech route succeeded: %s elapsed_ms=%d",
                    name,
                    int((time.monotonic() - started) * 1000),
                )
                return audio
            err = ProviderSpeechError(name, category="empty_audio", retryable=False, summary="returned empty audio")
            failures.append(err)
        except Exception as exc:
            log_provider_failure(logger, name, exc)
            err = provider_error_from_exception(name, exc)
            circuit.failure(err)
            failures.append(err)
        logger.info(
            "Speech route unavailable: %s elapsed_ms=%d",
            name,
            int((time.monotonic() - started) * 1000),
        )
    raise TTSAllRoutesFailedError(failures)


def configured_tts_route_names(settings, language_code: str = "") -> list[str]:
    names: list[str] = []
    for name in ordered_tts_providers(settings):
        if tts_key_present(settings, name) and supports_tts_language(name, language_code):
            names.append(f"{name}_tts")
    return names


async def synthesize_with_recovery(
    *, text: str, language_code: str, settings, speaker: str | None = None, pace: float = 1.0,
) -> bytes:
    order = ordered_tts_providers(settings)
    primary = next((p for p in order if tts_key_present(settings, p)), order[0])
    routes: list[tuple[str, Callable[[], Awaitable[bytes | None]]]] = []
    for name in order:
        if not tts_key_present(settings, name) or not supports_tts_language(name, language_code):
            continue
        if name == "cartesia":
            async def cartesia():
                provider = CartesiaTTS(
                    api_key=settings.cartesia_api_key,
                    model=getattr(settings, "cartesia_model", "sonic-3.6"),
                    speaker=(speaker if primary == "cartesia" else None) or getattr(settings, "cartesia_voice_id", None),
                    pace=pace,
                )
                return await provider.synthesize(text=text, language_code=language_code, allow_openai_fallback=False)
            routes.append(("cartesia_tts", cartesia))
        elif name == "sarvam":
            async def sarvam():
                provider = SarvamTTS(
                    api_key=settings.sarvam_tts_api_key or settings.sarvam_api_key,
                    model=getattr(settings, "sarvam_tts_model", "bulbul:v3"),
                    pace=pace,
                    **({"speaker": speaker} if primary == "sarvam" and speaker else {}),
                )
                return await provider.synthesize(text=text, language_code=language_code, allow_openai_fallback=False)
            routes.append(("sarvam_tts", sarvam))
        elif name == "inworld":
            async def inworld():
                provider = InworldTTS(
                    api_key=settings.inworld_api_key,
                    model=getattr(settings, "inworld_tts_model", "inworld-tts-2-flash"),
                    voice_id=speaker if (primary == "inworld" and speaker) else getattr(settings, "inworld_tts_voice_id", "Riya"),
                    pace=pace,
                )
                return await provider.synthesize(text=text, language_code=language_code, allow_openai_fallback=False)
            routes.append(("inworld_tts", inworld))
        elif name == "openai":
            routes.append((
                "openai_tts",
                lambda: _fallback_synthesize_openai(text=text, language_code=language_code, raise_on_error=True),
            ))
    return await try_speech_routes(routes)
