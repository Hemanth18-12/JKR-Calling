"""Shared batch speech recovery for Record and Media Streams."""
from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable

from app.live_providers._speech_common import select_tts_provider
from app.live_providers.cartesia_tts import CartesiaTTS, _fallback_synthesize_openai
from app.live_providers.sarvam_tts import SarvamTTS
from app.live_providers.speech_diagnostics import log_provider_failure
from app.live_providers.speech_deadline import SpeechDeadline

logger = logging.getLogger(__name__)


async def try_speech_routes(
    routes: list[tuple[str, Callable[[], Awaitable[bytes | None]]]], *,
    deadline: SpeechDeadline | None = None,
) -> bytes:
    budget = deadline or SpeechDeadline()
    for index, (name, invoke) in enumerate(routes):
        started = time.monotonic()
        try:
            audio = await budget.run(invoke, has_alternate=index < len(routes) - 1)
            if audio:
                logger.info("Speech route succeeded: %s elapsed_ms=%d", name,
                            int((time.monotonic() - started) * 1000))
                return audio
        except Exception as exc:
            log_provider_failure(logger, name, exc)
        logger.info("Speech route unavailable: %s elapsed_ms=%d", name,
                    int((time.monotonic() - started) * 1000))
    raise RuntimeError("All configured speech synthesis routes failed")


async def synthesize_with_recovery(*, text: str, language_code: str, settings, speaker: str | None = None, pace: float = 1.0) -> bytes:
    primary = select_tts_provider(settings)
    routes = []
    for name in (primary, "sarvam" if primary == "cartesia" else "cartesia"):
        if name == "cartesia" and settings.cartesia_api_key:
            async def cartesia():
                provider = CartesiaTTS(api_key=settings.cartesia_api_key, model=settings.cartesia_model,
                                       speaker=speaker if primary == "cartesia" else None, pace=pace)
                return await provider.synthesize(text=text, language_code=language_code, allow_openai_fallback=False)
            routes.append(("cartesia_tts", cartesia))
        if name == "sarvam" and (settings.sarvam_tts_api_key or settings.sarvam_api_key):
            async def sarvam():
                provider = SarvamTTS(api_key=settings.sarvam_tts_api_key or settings.sarvam_api_key,
                                    pace=pace, **({"speaker": speaker} if primary == "sarvam" and speaker else {}))
                return await provider.synthesize(text=text, language_code=language_code, allow_openai_fallback=False)
            routes.append(("sarvam_tts", sarvam))
    if settings.openai_api_key:
        routes.append(("openai_tts", lambda: _fallback_synthesize_openai(text=text, language_code=language_code)))
    return await try_speech_routes(routes)
