"""Offline regressions for multilingual, missing-key and malformed-audio failures."""
from __future__ import annotations

import base64
import logging
import uuid

import httpx
import pytest

from app.config import Settings
from app.live_providers import cartesia_tts, sarvam_stt, sarvam_tts, tts_recovery
from app.live_providers.speech_diagnostics import pcm_to_wav
from app.live_providers._speech_common import select_tts_provider
from app.modules.live_call import service
from app.modules.live_call.transport import transitional_bridge
from app.modules.live_call.transport.audio_codec import pcm16_to_wav_bytes
from app.modules.live_call.transport.session import RealtimeMediaSession
from app.modules.live_call.transport.twilio_media_stream import _connect_streaming_tts

PCM = b"\x01\x00" * 80
WAV = pcm16_to_wav_bytes(PCM, sample_rate=8000)


@pytest.mark.parametrize("language,expected", [("te-IN", "te"), ("hi-IN", "hi"), ("en-IN", "en"), ("unknown", None)])
async def test_whisper_fallback_uses_language_hint_and_never_invents_confidence(monkeypatch, caplog, language, expected):
    caplog.set_level(logging.INFO)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_KEY", "test-alias")
    calls = []

    class Client:
        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            req = httpx.Request("POST", url)
            if "sarvam" in url:
                return httpx.Response(503, request=req)
            return httpx.Response(200, json={"text": " private transcript "}, request=req)

    monkeypatch.setattr(sarvam_stt, "get_shared_http_client", Client)
    result = await sarvam_stt.SarvamSTT(api_key="sarvam-test").transcribe(audio_bytes=WAV, language_code=language)
    assert result.text == "private transcript"
    assert result.detected_language_code is None
    assert result.language_probability is None
    assert calls[-1][1]["data"].get("language") == expected
    assert calls[-1][1]["headers"]["Authorization"] == "Bearer test-alias"
    assert "private transcript" not in caplog.text


async def test_sarvam_success_with_missing_or_empty_transcript_falls_back(monkeypatch):
    monkeypatch.setattr(sarvam_stt, "openai_speech_key", lambda: "test-openai")
    calls = []

    class Client:
        async def post(self, url, **kwargs):
            calls.append(url)
            req = httpx.Request("POST", url)
            return httpx.Response(200, json=primary if "sarvam" in url else {"text": "fallback"}, request=req)

    monkeypatch.setattr(sarvam_stt, "get_shared_http_client", Client)
    stt = sarvam_stt.SarvamSTT(api_key="test")
    primary = {"error": "no transcript"}
    assert (await stt.transcribe(audio_bytes=WAV, language_code="en-IN")).text == "fallback"
    primary = {"transcript": ""}
    calls.clear()
    # Current provider-recovery behavior: the audio-quality gate rejects
    # silence before STT; a blank transcript for a submitted turn is not
    # a successful recognition and should try the configured alternate.
    assert (await stt.transcribe(audio_bytes=WAV, language_code="en-IN")).text == "fallback"
    assert len(calls) == 2


@pytest.mark.parametrize("provider", [sarvam_tts, cartesia_tts])
@pytest.mark.parametrize("language,expected", [
    ("en-IN", "AI assistant"),
    ("hi-IN", "AI assistant"),
    ("te-IN", "AI అసిస్టెంట్"),
])
async def test_tts_multilingual_cleanup_and_audio_validation(monkeypatch, provider, language, expected):
    monkeypatch.setattr(provider, "openai_speech_key", lambda: "test-openai")
    calls = []

    class Client:
        async def post(self, url, **kwargs):
            req = httpx.Request("POST", url)
            calls.append(kwargs["json"])
            if "sarvam" in url:
                return httpx.Response(200, json={"audios": [base64.b64encode(b"bad WAV").decode()]}, request=req)
            if "cartesia" in url:
                return httpx.Response(200, content=b"bad WAV", request=req)
            return httpx.Response(200, content=PCM, request=req)

    monkeypatch.setattr(provider, "get_shared_http_client", Client)
    cls = sarvam_tts.SarvamTTS if provider is sarvam_tts else cartesia_tts.CartesiaTTS
    if language == "te-IN":
        with pytest.raises(RuntimeError, match="fallback failed"):
            await cls(api_key="test").synthesize(text=" AI assistant ", language_code=language)
        assert len(calls) == 1  # no unsupported OpenAI TTS request
        assert calls[0].get("text", calls[0].get("transcript")) == expected
        return
    assert await cls(api_key="test").synthesize(text=" AI assistant ", language_code=language) == pcm_to_wav(PCM)
    assert calls[0].get("text", calls[0].get("transcript")) == expected
    assert calls[1]["input"] == expected


@pytest.mark.parametrize("provider", [sarvam_tts, cartesia_tts])
async def test_empty_openai_audio_is_not_reported_as_success(monkeypatch, provider):
    monkeypatch.setattr(provider, "openai_speech_key", lambda: "test-openai")
    if provider is cartesia_tts:
        monkeypatch.delenv("CARTESIA_API_KEY", raising=False)

    class Client:
        async def post(self, url, **kwargs):
            return httpx.Response(200, content=b"", request=httpx.Request("POST", url))

    monkeypatch.setattr(provider, "get_shared_http_client", Client)
    cls = sarvam_tts.SarvamTTS if provider is sarvam_tts else cartesia_tts.CartesiaTTS
    with pytest.raises(RuntimeError, match="fallback failed"):
        await cls(api_key="").synthesize(text="hello", language_code="en-IN")


@pytest.mark.parametrize("preferred,cartesia,sarvam,expected", [
    ("sarvam", "cartesia", "sarvam", "sarvam"),
    ("cartesia", "cartesia", "sarvam", "cartesia"),
    ("cartesia", "", "sarvam", "sarvam"),
    ("sarvam", "cartesia", "", "cartesia"),
])
def test_provider_selection_respects_config(preferred, cartesia, sarvam, expected):
    assert select_tts_provider(Settings(
        tts_provider=preferred, cartesia_api_key=cartesia,
        sarvam_api_key=sarvam, sarvam_tts_api_key="",
    )) == expected


async def test_missing_streaming_credentials_degrade_to_batch_without_crashing(monkeypatch):
    monkeypatch.delenv("CARTESIA_API_KEY", raising=False)
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    await _connect_streaming_tts(
        session, language_code="en-IN", tts_speaker=None, tts_pace=1,
        settings=Settings(tts_provider="cartesia", cartesia_api_key="", sarvam_api_key="", sarvam_tts_api_key=""),
    )
    assert session.tts_streaming_session is None
    assert session.pipeline_coordinator is None


async def test_bad_audio_from_batch_bridge_returns_failure_not_exception(monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        async def synthesize(self, **kwargs):
            return b"bad WAV"

    monkeypatch.setattr(tts_recovery, "SarvamTTS", Client)
    assert await transitional_bridge.synthesize_for_stream(
        "hello", language_code="en-IN", speaker=None,
        settings=Settings(tts_provider="sarvam", sarvam_tts_api_key="test"),
    ) is None


async def test_audio_cache_write_failure_degrades_to_say(monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        async def synthesize(self, **kwargs):
            return WAV

    async def fail(*args, **kwargs):
        raise OSError("read-only audio cache")

    monkeypatch.setattr(tts_recovery, "SarvamTTS", Client)
    monkeypatch.setattr(service, "cache_audio", fail)
    assert await service._speak(
        "hello", language_code="en-IN", redis=None,
        settings=Settings(tts_provider="sarvam", sarvam_tts_api_key="test"),
    ) == ("say", "hello")


async def test_failed_stream_setup_respects_no_batch_policy(monkeypatch):
    from unittest.mock import AsyncMock

    batch = AsyncMock(return_value=None)
    monkeypatch.setattr(transitional_bridge, "synthesize_for_stream", batch)
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    settings = Settings(_env_file=None, twilio_voice_transport="media_stream", tts_mode="streaming",
                        tts_stream_failure_policy="fail", sarvam_api_key="", sarvam_tts_api_key="", cartesia_api_key="")
    await _connect_streaming_tts(session, language_code="en-IN", tts_speaker=None, tts_pace=1, settings=settings)
    result = await transitional_bridge.speak_turn_reply(
        reply_text="hello", session=session, language_code="en-IN", settings=settings,
        speaker=None, response_handle=None, callback_fired=False,
    )
    assert result.fatal_failure
    batch.assert_not_awaited()
