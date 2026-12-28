"""Configuration-only or explicitly billable synthetic speech diagnostic; never dials a phone."""
import argparse
import asyncio
import logging
import json
from dataclasses import asdict
import time
import unicodedata
from difflib import SequenceMatcher

from app.config import get_settings
from app.live_providers.cartesia_tts import CartesiaTTS, _fallback_synthesize_openai
from app.live_providers.sarvam_tts import SarvamTTS
from app.live_providers.sarvam_stt import SarvamSTT, _fallback_transcribe_whisper
from app.live_providers._speech_common import require_wav
from app.live_providers.readiness import assess_voice_readiness

SAMPLES = {"te-IN": "నమస్కారం. ఇది పరీక్ష.", "hi-IN": "नमस्कार। यह एक परीक्षण है।", "en-IN": "Hello. This is a test."}


def normalized(text):
    return " ".join("".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in unicodedata.normalize("NFC", text).casefold()).split())


def similarity(expected, actual):
    return SequenceMatcher(None, normalized(expected), normalized(actual), autojunk=False).ratio()


async def check_language(settings, lang, sample):
    routes = []
    sarvam_key = settings.sarvam_tts_api_key or settings.sarvam_api_key
    if sarvam_key:
        routes.append(("sarvam", lambda: SarvamTTS(api_key=sarvam_key).synthesize(
            text=sample, language_code=lang, allow_openai_fallback=False)))
    if settings.cartesia_api_key:
        routes.append(("cartesia", lambda: CartesiaTTS(api_key=settings.cartesia_api_key, model=settings.cartesia_model).synthesize(
            text=sample, language_code=lang, allow_openai_fallback=False)))
    if settings.openai_api_key:
        routes.append(("openai", lambda: _fallback_synthesize_openai(text=sample, language_code=lang)))
    audio = None
    for name, invoke in routes:
        started = time.perf_counter()
        try:
            result = await invoke()
            if not result:
                raise ValueError("Empty speech result")
            require_wav(result)
            audio = audio or result
            print(f"{lang} {name} TTS OK {int((time.perf_counter()-started)*1000)}ms")
        except Exception as exc:
            print(f"{lang} {name} TTS FAILED {type(exc).__name__}")
    if audio is None:
        print(f"{lang} STT SKIPPED: no valid synthetic speech")
        return False
    stt_routes = []
    stt_key = settings.sarvam_api_key or settings.sarvam_tts_api_key
    if stt_key:
        stt_routes.append(("sarvam", lambda: SarvamSTT(api_key=stt_key).transcribe(
            audio_bytes=audio, language_code=lang, allow_openai_fallback=False)))
    if settings.openai_api_key:
        stt_routes.append(("openai", lambda: _fallback_transcribe_whisper(audio_bytes=audio, language_code=lang)))
    recognized = False
    for name, invoke in stt_routes:
        started = time.perf_counter()
        try:
            result = await invoke()
            if result is None or not result.text.strip():
                raise ValueError("Empty transcript")
            score = similarity(sample, result.text)
            print(f"{lang} {name} STT OK {int((time.perf_counter()-started)*1000)}ms synthetic_text_similarity={score:.2f}")
            recognized |= score >= 0.75
        except Exception as exc:
            print(f"{lang} {name} STT FAILED {type(exc).__name__}")
    return recognized


async def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language", choices=[*SAMPLES, "all"], default="all")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow-billable", action="store_true", help="Invoke configured speech providers on synthetic samples.")
    mode.add_argument("--check-config", action="store_true", help="Inspect credential presence and route configuration only; no network calls.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    if args.check_config:
        reports = {lang: assess_voice_readiness(settings, lang) for lang in SAMPLES if args.language in ("all", lang)}
        print(json.dumps({"kind": "configuration_only", "credentials_verified": False,
                          "languages": {lang: {**asdict(report), "configured": report.ready}
                                        for lang, report in reports.items()}}, indent=2))
        return 0 if all(report.ready for report in reports.values()) else 1
    results = []
    for lang, sample in SAMPLES.items():
        if args.language in ("all", lang):
            results.append(await check_language(settings, lang, sample))
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
