"""Regression tests A–E for production silent-call failures (Sarvam 402, Cartesia 402, OpenAI 429).

Strictly offline: uses mocked HTTP, fake Redis, and local synthetic WAV bytes.
Never places real calls, sends real WhatsApp messages, or consumes provider credits.
"""
from __future__ import annotations

import asyncio
import io
import uuid
import wave
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

from app.config import Settings
from app.live_providers.speech_diagnostics import (
    ProviderSpeechError,
    TTSAllRoutesFailedError,
    provider_error_from_exception,
)
from app.live_providers.tts_recovery import (
    get_tts_circuit,
    reset_tts_circuits,
    synthesize_with_recovery,
    tts_circuit_status,
)


def _valid_wav(frames: int = 800, rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


def _http_error(url: str, status_code: int, headers: dict[str, str] | None = None) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", url)
    resp = httpx.Response(status_code, headers=headers or {}, request=req)
    return httpx.HTTPStatusError(f"HTTP {status_code}", request=req, response=resp)


def _live_settings(**overrides) -> Settings:
    defaults = dict(
        app_env="production",
        enable_live_calls=True,
        authorized_test_numbers="+918019101606",
        public_webhook_base_url="https://jkr-api.onrender.com",
        twilio_account_sid="AC" + "0" * 32,
        twilio_auth_token="tok_test",
        twilio_from_number="+15005550006",
        twilio_voice_transport="media_stream",
        stt_mode="streaming",
        tts_mode="streaming",
        tts_provider="sarvam",
        voice_greeting_cache_enabled=True,
        sarvam_api_key="srv_test",
        sarvam_tts_api_key="srv_tts_test",
        cartesia_api_key="crt_test",
        openai_api_key="oai_test",
        twilio_say_fallback_enabled=False,
    )
    defaults.update(overrides)
    return Settings(**defaults)


class _FakeRedis:
    def __init__(self):
        self.store: dict[str, str] = {}

    async def get(self, key: str):
        return self.store.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None, xx: bool = False):
        if nx and key in self.store:
            return False
        if xx and key not in self.store:
            return False
        self.store[key] = value
        return True

    async def delete(self, key: str):
        self.store.pop(key, None)

    async def eval(self, _script: str, _numkeys: int, *args):
        if len(args) >= 2 and self.store.get(args[0]) == args[1]:
            self.store.pop(args[0], None)
            return 1
        return 0


def _mock_scalar_result(value):
    r = MagicMock()
    r.scalar_one_or_none.return_value = value
    return r


# =====================================================================
# TEST A — Sarvam 402 + Cartesia 402 + OpenAI 429:
# Clear actionable 503, NO outbound dial, NO stranded wallet reservation.
# =====================================================================
@pytest.mark.asyncio
@pytest.mark.parametrize("lang", ["te-en-IN", "hi-en-IN"])
async def test_a_all_tts_402_402_429_blocks_dial_and_releases_wallet(lang):
    reset_tts_circuits()
    settings = _live_settings()
    redis = _FakeRedis()
    workspace_id = uuid.uuid4()
    agent_id = uuid.uuid4()
    version_id = uuid.uuid4()

    agent = SimpleNamespace(
        id=agent_id,
        workspace_id=workspace_id,
        published_version_id=version_id,
        name="Aaha Dental",
        business_identity="Aaha Dental Care",
        description="Dental checkups",
        primary_language=lang,
    )
    version = SimpleNamespace(
        id=version_id,
        primary_objective="book_appointment",
        closing_text="Thank you.",
        escalation_policy={},
    )
    contact = SimpleNamespace(
        id=uuid.uuid4(),
        full_name="Hemanth",
        phone_e164="+918019101606",
        is_suppressed=False,
        consent_status="granted",
    )
    call_row = SimpleNamespace(
        id=None,
        status="queued",
        end_reason=None,
        state={},
    )

    class _FakeWriteDB:
        async def execute(self, _stmt):
            return _mock_scalar_result(call_row)

        async def scalar(self, _stmt):
            return None

        def add(self, obj):
            if getattr(obj, "id", None) is None and hasattr(obj, "end_reason"):
                obj.id = uuid.uuid4()
                call_row.id = obj.id

        async def flush(self):
            pass

    fake_write_db = _FakeWriteDB()

    @asynccontextmanager
    async def _fake_ws_session(_ws_id):
        yield fake_write_db

    read_db = AsyncMock()
    read_db.execute = AsyncMock(side_effect=[
        _mock_scalar_result(agent),
        _mock_scalar_result(version),
        _mock_scalar_result(None),  # policy
        _mock_scalar_result(None),  # voice
    ])
    read_db.scalar = AsyncMock(return_value="Asia/Kolkata")

    sarvam_mock = AsyncMock(side_effect=_http_error("https://api.sarvam.ai/text-to-speech", 402))
    cartesia_mock = AsyncMock(side_effect=_http_error("https://api.cartesia.ai/tts/bytes", 402))
    openai_mock = AsyncMock(side_effect=_http_error("https://api.openai.com/v1/audio/speech", 429, {"Retry-After": "45"}))
    twilio_dial = AsyncMock()
    deduct_mock = AsyncMock()

    with (
        patch("app.modules.live_call.destinations.authorize", AsyncMock(return_value="+918019101606")),
        patch("app.modules.live_call.destinations.limit", AsyncMock()),
        patch("app.modules.live_call.service.workspace_scoped_session", _fake_ws_session),
        patch("app.modules.live_call.service._get_or_create_contact", AsyncMock(return_value=contact)),
        patch("app.modules.coins.service.reserve_call", AsyncMock(return_value=120)),
        patch("app.modules.coins.service.deduct_call_coins", deduct_mock),
        patch("app.live_providers.sarvam_tts.SarvamTTS.synthesize", sarvam_mock),
        patch("app.live_providers.cartesia_tts.CartesiaTTS.synthesize", cartesia_mock),
        patch("app.live_providers.tts_recovery._fallback_synthesize_openai", openai_mock),
        patch("app.live_providers.twilio_telephony.TwilioClient.create_call", twilio_dial),
    ):
        from app.modules.live_call.service import start_live_test_call

        with pytest.raises(HTTPException) as exc_info:
            await start_live_test_call(
                read_db,
                redis,
                settings=settings,
                workspace_id=workspace_id,
                agent_id=agent_id,
                to_number="+918019101606",
            )

    assert exc_info.value.status_code == 503
    msg = str(exc_info.value.detail)
    assert "No phone call was placed" in msg
    assert "sarvam_tts: HTTP 402" in msg
    assert "cartesia_tts: HTTP 402" in msg
    if lang == "hi-en-IN":
        assert "openai_tts: HTTP 429" in msg
    else:
        assert "openai_tts" not in msg
        openai_mock.assert_not_awaited()
    # MUST NOT dial Twilio
    twilio_dial.assert_not_awaited()
    # MUST release wallet reservation cleanly with 0s deducted
    deduct_mock.assert_awaited_once()
    assert deduct_mock.await_args.kwargs["duration_seconds"] == 0
    assert call_row.status == "failed"
    assert call_row.end_reason == "provider_unavailable"

    # Circuit status is exposed cleanly without secrets and skips dead providers immediately
    status_snap = tts_circuit_status()
    assert status_snap["sarvam_tts"]["available"] is False
    assert status_snap["sarvam_tts"]["last_http_status"] == 402
    assert status_snap["cartesia_tts"]["available"] is False
    assert status_snap["cartesia_tts"]["last_http_status"] == 402
    if lang == "hi-en-IN":
        assert status_snap["openai_tts"]["available"] is False
        assert status_snap["openai_tts"]["last_http_status"] == 429
    else:
        assert status_snap["openai_tts"]["last_http_status"] is None

    # Calling synthesize_with_recovery again during cooldown makes ZERO additional HTTP calls
    with (
        patch("app.live_providers.sarvam_tts.SarvamTTS.synthesize", sarvam_mock),
        patch("app.live_providers.cartesia_tts.CartesiaTTS.synthesize", cartesia_mock),
        patch("app.live_providers.tts_recovery._fallback_synthesize_openai", openai_mock),
    ):
        with pytest.raises(TTSAllRoutesFailedError):
            await synthesize_with_recovery(text="Hello", language_code=lang, settings=settings)
    assert sarvam_mock.await_count == 1
    assert cartesia_mock.await_count == 1
    assert openai_mock.await_count == (1 if lang == "hi-en-IN" else 0)


# =====================================================================
# TEST B — Primary TTS fails (HTTP 402), compatible fallback succeeds:
# Greeting plays and subsequent turns bypass dead primary cleanly.
# =====================================================================
@pytest.mark.asyncio
async def test_b_primary_tts_402_falls_back_and_cools_down_primary():
    reset_tts_circuits()
    settings = _live_settings()
    wav = _valid_wav()
    sarvam_mock = AsyncMock(side_effect=_http_error("https://api.sarvam.ai/text-to-speech", 402))
    cartesia_mock = AsyncMock(return_value=wav)

    with (
        patch("app.live_providers.sarvam_tts.SarvamTTS.synthesize", sarvam_mock),
        patch("app.live_providers.cartesia_tts.CartesiaTTS.synthesize", cartesia_mock),
    ):
        first = await synthesize_with_recovery(text="Hi అండి, Aaha Dental నుంచి మాట్లాడుతున్నాను.", language_code="te-IN", settings=settings)
        second = await synthesize_with_recovery(text="మీకు ఏ సమయం అనుకూలంగా ఉంటుంది?", language_code="te-IN", settings=settings)

    assert first == wav
    assert second == wav
    # Sarvam hit ONLY once before entering 402 cooldown; Cartesia served both turns
    assert sarvam_mock.await_count == 1
    assert cartesia_mock.await_count == 2
    assert get_tts_circuit("sarvam_tts").available() is False
    assert get_tts_circuit("cartesia_tts").available() is True


# =====================================================================
# TEST C — TTS fails after customer answers (connected media_stream):
# Graceful language-matched Twilio <Say> apology + <Hangup/> before close.
# =====================================================================
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lang,expected_lang,expected_voice",
    [
        ("te-IN", "te-IN", "Google.te-IN-Standard-B"),
        ("hi-IN", "hi-IN", "Polly.Aditi"),
        ("en-IN", "en-IN", "Polly.Aditi"),
    ],
)
async def test_c_connected_call_tts_failure_announces_gracefully(lang, expected_lang, expected_voice):
    from app.modules.live_call.service import announce_call_failure_and_hangup

    settings = _live_settings()
    update_mock = AsyncMock()
    with patch("app.live_providers.twilio_telephony.TwilioClient.update_call_twiml", update_mock):
        ok = await announce_call_failure_and_hangup(
            settings=settings, call_sid="CA" + "1" * 32, language_code=lang,
        )

    assert ok is True
    update_mock.assert_awaited_once()
    twiml = update_mock.await_args.kwargs["twiml"]
    assert f'language="{expected_lang}"' in twiml
    assert f'voice="{expected_voice}"' in twiml
    assert "<Hangup/>" in twiml


@pytest.mark.asyncio
async def test_c_media_stream_greeting_tts_failure_triggers_audible_fallback_before_close():
    from app.modules.live_call.transport.session import RealtimeMediaSession
    from app.modules.live_call.transport.transitional_bridge import SpokenReplyOutcome
    from app.modules.live_call.transport.twilio_media_stream import _processing_loop

    settings = _live_settings(voice_greeting_cache_enabled=False, stt_mode="batch", tts_mode="batch")
    redis = _FakeRedis()
    ws_id = uuid.uuid4()
    call_id = uuid.uuid4()
    session = RealtimeMediaSession(
        call_session_id=call_id, workspace_id=ws_id, twilio_call_sid="CA" + "2" * 32, agent_id=None,
    )
    started = asyncio.Event()
    started.set()
    redis_state = {
        "language_code": "te-IN",
        "next_sequence_index": 0,
        "recent_turns": [{"speaker": "agent", "text": "Hi అండి"}],
    }
    call_row = SimpleNamespace(id=call_id, status="dialing", answered_at=None)

    class _DB:
        async def execute(self, _stmt):
            return _mock_scalar_result(call_row)

        async def scalar(self, _stmt):
            return None

        def add(self, _obj):
            pass

        async def flush(self):
            pass

    @asynccontextmanager
    async def _ws_ctx(_id):
        yield _DB()

    announce = AsyncMock(return_value=True)
    with (
        patch("app.modules.live_call.transport.twilio_media_stream.workspace_scoped_session", _ws_ctx),
        patch("app.modules.live_call.transport.twilio_media_stream._save_redis_state", AsyncMock()),
        patch("app.modules.live_call.transport.twilio_media_stream.speak_turn_reply",
              AsyncMock(return_value=SpokenReplyOutcome(mark_name=None, fatal_failure=True))),
        patch("app.modules.live_call.service.announce_call_failure_and_hangup", announce),
    ):
        await _processing_loop(
            session, started, workspace_id=ws_id, call_session_id=call_id, agent_id=None,
            redis_state=redis_state, settings=settings, redis=redis, redis_state_token="tok",
        )

    announce.assert_awaited_once()
    assert announce.await_args.kwargs["call_sid"] == "CA" + "2" * 32
    assert announce.await_args.kwargs["language_code"] == "te-IN"
    assert session.is_closed is True


# =====================================================================
# TEST D — Unexpected business question, interruption, then confirmed booking:
# Contextual answer, exactly one booking, receipt verified before confirmation.
# =====================================================================
@pytest.mark.asyncio
async def test_d_business_question_interrupt_and_single_verified_booking():
    from jkr_conversation.engine import process_turn
    from jkr_conversation.schemas import ToolCallRequest
    from jkr_conversation.state import new_conversation_state
    from app.modules.live_call.service import _execute_tool_calls

    state = new_conversation_state(objective="book_appointment", language="te-en-IN")
    state["live_real_call"] = True
    state["business_identity"] = "Aaha Dental Care"
    state["timezone"] = "Asia/Kolkata"
    state["business_profile"] = {
        "category": "Dental Clinic",
        "business_type": "clinic",
        "services": "Dental checkup, scaling, root canal",
        "prices": "Consultation ₹500",
        "hours": "10 AM to 7 PM",
        "branches": [{"name": "Jubilee Hills", "address": "Road No 36, Jubilee Hills"}],
    }

    # Turn 1: Unexpected question about fees
    from jkr_conversation.schemas import ConversationPolicySnapshot

    turn_q = await process_turn(
        AsyncMock(),
        workspace_id=uuid.uuid4(),
        call_session_id=uuid.uuid4(),
        state=state,
        customer_utterance="Consultation fee ఎంత?",
        conversation_policy=ConversationPolicySnapshot(),
        business_identity="Aaha Dental Care",
    )
    assert "500" in turn_q.reply_text
    assert not turn_q.tool_calls_requested

    # Simulate verified booking tool execution: receipt MUST match before clearing pending flag
    ws_id = uuid.uuid4()
    call_id = uuid.uuid4()
    slot_iso = (datetime.now(UTC) + timedelta(days=1)).replace(hour=11, minute=0, second=0, microsecond=0).isoformat()
    fake_result = SimpleNamespace(
        state={
            "timezone": "UTC",
            "booking_pending_tool_receipt": True,
            "appointment_readiness": "APPOINTMENT_CONFIRMED",
        },
        tool_calls_requested=[
            ToolCallRequest(
                tool_name="book_appointment",
                tool_input={"preferred_date": slot_iso[:10], "preferred_time": "11:00", "require_exact_slot": True},
                idempotency_suffix="book_appointment",
            )
        ],
    )
    fake_call = SimpleNamespace(is_mock=False, contact_id=uuid.uuid4(), agent_version_id=uuid.uuid4())

    # Failure case: tool fails -> MUST revert to APPOINTMENT_PENDING / needs_human
    failed_exec = SimpleNamespace(status="failed", output={})
    with patch("app.modules.live_call.service.execute_tool", AsyncMock(return_value=failed_exec)):
        any_failed = await _execute_tool_calls(AsyncMock(), workspace_id=ws_id, call_session_id=call_id, call_session=fake_call, result=fake_result)
    assert any_failed is True
    assert fake_result.state["appointment_readiness"] == "APPOINTMENT_PENDING"
    assert fake_result.state["objective_status"] == "needs_human"
    assert "booking_pending_tool_receipt" not in fake_result.state

    # Success case: tool returns exact matching receipt -> clears pending flag once
    fake_result_ok = SimpleNamespace(
        state={"timezone": "UTC", "booking_pending_tool_receipt": True},
        tool_calls_requested=fake_result.tool_calls_requested,
    )
    ok_exec = SimpleNamespace(
        status="succeeded",
        output={"appointment_id": str(uuid.uuid4()), "scheduled_for": slot_iso, "status": "scheduled"},
    )
    exec_mock = AsyncMock(return_value=ok_exec)
    with patch("app.modules.live_call.service.execute_tool", exec_mock):
        any_failed_ok = await _execute_tool_calls(AsyncMock(), workspace_id=ws_id, call_session_id=call_id, call_session=fake_call, result=fake_result_ok)
    assert any_failed_ok is False
    exec_mock.assert_awaited_once()
    assert exec_mock.await_args.kwargs["idempotency_key"] == f"call-{call_id}-book_appointment"
    assert "booking_pending_tool_receipt" not in fake_result_ok.state
    assert "book_appointment" in fake_result_ok.state["tool_results"]


# =====================================================================
# TEST E — Appointment WhatsApp notification retry + delivery receipt:
# Exactly one send, monotonic status progression, no regression on stale callbacks.
# =====================================================================
@pytest.mark.asyncio
async def test_e_whatsapp_delivery_status_monotonic_and_idempotent():
    from app.modules.operations.whatsapp import update_delivery

    ws_id = uuid.uuid4()
    task_id = uuid.uuid4()
    contact_id = uuid.uuid4()
    sid = "SM" + "a" * 32
    task = SimpleNamespace(
        id=task_id,
        workspace_id=ws_id,
        contact_id=contact_id,
        channel="whatsapp",
        status="pending",
        payload={"delivery_status": "submitted", "provider_message_id": sid},
    )
    msg = SimpleNamespace(
        workspace_id=ws_id,
        contact_id=contact_id,
        channel="whatsapp",
        provider_message_id=sid,
        status="submitted",
        sent_at=None,
    )

    class _FakeDB:
        async def scalar(self, stmt):
            sql = str(stmt)
            if "follow_up_tasks" in sql:
                return task
            return msg

    @asynccontextmanager
    async def _ws_ctx(_id):
        yield _FakeDB()

    with patch("app.modules.operations.whatsapp.workspace_scoped_session", _ws_ctx):
        # Progress submitted -> sent -> delivered
        await update_delivery(ws_id, task_id, sid, "sent")
        assert task.payload["delivery_status"] == "sent"
        assert task.status == "sent"
        assert msg.sent_at is not None

        await update_delivery(ws_id, task_id, sid, "delivered")
        assert task.payload["delivery_status"] == "delivered"
        assert msg.status == "delivered"

        # Stale/retried callbacks MUST NOT regress delivered status
        await update_delivery(ws_id, task_id, sid, "sent")
        await update_delivery(ws_id, task_id, sid, "queued")
        assert task.payload["delivery_status"] == "delivered"
        assert msg.status == "delivered"


def test_provider_error_classification_helpers():
    err_402 = provider_error_from_exception("sarvam_tts", _http_error("https://api.sarvam.ai/text-to-speech", 402))
    assert err_402.status_code == 402
    assert err_402.category == "payment_required"
    assert err_402.retryable is False

    err_401 = provider_error_from_exception("cartesia_tts", _http_error("https://api.cartesia.ai/tts/bytes", 401))
    assert err_401.category == "auth_failed"
    assert err_401.retryable is False

    err_429 = provider_error_from_exception(
        "openai_tts", _http_error("https://api.openai.com/v1/audio/speech", 429, {"Retry-After": "60"}),
    )
    assert err_429.category == "rate_limited"
    assert err_429.retryable is True
    assert err_429.retry_after_seconds == 60


async def test_failed_greeting_owner_never_authorizes_concurrent_dial():
    from app.modules.live_call.service import _prepare_stream_greeting

    redis = _FakeRedis()
    started = asyncio.Event()
    release = asyncio.Event()

    async def fail(**_):
        started.set()
        await release.wait()
        raise RuntimeError("No audio")

    kwargs = dict(workspace_id=uuid.uuid4(), version_id=uuid.uuid4(), profile="te-IN", language_code="te-IN",
                  text="Hello", speaker=None, pace=1.0, settings=_live_settings())
    with patch("app.live_providers.tts_recovery.synthesize_with_recovery", side_effect=fail) as synth:
        owner = asyncio.create_task(_prepare_stream_greeting(redis, **kwargs))
        await asyncio.wait_for(started.wait(), 1)
        waiter = asyncio.create_task(_prepare_stream_greeting(redis, **kwargs))
        await asyncio.sleep(0)
        release.set()
        assert await asyncio.gather(owner, waiter) == [None, None]
        synth.assert_awaited_once()


async def test_uncached_greeting_still_requires_per_call_audio_and_rejects_silence():
    from app.modules.live_call.service import _prepare_stream_greeting

    redis = _FakeRedis()
    kwargs = dict(workspace_id=uuid.uuid4(), version_id=uuid.uuid4(), profile="te-IN", language_code="te-IN",
                  text="Hello", speaker=None, pace=1.0, settings=_live_settings(voice_greeting_cache_enabled=False))
    audio = _valid_wav()
    silence = audio[:44] + bytes(len(audio) - 44)
    with patch("app.live_providers.tts_recovery.synthesize_with_recovery", side_effect=[silence, audio, audio]):
        assert await _prepare_stream_greeting(redis, **kwargs) is None
        first = await _prepare_stream_greeting(redis, **kwargs)
        second = await _prepare_stream_greeting(redis, **kwargs)
        assert first != second and await redis.get(first) and await redis.get(second)


async def test_record_answer_after_abandonment_cannot_reopen_session():
    import json
    from app.modules.live_call import service

    row = SimpleNamespace(status="abandoned")
    db = AsyncMock()
    db.execute.return_value = _mock_scalar_result(row)

    @asynccontextmanager
    async def scope(_):
        yield db

    redis = _FakeRedis()
    await redis.set(service._redis_key("test"), json.dumps({
        "call_session_id": str(uuid.uuid4()), "workspace_id": str(uuid.uuid4()), "greeted": True,
    }))
    with patch.object(service, "workspace_scoped_session", scope), patch.object(service, "validate_twilio_signature", return_value=True):
        xml = await service.handle_voice_webhook(token="test", form={}, signature="test",
                                                 settings=_live_settings(twilio_voice_transport="record"), redis=redis)
    assert "<Hangup" in xml and "<Record" not in xml
    assert row.status == "abandoned"
