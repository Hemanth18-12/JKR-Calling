"""Explicit, billable synthetic speech diagnostic. Does not place calls.

Run with the deployment's existing environment: python -m app.live_providers.preflight
"""
import asyncio
import logging
import time

from app.config import get_settings
from app.live_providers.cartesia_tts import CartesiaTTS, _fallback_synthesize_openai
from app.live_providers.sarvam_tts import SarvamTTS
from app.live_providers.sarvam_stt import SarvamSTT
from app.live_providers._speech_common import require_wav

SAMPLES = {"te-IN": "నమస్కారం. ఇది పరీక్ష.", "hi-IN": "नमस्कार। यह एक परीक्षण है।", "en-IN": "Hello. This is a test."}


async def main():
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    for lang, sample in SAMPLES.items():
        routes = []
        if settings.sarvam_tts_api_key or settings.sarvam_api_key:
            routes.append(("sarvam", SarvamTTS(api_key=settings.sarvam_tts_api_key or settings.sarvam_api_key)))
        if settings.cartesia_api_key:
            routes.append(("cartesia", CartesiaTTS(api_key=settings.cartesia_api_key, model=settings.cartesia_model)))
        audio = None
        for name, provider in routes:
            started = time.perf_counter()
            try:
                result = await provider.synthesize(text=sample, language_code=lang, allow_openai_fallback=False)
                require_wav(result)
                audio = audio or result
                print(f"{lang} {name} TTS OK {int((time.perf_counter()-started)*1000)}ms")
            except Exception as exc:
                print(f"{lang} {name} TTS FAILED {type(exc).__name__}")
        if settings.openai_api_key:
            result = await _fallback_synthesize_openai(text=sample, language_code=lang)
            if result:
                require_wav(result)
                audio = audio or result
                print(f"{lang} openai TTS OK")
            else:
                print(f"{lang} openai TTS FAILED")
        if audio is None:
            print(f"{lang} STT SKIPPED: no valid synthetic speech")
            continue
        try:
            stt = SarvamSTT(api_key=settings.sarvam_api_key or settings.sarvam_tts_api_key)
            result = await stt.transcribe(audio_bytes=audio, language_code=lang)
            print(f"{lang} STT result: {'nonempty' if result.text.strip() else 'empty'}")
        except Exception as exc:
            print(f"{lang} STT FAILED {type(exc).__name__}")


if __name__ == "__main__":
    asyncio.run(main())
