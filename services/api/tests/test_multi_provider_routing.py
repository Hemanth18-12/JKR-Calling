"""Regression tests for multi-provider speech routing, Inworld AI, Cartesia 402 WS classification, and circuit snapshots."""
from __future__ import annotations

import base64
import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.config import Settings
from app.live_providers._speech_common import (
    basic_auth_header,
    ordered_llm_providers,
    ordered_stt_providers,
    ordered_tts_providers,
)
from app.live_providers.cartesia_streaming_tts import _classify_error as cartesia_classify
from app.live_providers.inworld_streaming_tts import (
    InworldStreamingTTS,
    _classify_error as inworld_classify,
)
from app.live_providers.inworld_stt import InworldSTT, UnsupportedLanguageError, supports_language
from app.live_providers.inworld_tts import InworldTTS
from app.live_providers.readiness import assess_voice_readiness
from app.live_providers.speech_deadline import SpeechCircuit
from app.live_providers.speech_diagnostics import ProviderSpeechError
from app.live_providers.streaming_tts import (
    TTSAudioChunk,
    TTSFailureClass,
    TTSFirstAudio,
    TTSGenerationCompleted,
    TTSStreamFailed,
)
from app.live_providers.tts_recovery import (
    configured_tts_route_names,
    reset_tts_circuits,
    synthesize_with_recovery,
    tts_circuit_status,
)


def _pcm_wav_silence() -> bytes:
    from app.live_providers.speech_diagnostics import pcm_to_wav

    return pcm_to_wav(b"\x00\x00" * 160, sample_rate=8000)


def test_cartesia_and_inworld_classify_402_as_payment_required():
    assert cartesia_classify("402: insufficient credits", status_code=402) is TTSFailureClass.PAYMENT_REQUIRED
    assert cartesia_classify("payment required: billing exhausted") is TTSFailureClass.PAYMENT_REQUIRED
    assert inworld_classify("402: quota exhausted", status_code=402) is TTSFailureClass.PAYMENT_REQUIRED
    assert inworld_classify("401: bad key", status_code=401) is TTSFailureClass.AUTH_ERROR
    assert inworld_classify("429: rate limited", status_code=429) is TTSFailureClass.RATE_LIMIT


def test_basic_auth_header_does_not_double_encode():
    key = "QWxhZGRpbjpvcGVuIHNlc2FtZQ=="
    assert basic_auth_header(key) == f"Basic {key}"
    assert basic_auth_header(f"Basic {key}") == f"Basic {key}"


def test_provider_order_parsing_and_deduplication():
    settings = Settings(
        tts_provider="sarvam",
        tts_provider_order="'sarvam, cartesia, inworld, openai, invalid, cartesia'",
        stt_provider_order="sarvam,groq,inworld,openai",
        llm_provider_order="groq,openai,inworld",
    )
    assert ordered_tts_providers(settings) == ("sarvam", "cartesia", "inworld", "openai")
    assert ordered_stt_providers(settings) == ("sarvam", "groq", "inworld", "openai")
    assert ordered_llm_providers(settings) == ("groq", "openai", "inworld")


@pytest.mark.asyncio
async def test_inworld_stt_rejects_telugu_and_accepts_hindi_english():
    assert supports_language("hi-IN") is True
    assert supports_language("en-IN") is True
    assert supports_language("te-IN") is False
    assert supports_language("te") is False

    stt = InworldSTT(api_key="test_b64_key==")
    with pytest.raises(UnsupportedLanguageError):
        await stt.transcribe(audio_bytes=b"abc", language_code="te-IN")

    req = httpx.Request("POST", "https://api.inworld.ai/stt/v1/transcribe")
    fake_resp = httpx.Response(200, json={"transcript": "नमस्ते", "language": "hi"}, request=req)
    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value=fake_resp)
    with patch("app.live_providers.inworld_stt.get_shared_http_client", return_value=fake_client):
        result = await stt.transcribe(audio_bytes=b"abc", language_code="hi-IN")
    assert result.text == "नमस्ते"
    assert result.provider == "inworld"
    assert fake_client.post.call_args.kwargs["headers"]["Authorization"] == "Basic test_b64_key=="


@pytest.mark.asyncio
async def test_inworld_tts_ndjson_stream_returns_valid_wav_with_basic_auth():
    pcm = b"\x01\x00" * 160
    ndjson = "\n".join([
        json.dumps({"result": {"audioContent": base64.b64encode(pcm[:160]).decode("ascii")}}),
        json.dumps({"result": {"audioContent": base64.b64encode(pcm[160:]).decode("ascii")}}),
    ])
    req = httpx.Request("POST", "https://api.inworld.ai/tts/v1/voice:stream")
    fake_resp = httpx.Response(200, text=ndjson, request=req)
    fake_client = MagicMock()
    fake_client.post = AsyncMock(return_value=fake_resp)

    tts = InworldTTS(api_key="raw_b64_key==", model="inworld-tts-2-flash", voice_id="Riya")
    with patch("app.live_providers.inworld_tts.get_shared_http_client", return_value=fake_client):
        wav = await tts.synthesize(text="Hello", language_code="te-IN")
    assert wav.startswith(b"RIFF")
    sent_headers = fake_client.post.call_args.kwargs["headers"]
    assert sent_headers["Authorization"] == "Basic raw_b64_key=="
    sent_json = fake_client.post.call_args.kwargs["json"]
    assert sent_json["modelId"] == "inworld-tts-2-flash"
    assert sent_json["audioConfig"]["audioEncoding"] == "LINEAR16"


def test_inworld_streaming_tts_parses_audio_completion_and_402_error():
    client = InworldStreamingTTS(api_key="b64_key==")
    raw_audio = b"\xff" * 80
    b64 = base64.b64encode(raw_audio).decode("ascii")
    events = client._parse_event({
        "contextId": "resp_1",
        "result": {"audioChunk": {"audioContent": b64}, "flushCompleted": True},
    })
    assert isinstance(events[0], TTSFirstAudio)
    assert isinstance(events[1], TTSAudioChunk)
    assert events[1].codec == "mulaw"
    assert events[1].sample_rate == 8000
    assert isinstance(events[2], TTSGenerationCompleted)

    err_events = client._parse_event({
        "contextId": "resp_1",
        "error": {"code": 402, "message": "quota exceeded"},
    })
    assert len(err_events) == 1
    assert isinstance(err_events[0], TTSStreamFailed)
    assert err_events[0].failure_class is TTSFailureClass.PAYMENT_REQUIRED


def test_readiness_skips_inworld_stt_for_telugu_but_allows_hindi():
    settings = Settings(
        app_env="production",
        enable_live_calls=True,
        authorized_test_numbers="+918019101606",
        public_webhook_base_url="https://jkr-api.onrender.com",
        twilio_account_sid="AC123",
        twilio_auth_token="tok",
        twilio_from_number="+15005550006",
        twilio_voice_transport="record",
        stt_provider_order="inworld,sarvam",
        inworld_api_key="iw_key",
        inworld_stt_enabled=True,
        sarvam_api_key="",
        openai_api_key="",
    )
    te = assess_voice_readiness(settings, "te-IN")
    assert "inworld_stt" not in te.stt_routes
    assert te.speech_blockers
    hi = assess_voice_readiness(settings, "hi-IN")
    assert "inworld_stt" in hi.stt_routes
    assert not hi.speech_blockers


@pytest.mark.asyncio
async def test_tts_recovery_falls_through_sarvam_cartesia_to_inworld():
    reset_tts_circuits()
    settings = Settings(
        tts_provider="sarvam",
        tts_provider_order="sarvam,cartesia,inworld,openai",
        sarvam_tts_api_key="s_key",
        cartesia_api_key="c_key",
        inworld_api_key="i_key",
        openai_api_key="o_key",
    )
    assert configured_tts_route_names(settings) == ["sarvam_tts", "cartesia_tts", "inworld_tts", "openai_tts"]

    good_wav = _pcm_wav_silence()
    with (
        patch("app.live_providers.tts_recovery.SarvamTTS.synthesize", AsyncMock(side_effect=ProviderSpeechError("sarvam_tts", status_code=402, category="payment_required"))),
        patch("app.live_providers.tts_recovery.CartesiaTTS.synthesize", AsyncMock(side_effect=ProviderSpeechError("cartesia_tts", status_code=402, category="payment_required"))),
        patch("app.live_providers.tts_recovery.InworldTTS.synthesize", AsyncMock(return_value=good_wav)),
    ):
        audio = await synthesize_with_recovery(text="Hi", language_code="te-IN", settings=settings)

    assert audio == good_wav
    snap = tts_circuit_status()
    assert snap["sarvam_tts"]["state"] == "open"
    assert snap["sarvam_tts"]["last_http_status"] == 402
    assert snap["cartesia_tts"]["state"] == "open"
    assert snap["inworld_tts"]["state"] == "closed"
    assert snap["inworld_tts"]["last_success_at"] is not None
    reset_tts_circuits()


def test_speech_circuit_snapshot_tracks_timestamps():
    c = SpeechCircuit()
    assert c.snapshot()["state"] == "closed"
    c.failure(ProviderSpeechError("sarvam_tts", status_code=402, category="payment_required"))
    snap = c.snapshot()
    assert snap["state"] == "open"
    assert snap["last_failure_at"] is not None
    c.success()
    snap2 = c.snapshot()
    assert snap2["state"] == "closed"
    assert snap2["last_success_at"] is not None


async def test_inworld_interruption_discards_buffer_and_empty_completion_object():
    client = InworldStreamingTTS(api_key="fixture")
    client._ws = AsyncMock()
    client._created_contexts.add("r1")
    await client.cancel("r1")
    assert json.loads(client._ws.send.await_args.args[0]) == {"contextId": "r1", "cancel_context": {}}
    result = client._parse_event({"result": {"contextId": "r2", "flushCompleted": {}}})
    assert isinstance(result[0], TTSGenerationCompleted)
    failure = client._parse_event({"result": {"contextId": "r3", "status": {"code": 429, "message": "limit"}}})
    assert failure[0].failure_class is TTSFailureClass.RATE_LIMIT
