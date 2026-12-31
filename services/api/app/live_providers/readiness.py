"""Configuration-only live voice readiness. Never contacts a provider.

A configured route is *not* a healthy or authenticated provider. This
module also supplies the pre-dial guard so impossible speech setups are
rejected before a recipient's number is dialed.
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from urllib.parse import urlsplit

from app.config import Settings
from app.live_providers._speech_common import (
    ordered_llm_providers,
    ordered_stt_providers,
    ordered_tts_providers,
    supports_tts_language,
    tts_key_present,
)
from app.live_providers.inworld_stt import supports_language as inworld_stt_supports_language


@dataclass(frozen=True)
class VoiceReadiness:
    transport: str
    stt_mode: str
    tts_mode: str
    stt_routes: tuple[str, ...]
    tts_routes: tuple[str, ...]
    speech_blockers: tuple[str, ...]
    call_blockers: tuple[str, ...]
    warnings: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return not (self.speech_blockers or self.call_blockers)


def _present(value: str) -> bool:
    return bool(value and value.strip())


def _https_callback_configured(url: str) -> bool:
    """Reject clearly unusable callbacks; never resolves or contacts a host."""
    try:
        parsed = urlsplit(url.strip())
        host = parsed.hostname
        _ = parsed.port  # reject malformed/out-of-range ports
        if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.query or parsed.fragment:
            return False
        if host == "localhost" or host.endswith(".localhost"):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return "." in host  # The hostname still needs a real external reachability check.
    except ValueError:
        return False


def assess_voice_readiness(settings: Settings, language_code: str) -> VoiceReadiness:
    sarvam = _present(settings.sarvam_api_key) or _present(settings.sarvam_tts_api_key)
    groq_stt = settings.groq_stt_fallback_enabled and _present(settings.groq_api_key)
    groq_llm = settings.groq_streaming_llm_enabled and _present(settings.groq_api_key)
    inworld_key = _present(getattr(settings, "inworld_api_key", ""))
    inworld_stt = inworld_key and bool(getattr(settings, "inworld_stt_enabled", False))
    inworld_llm = inworld_key and bool(getattr(settings, "inworld_llm_enabled", False))
    openai = _present(settings.openai_api_key)

    tts_routes = [route for route in ordered_tts_providers(settings)
                  if tts_key_present(settings, route) and supports_tts_language(route, language_code)]

    speech_blockers: list[str] = []
    call_blockers: list[str] = []
    warnings: list[str] = []

    def _batch_stt_candidates() -> list[str]:
        candidates: list[str] = []
        for provider in ordered_stt_providers(settings):
            if provider == "sarvam" and sarvam:
                candidates.append("sarvam_batch")
            elif provider == "groq" and groq_stt:
                candidates.append("groq_whisper")
            elif provider == "inworld" and inworld_stt:
                if inworld_stt_supports_language(language_code):
                    candidates.append("inworld_stt")
                else:
                    warnings.append(f"Inworld STT skipped for {language_code} (Telugu is not officially confirmed on Inworld STT).")
            elif provider == "openai" and openai:
                candidates.append("openai_whisper")
        return candidates

    if settings.effective_stt_mode == "streaming":
        stt_routes = ["sarvam_streaming"] if sarvam else []
        if settings.stt_stream_failure_policy == "batch_next_turn":
            stt_routes.extend(_batch_stt_candidates())
            if not sarvam and stt_routes:
                warnings.append("SARVAM_API_KEY is missing; streaming STT will immediately fall back to batch Whisper.")
        elif not sarvam:
            speech_blockers.append("Streaming STT requires SARVAM_API_KEY or SARVAM_TTS_API_KEY with its current failure policy.")
    else:
        stt_routes = _batch_stt_candidates()
    if not stt_routes and not speech_blockers:
        speech_blockers.append("No speech recognition route: configure SARVAM_API_KEY, GROQ_API_KEY, or OPENAI_API_KEY.")

    if openai and not supports_tts_language("openai", language_code):
        warnings.append("OpenAI TTS skipped because Telugu is not a documented synthesis language.")
    if not tts_routes:
        if settings.twilio_voice_transport == "record" and (
            language_code.lower().startswith("en") or settings.twilio_say_fallback_enabled
        ):
            warnings.append("External TTS is not configured; Record mode can only use Twilio Say fallback.")
        else:
            speech_blockers.append("No speech synthesis route: configure SARVAM_TTS_API_KEY, SARVAM_API_KEY, CARTESIA_API_KEY, INWORLD_API_KEY, or OPENAI_API_KEY.")
    elif settings.twilio_say_fallback_enabled and settings.twilio_voice_transport == "record":
        warnings.append("TWILIO_SAY_FALLBACK_ENABLED is on; Record mode may use Twilio Say if external TTS fails.")
    if settings.effective_tts_mode == "streaming" and tts_routes == ["openai"]:
        if settings.tts_stream_failure_policy == "fail":
            speech_blockers.append("Streaming TTS is required but only batch OpenAI TTS is configured.")
        else:
            warnings.append("No native streaming TTS credential; batch OpenAI TTS is the available route.")

    has_any_llm = any(
        (p == "openai" and openai) or (p == "groq" and groq_llm) or (p == "inworld" and inworld_llm)
        for p in ordered_llm_providers(settings)
    )
    if not has_any_llm:
        warnings.append("No active LLM route configured (OPENAI_API_KEY, enabled GROQ_API_KEY, or enabled INWORLD_API_KEY); responses may fall back to deterministic templates.")
    if settings.twilio_voice_transport == "record":
        warnings.append("Record mode adds endpointing and HTTP round trips; real-call latency target is unverified.")

    if not settings.enable_live_calls:
        call_blockers.append("ENABLE_LIVE_CALLS is disabled.")
    destination_issues = warnings if settings.testlab_verified_numbers_enabled else call_blockers
    if not settings.authorized_test_numbers_list:
        destination_issues.append("AUTHORIZED_TEST_NUMBERS is empty.")
    elif not settings.authorized_test_numbers_valid:
        destination_issues.append("AUTHORIZED_TEST_NUMBERS requires explicit E.164 destinations without wildcards.")
    for attribute, variable in (("twilio_account_sid", "TWILIO_ACCOUNT_SID"),
                                ("twilio_auth_token", "TWILIO_AUTH_TOKEN"),
                                ("twilio_from_number", "TWILIO_FROM_NUMBER")):
        if not _present(getattr(settings, attribute)):
            call_blockers.append(f"Missing {variable}.")
    if not _https_callback_configured(settings.effective_public_webhook_base_url):
        call_blockers.append("Configure an externally reachable HTTPS PUBLIC_WEBHOOK_BASE_URL (or API_BASE_URL).")
    if settings.twilio_voice_transport not in {"record", "media_stream"}:
        call_blockers.append("Unsupported TWILIO_VOICE_TRANSPORT; use record or media_stream.")
    return VoiceReadiness(transport=settings.twilio_voice_transport,
                          stt_mode=settings.effective_stt_mode, tts_mode=settings.effective_tts_mode,
                          stt_routes=tuple(stt_routes), tts_routes=tuple(tts_routes),
                          speech_blockers=tuple(speech_blockers), call_blockers=tuple(call_blockers),
                          warnings=tuple(warnings))
