"""Offline regressions for production telephony & streaming audio stability
under Render's active configuration:
media_stream + sarvam + streaming STT/TTS + hybrid + barge_in + greeting_cache + short_turns.

Strictly zero real network calls, phone calls, or paid provider usage.
"""
from __future__ import annotations

import asyncio
import base64
import json
import uuid
from unittest.mock import AsyncMock, Mock

import pytest

from app import voice_worker_supervisor
from app.config import Settings
from app.live_providers.cartesia_streaming_tts import CartesiaStreamingTTS
from app.live_providers.sarvam_streaming_stt import _parse_event as parse_stt_event
from app.live_providers.sarvam_streaming_tts import SarvamStreamingTTS
from app.live_providers.streaming_tts import (
    StreamingTTSConfig,
    TTSAudioChunk,
    TTSCallContext,
    TTSCapabilities,
    TTSFailureClass,
    TTSGenerationCompleted,
    TTSStreamFailed,
)
from app.modules.live_call.transport import streaming_bridge, twilio_media_stream
from app.modules.live_call.transport.base import (
    MediaSessionStatus,
    OutboundAudioChunk,
    PlaybackState,
)
from app.modules.live_call.transport.coordinator import (
    PlaybackUnitState,
    RealtimePipelineCoordinator,
)
from app.modules.live_call.transport.session import RealtimeMediaSession
from app.modules.live_call.transport.tts_bridge import TTSStreamingSession
from app.modules.live_call.turns import policies as turn_policies
from app.modules.live_call.turns.manager import TurnManager
from app.modules.live_call.turns.signals import TurnSignal, TurnSignalType
from app.modules.live_call.turns.state import TurnDecision
from jkr_conversation.streaming_response import SpeakableChunk


def _render_settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        app_env="production",
        twilio_voice_transport="media_stream",
        tts_provider="sarvam",
        stt_mode="streaming",
        tts_mode="streaming",
        turn_detection_mode="hybrid",
        barge_in_enabled=True,
        voice_greeting_cache_enabled=True,
        voice_short_turns_enabled=True,
        sarvam_api_key="synthetic-sarvam-key",
        sarvam_tts_api_key="synthetic-sarvam-tts-key",
        public_webhook_base_url="https://jkr-api.onrender.com",
    )
    base.update(overrides)
    return Settings(**base)


class _FakeWS:
    def __init__(self, incoming: list[str] | None = None):
        self.sent_messages: list[str] = []
        self.sent_json: list[dict] = []
        self._incoming = asyncio.Queue()
        for item in incoming or []:
            self._incoming.put_nowait(item)
        self.closed = False

    async def send(self, msg: str) -> None:
        if self.closed:
            raise RuntimeError("closed")
        self.sent_messages.append(msg)

    async def send_json(self, payload: dict) -> None:
        self.sent_json.append(payload)

    async def close(self) -> None:
        self.closed = True

    def __aiter__(self):
        return self

    async def __anext__(self) -> str:
        item = await self._incoming.get()
        if item is None:
            raise StopAsyncIteration
        return item


# --- Sarvam streaming TTS robustness -----------------------------------------


async def test_sarvam_tts_error_unblocks_drain_and_coerces_string_code(monkeypatch):
    fake_ws = _FakeWS([
        json.dumps({"type": "error", "data": {"message": "bad request", "code": "400"}}),
    ])
    import app.live_providers.sarvam_streaming_tts as mod

    async def fake_connect(url, **kwargs):
        assert kwargs["ping_interval"] == 15.0
        assert kwargs["ping_timeout"] == 20.0
        return fake_ws

    monkeypatch.setattr(mod.websockets, "connect", fake_connect)
    tts = SarvamStreamingTTS(api_key="  secret-key  ")
    await tts.connect(
        config=StreamingTTSConfig(target_language_code="te-IN", voice_id="  Kavitha  "),
        context=TTSCallContext(call_session_id="c1", workspace_id="w1"),
    )
    cfg = json.loads(fake_ws.sent_messages[0])
    assert cfg["data"]["speaker"] == "kavitha"

    await tts.send_text(text="Hello there.", response_id="r1", chunk_index=0)
    stream = tts.events()
    event = await anext(stream)
    assert isinstance(event, TTSStreamFailed)
    assert event.failure_class == TTSFailureClass.INVALID_REQUEST

    # Must not hang/timeout on the next turn after an error event.
    await asyncio.wait_for(tts.send_text(text="Next reply.", response_id="r2", chunk_index=0), timeout=0.5)
    assert json.loads(fake_ws.sent_messages[-1])["data"]["text"] == "Next reply."
    await tts.close()


async def test_sarvam_tts_skips_empty_text_and_cancelled_response_after_wait(monkeypatch):
    fake_ws = _FakeWS()
    import app.live_providers.sarvam_streaming_tts as mod

    async def fake_connect(url, **kwargs):
        return fake_ws

    monkeypatch.setattr(mod.websockets, "connect", fake_connect)
    tts = SarvamStreamingTTS(api_key="k")
    await tts.connect(
        config=StreamingTTSConfig(target_language_code="en-IN"),
        context=TTSCallContext(call_session_id="c1", workspace_id="w1"),
    )
    await tts.send_text(text="...", response_id="r_empty", chunk_index=0)
    assert len(fake_ws.sent_messages) == 1  # config only; no empty text sent
    assert tts._drained.is_set()  # noqa: SLF001

    await tts.send_text(text="First reply.", response_id="r1", chunk_index=0)
    await tts.cancel("r1")
    drain = asyncio.create_task(anext(tts.events()))
    queued = asyncio.create_task(tts.send_text(text="Should not send.", response_id="r2", chunk_index=0))
    await asyncio.sleep(0)
    await tts.cancel("r2")
    fake_ws._incoming.put_nowait(json.dumps({"type": "event", "data": {"event_type": "final"}}))
    await asyncio.wait_for(drain, timeout=0.5)
    await asyncio.wait_for(queued, timeout=0.5)
    sent_texts = [json.loads(m)["data"]["text"] for m in fake_ws.sent_messages if json.loads(m)["type"] == "text"]
    assert sent_texts == ["First reply."]
    await tts.close()


async def test_sarvam_tts_ignores_empty_audio_payload_and_survives_dead_cancel_ws(monkeypatch):
    fake_ws = _FakeWS([
        json.dumps({"type": "audio", "data": {"content_type": "audio/mulaw", "audio": ""}}),
        json.dumps({"type": "event", "data": {"event_type": "final"}}),
    ])
    import app.live_providers.sarvam_streaming_tts as mod

    async def fake_connect(url, **kwargs):
        return fake_ws

    monkeypatch.setattr(mod.websockets, "connect", fake_connect)
    tts = SarvamStreamingTTS(api_key="k")
    await tts.connect(
        config=StreamingTTSConfig(target_language_code="en-IN"),
        context=TTSCallContext(call_session_id="c1", workspace_id="w1"),
    )
    await tts.send_text(text="Hello.", response_id="r1", chunk_index=0)
    events = []
    stream = tts.events()
    events.append(await anext(stream))
    assert len(events) == 1 and isinstance(events[0], TTSGenerationCompleted)

    await tts.send_text(text="Second.", response_id="r2", chunk_index=0)
    fake_ws.closed = True
    await tts.cancel("r2")  # must not raise on closed WS
    assert tts._drained.is_set()  # noqa: SLF001


# --- Sarvam streaming STT error coercion -------------------------------------


def test_sarvam_stt_error_coerces_string_status_code():
    event = parse_stt_event({
        "event": "error", "code": "bad_param", "is_fatal": True, "message": "oops", "status_code": "403",
    })
    assert event is not None and event.status_code == 403 and event.is_fatal is True


# --- Cartesia streaming TTS error precedence & speed clamp -------------------


async def test_cartesia_error_with_data_dict_and_speed_clamping(monkeypatch):
    fake_ws = _FakeWS([
        json.dumps({"type": "error", "context_id": "r1", "code": "429", "message": "rate limited", "data": {"detail": "slow down"}}),
        None,
    ])

    async def fake_connect(url, **kwargs):
        return fake_ws

    monkeypatch.setattr("websockets.connect", fake_connect)
    tts = CartesiaStreamingTTS(api_key="  ck  ")
    await tts.connect(
        config=StreamingTTSConfig(target_language_code="en-IN", pace=2.0),
        context=TTSCallContext(call_session_id="c1", workspace_id="w1"),
    )
    await tts.send_text(text="Hello.", response_id="r1", chunk_index=0)
    sent = json.loads(fake_ws.sent_messages[0])
    assert sent["generation_config"]["speed"] == 1.5
    events = [e async for e in tts.events()]
    assert len(events) == 1
    assert isinstance(events[0], TTSStreamFailed)
    assert events[0].failure_class == TTSFailureClass.RATE_LIMIT


# --- Coordinator early mark acknowledgment & consumer_alive fast-fail --------


async def test_coordinator_records_mark_ack_arriving_mid_stream_before_complete_generation():
    class _StreamingProvider:
        def __init__(self):
            self._q: asyncio.Queue = asyncio.Queue()

        @property
        def capabilities(self):
            return TTSCapabilities(True, True, True, True, False, True, True, True)

        async def connect(self, *, config, context):
            pass

        async def send_text(self, *, text, response_id, chunk_index):
            await self._q.put(TTSAudioChunk(
                response_id=response_id, audio_chunk_index=0, data=b"\xff" * 800,
                content_type="audio/mulaw", codec="mulaw", sample_rate=8000,
            ))

        async def flush(self, *, response_id):
            await self._q.put(TTSGenerationCompleted(response_id=response_id))

        async def cancel(self, response_id):
            pass

        async def close(self):
            pass

        async def events(self):
            while True:
                yield await self._q.get()

    media_session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    media_session.twilio_stream_sid = "MZ1"
    tts_session = TTSStreamingSession(provider=_StreamingProvider(), media_session=media_session)
    await tts_session.start(config=StreamingTTSConfig(target_language_code="en-IN"), context=TTSCallContext(call_session_id="c", workspace_id="w"))
    coordinator = RealtimePipelineCoordinator(call_session_id=media_session.call_session_id, media_session=media_session)
    coordinator.attach_tts_session(tts_session)

    ctx = await coordinator.begin_response(turn_id="t1")
    await coordinator.submit_speakable_chunk(
        ctx.response_id,
        SpeakableChunk(response_id=ctx.response_id, generation_id=ctx.generation_id, chunk_index=0, text="Hello.", is_final=False, created_at=0.0),
    )
    queued = await asyncio.wait_for(media_session.dequeue_outbound_audio(), timeout=0.5)
    media_session.record_mark_sent(queued.mark_name)
    # Mark ack arrives BEFORE complete_generation() runs.
    media_session.record_mark_acknowledged(queued.mark_name)

    await coordinator.complete_generation(ctx.response_id)
    assert len(ctx.playback_units) == 1
    assert ctx.playback_units[0].state == PlaybackUnitState.ACKNOWLEDGED
    assert ctx.audio_ms_sent == 100
    assert ctx.audio_ms_acknowledged == 100
    # Response is no longer treated as audibly active once all chunks acked.
    assert streaming_bridge._agent_active_response(media_session) is None  # noqa: SLF001
    await tts_session.close()


async def test_tts_session_fails_fast_when_consumer_task_died():
    class _DieOnActiveProvider:
        def __init__(self):
            self._q: asyncio.Queue = asyncio.Queue()

        @property
        def capabilities(self):
            return TTSCapabilities(True, True, True, True, False, True, True, True)

        async def connect(self, *, config, context):
            pass

        async def send_text(self, *, text, response_id, chunk_index):
            await self._q.put(None)

        async def flush(self, *, response_id):
            pass

        async def cancel(self, response_id):
            pass

        async def close(self):
            pass

        async def events(self):
            item = await self._q.get()
            if item is None:
                return
            yield item

    media_session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    tts_session = TTSStreamingSession(provider=_DieOnActiveProvider(), media_session=media_session)
    await tts_session.start(config=StreamingTTSConfig(target_language_code="en-IN"), context=TTSCallContext(call_session_id="c", workspace_id="w"))
    h1 = tts_session.begin_response("r1")
    await h1.send_chunk("Hi.")
    o1 = await asyncio.wait_for(h1.finish(), timeout=0.5)
    assert o1.failed is True
    assert tts_session.is_alive is False

    h2 = tts_session.begin_response("r2")
    await h2.send_chunk("Second.")
    o2 = await asyncio.wait_for(h2.finish(), timeout=0.2)
    assert o2.failed is True and o2.failure_message == "consumer_not_running"
    await tts_session.close()


# --- Session mark state, clear lock & epoch-aware drain ----------------------


async def test_session_playback_stays_playing_until_all_marks_acknowledged():
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    session.record_mark_sent("m1")
    session.record_mark_sent("m2")
    session.record_mark_acknowledged("m1")
    assert session.playback_state == PlaybackState.PLAYING
    session.record_mark_acknowledged("m2")
    assert session.playback_state == PlaybackState.IDLE


async def test_clear_agent_audio_preserves_new_epoch_chunks_and_drops_legacy():
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    session.twilio_stream_sid = "MZ1"
    coordinator = RealtimePipelineCoordinator(call_session_id=session.call_session_id, media_session=session)
    session.pipeline_coordinator = coordinator
    ctx = await coordinator.begin_response(turn_id="t1")
    ws = _FakeWS()
    await session.enqueue_outbound_audio(OutboundAudioChunk(
        response_sequence_id="legacy", chunk_index=0, data=b"\xff", sample_rate=8000, mark_name="m_old",
    ))
    await session.enqueue_outbound_audio(OutboundAudioChunk(
        response_sequence_id=ctx.response_id, chunk_index=0, data=b"\xfe", sample_rate=8000,
        mark_name="m_new", identity=ctx.identity, playback_epoch=coordinator.playback_epoch + 1,
    ))
    await twilio_media_stream.clear_agent_audio(ws, session)
    assert ws.sent_json == [{"event": "clear", "streamSid": "MZ1"}]
    assert session.playback_state == PlaybackState.IDLE
    assert session.outbound_queue.qsize() == 1
    kept = session.outbound_queue.get_nowait()
    assert kept.mark_name == "m_new"


async def test_send_loop_skips_empty_and_invalid_sample_rate_chunks():
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    session.twilio_stream_sid = "MZ1"
    ws = _FakeWS()
    await session.enqueue_outbound_audio(OutboundAudioChunk(
        response_sequence_id="r1", chunk_index=0, data=b"", sample_rate=8000, audio_is_mulaw_8k=True,
    ))
    await session.enqueue_outbound_audio(OutboundAudioChunk(
        response_sequence_id="r1", chunk_index=1, data=b"\x00\x00", sample_rate=0, audio_is_mulaw_8k=False,
    ))
    await session.enqueue_outbound_audio(OutboundAudioChunk(
        response_sequence_id="r1", chunk_index=2, data=b"\xff\xfe", sample_rate=8000, mark_name="m_ok", audio_is_mulaw_8k=True,
    ))
    task = asyncio.create_task(twilio_media_stream._send_loop(ws, session, _render_settings()))  # noqa: SLF001
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    media_msgs = [m for m in ws.sent_json if m["event"] == "media"]
    assert len(media_msgs) == 1
    assert base64.b64decode(media_msgs[0]["media"]["payload"]) == b"\xff\xfe"


# --- Stale barge-in candidate & expecting_confirmation -----------------------


def test_stale_noise_burst_resets_interruption_candidate_timer():
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    session.cached_greeting_mark = "m_greet"
    turn_state = streaming_bridge._TurnTrackingState()  # noqa: SLF001
    settings = _render_settings()

    # Brief noise burst at t=1.0 then ends at t=1.4 (no transcript).
    streaming_bridge._update_interruption_candidate(  # noqa: SLF001
        turn_state, session=session, settings=settings, redis_state={}, language_code="te-en-IN",
        now=1.0, local_vad_speech=True,
    )
    streaming_bridge._update_interruption_candidate(  # noqa: SLF001
        turn_state, session=session, settings=settings, redis_state={}, language_code="te-en-IN",
        now=1.4, local_vad_speech=False,
    )
    assert turn_state.pending_interruption is None

    # Unrelated brief pop 3 seconds later must NOT immediately escalate!
    streaming_bridge._update_interruption_candidate(  # noqa: SLF001
        turn_state, session=session, settings=settings, redis_state={}, language_code="te-en-IN",
        now=4.4, local_vad_speech=True,
    )
    assert turn_state.pending_interruption is None
    assert turn_state.interruption_candidate is not None
    assert turn_state.interruption_candidate.started_at == 4.4


def test_expecting_confirmation_sync_allows_short_yes_no_commit():
    policy = turn_policies.get_policy(mode="hybrid", profile="balanced", language_code="en-IN")
    manager = TurnManager(call_session_id=uuid.uuid4(), language_code="en-IN", policy=policy)
    streaming_bridge._sync_expecting_confirmation(manager, {"awaiting_yes_no": True})  # noqa: SLF001
    assert manager.on_signal(TurnSignal(type=TurnSignalType.STT_FINAL, timestamp=1.0, text="yes", utterance_idx=0)) == TurnDecision.MAYBE_END
    assert manager.on_timer_tick(now=1.35) == TurnDecision.COMMIT_TURN


# --- Permanent STT handshake error skips retries -----------------------------


async def test_stt_permanent_http_403_falls_back_without_retrying(monkeypatch):
    attempts = 0

    class _Reject403:
        def __init__(self, *, api_key, config):
            pass

        async def connect(self):
            nonlocal attempts
            attempts += 1
            err = RuntimeError("rejected")
            err.response = type("Resp", (), {"status_code": 403})()
            raise err

    events = []

    async def fake_persist(**kwargs):
        events.append(kwargs)

    monkeypatch.setattr(streaming_bridge, "SarvamStreamingSTT", _Reject403)
    monkeypatch.setattr(streaming_bridge, "_persist_stt_lifecycle_event", fake_persist)
    session = RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")
    session.transition_to(MediaSessionStatus.CONNECTING)
    session.transition_to(MediaSessionStatus.CONNECTED)
    session.transition_to(MediaSessionStatus.STREAMING)

    fell_back = await streaming_bridge.run_streaming_turn_loop(
        session, workspace_id=uuid.uuid4(), call_session_id=uuid.uuid4(), agent_id=None,
        redis_state={}, settings=_render_settings(stt_stream_failure_policy="batch_next_turn"),
        redis=None, redis_state_token="tok", language_code="te-IN", tts_speaker=None,
    )
    assert fell_back is True
    assert attempts == 1
    assert events[-1]["payload"]["reason"] == "connect_rejected_403"


# --- Config URL normalization & supervisor production guard ------------------


def test_config_strips_outer_quotes_and_trailing_slashes(monkeypatch):
    monkeypatch.delenv("RENDER_EXTERNAL_URL", raising=False)
    monkeypatch.delenv("RENDER_EXTERNAL_HOSTNAME", raising=False)
    s = _render_settings(public_webhook_base_url='  "https://jkr-api.onrender.com/"  ')
    assert s.effective_public_webhook_base_url == "https://jkr-api.onrender.com"
    assert s.effective_media_stream_ws_base_url == "wss://jkr-api.onrender.com"


async def test_voice_worker_supervisor_skips_auto_spawn_in_production(monkeypatch):
    popen_mock = Mock(side_effect=AssertionError("must not spawn"))
    monkeypatch.setattr(voice_worker_supervisor, "check_voice_worker_healthy", AsyncMock(return_value=False))
    monkeypatch.setattr(voice_worker_supervisor.subprocess, "Popen", popen_mock)
    assert await voice_worker_supervisor.ensure_voice_worker_running(_render_settings()) is False
    popen_mock.assert_not_called()


async def test_inbound_settle_maps_status_and_forwards_provider_duration(monkeypatch):
    from contextlib import asynccontextmanager
    from app.modules.live_call import inbound, service

    call = type("Call", (), {"id": uuid.uuid4(), "language": "te-IN", "state": {"inbound_call": True}})()
    db = type("DB", (), {"scalar": AsyncMock(return_value=call)})()

    @asynccontextmanager
    async def fake_scope(_ws):
        yield db

    finalize = AsyncMock()
    monkeypatch.setattr(inbound, "workspace_scoped_session", fake_scope)
    monkeypatch.setattr(service, "_finalize_call", finalize)
    route = inbound.InboundRoute(
        workspace_id=uuid.uuid4(), agent_id=uuid.uuid4(), number="+12025550127", hours={0: ["09:00-14:00"]},
    )
    monkeypatch.setattr(inbound, "_authenticate", lambda *a, **kw: route)

    await inbound.settle(
        settings=_render_settings(),
        form={"CallSid": "CA" + "a" * 32, "CallStatus": "completed", "CallDuration": "42"},
        signature="ok",
    )
    assert finalize.await_args.kwargs["call_status"] == "completed"
    assert finalize.await_args.kwargs["provider_duration"] == 42

    await inbound.settle(
        settings=_render_settings(),
        form={"CallSid": "CA" + "a" * 32, "CallStatus": "no-answer"},
        signature="ok",
    )
    assert finalize.await_args.kwargs["call_status"] == "no_answer"
    assert finalize.await_args.kwargs["end_reason"] == "timeout"
    assert finalize.await_args.kwargs["provider_duration"] is None


async def test_service_handle_voice_webhook_avoids_double_slash_in_ws_url(monkeypatch):
    from app.live_providers import twilio_telephony
    from app.modules.live_call import service

    ws_id = uuid.uuid4()
    cs_id = uuid.uuid4()
    redis_state = {"workspace_id": str(ws_id), "call_session_id": str(cs_id), "language_code": "te-IN"}
    redis = type("Redis", (), {"get": AsyncMock(return_value=json.dumps(redis_state)), "set": AsyncMock()})()
    monkeypatch.setattr(service, "validate_twilio_signature", lambda **kw: True)
    twiml = await service.handle_voice_webhook(
        token="tok123",
        form={"CallSid": "CA" + "b" * 32},
        signature="sig",
        settings=_render_settings(public_webhook_base_url="https://jkr-api.onrender.com/", session_secret="x" * 40),
        redis=redis,
    )
    assert "wss://jkr-api.onrender.com/api/v1/live-call/ws/twilio/media/" in twiml
    assert "//api/v1" not in twiml
    _ = twilio_telephony
