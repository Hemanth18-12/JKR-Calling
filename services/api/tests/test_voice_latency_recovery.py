"""Isolated, no-network regressions for call-side speech latency and failures."""
from __future__ import annotations

import asyncio
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app.config import Settings
from app.live_providers import sarvam_stt
from app.live_providers.speech_deadline import SpeechDeadline
from app.live_providers.speech_diagnostics import pcm_to_wav
from app.live_providers.tts_recovery import try_speech_routes
from app.modules.live_call.transport.base import MediaSessionStatus
from app.modules.live_call.transport.session import RealtimeMediaSession
from app.modules.live_call.transport import transitional_bridge as bridge
from app.modules.live_call.transport.twilio_media_stream import _media_tasks_failed
from app.modules.live_call.transport.tts_bridge import TTSTurnOutcome


async def test_slow_preferred_tts_cancels_and_recovers_without_parallel_billing():
    calls = []
    async def slow():
        calls.append("primary")
        try:
            await asyncio.sleep(60)
        finally:
            calls.append("primary_cancelled")
    async def alternate():
        calls.append("fallback")
        return b"audio"
    assert await try_speech_routes(
        [("primary", slow), ("fallback", alternate)],
        deadline=SpeechDeadline(total_seconds=0.5, primary_seconds=0.02),
    ) == b"audio"
    assert calls == ["primary", "primary_cancelled", "fallback"]


async def test_total_budget_limits_all_slow_routes_and_never_starts_expired_route():
    calls = []
    async def slow():
        calls.append("slow")
        await asyncio.sleep(60)
    started = time.monotonic()
    with pytest.raises(RuntimeError, match="All configured"):
        await try_speech_routes(
            [("primary", slow), ("last", slow), ("never", slow)],
            deadline=SpeechDeadline(total_seconds=0.05, primary_seconds=0.03),
        )
    assert calls == ["slow", "slow"]
    assert time.monotonic() - started < 1


async def test_cancelling_call_does_not_invoke_next_provider():
    entered = asyncio.Event()
    alternate = AsyncMock(return_value=b"audio")
    async def slow():
        entered.set()
        await asyncio.sleep(60)
    task = asyncio.create_task(try_speech_routes([("primary", slow), ("fallback", alternate)]))
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    alternate.assert_not_awaited()


@pytest.mark.parametrize("language,sample", [
    ("te-IN", "నమస్కారం"), ("hi-IN", "नमस्कार"), ("en-IN", "Hello"),
])
async def test_slow_stt_recovers_in_same_language(monkeypatch, language, sample):
    requests = []
    async def handler(request):
        requests.append(request.url.host)
        if request.url.host == "api.sarvam.ai":
            await asyncio.sleep(60)
        assert language.split("-")[0].encode() in await request.aread()
        return httpx.Response(200, json={"text": sample})
    monkeypatch.setattr(sarvam_stt, "openai_speech_key", lambda: "test")
    monkeypatch.setattr(sarvam_stt, "SpeechDeadline",
                        lambda: SpeechDeadline(total_seconds=0.5, primary_seconds=0.02))
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(sarvam_stt, "get_shared_http_client", lambda: client)
        result = await sarvam_stt.SarvamSTT(api_key="test").transcribe(
            audio_bytes=pcm_to_wav(b"\x01\x00" * 100),
            language_code=language,
        )
    assert result.text == sample
    assert requests == ["api.sarvam.ai", "api.openai.com"]


def make_session() -> RealtimeMediaSession:
    return RealtimeMediaSession(call_session_id=uuid.uuid4(), workspace_id=uuid.uuid4(), twilio_call_sid="CA1")


async def test_empty_stream_completion_retries_batch_and_disables_stale_connection(monkeypatch):
    from app.modules.live_call.transport import twilio_media_stream as media
    handle = SimpleNamespace(
        send_chunk=AsyncMock(),
        finish=AsyncMock(return_value=TTSTurnOutcome(
            response_id="r", failed=False, failure_message=None, chunks_sent=0,
            bytes_sent=0, final_mark_name=None, first_audio_ms=None,
        )),
    )
    session = make_session()
    old = session.tts_streaming_session = SimpleNamespace(close=AsyncMock())
    session.pipeline_coordinator = object()
    synthesize = AsyncMock(return_value=(b"\x01\x00", 8000))
    monkeypatch.setattr(bridge, "synthesize_for_stream", synthesize)
    monkeypatch.setattr(media, "_send_pcm_reply", AsyncMock(return_value="batch-mark"))
    result = await bridge.speak_turn_reply(
        reply_text="नमस्कार।", session=session, language_code="hi-IN",
        settings=Settings(), speaker=None, response_handle=handle, callback_fired=False,
    )
    assert result.mark_name == "batch-mark" and not result.fatal_failure
    synthesize.assert_awaited_once()
    assert synthesize.await_args.kwargs["language_code"] == "hi-IN"
    old.close.assert_awaited_once()
    assert session.tts_streaming_session is None and session.pipeline_coordinator is None


async def test_batch_media_stt_error_reprompts_then_closes_without_llm_or_fabricated_customer(monkeypatch):
    from app.modules.live_call import service
    class FailingSTT:
        def __init__(self, **kwargs):
            pass
        async def transcribe(self, **kwargs):
            raise RuntimeError("provider outage")
    monkeypatch.setattr(bridge, "SarvamSTT", FailingSTT)
    process = AsyncMock()
    monkeypatch.setattr(bridge, "process_known_transcript_turn", process)
    persist = AsyncMock()
    monkeypatch.setattr(service, "_persist_turn", persist)
    monkeypatch.setattr(service, "_record_latency", AsyncMock())
    events = []
    db = SimpleNamespace(add=events.append)
    state = {"recent_turns": [], "agent_turns": 0}
    for i in range(3):
        result = await bridge.process_transitional_turn(
            db, workspace_id=uuid.uuid4(), call_session_id=uuid.uuid4(), agent_id=None,
            wav_bytes=pcm_to_wav(b"\x01\x00"*120), redis_state=state, settings=Settings(),
            language_code="te-IN",
        )
        assert result.force_close == (i == 2)
        assert not result.had_speech
        assert "క్షమించండి" in result.reply_text
    assert state["pending_end_reason"] == "audio_input_failed"
    assert state["stream_audio_failure_count"] == 3
    assert all(e.payload["status"] == "stt_failed" for e in events)
    assert all(c.kwargs["speaker"] == "agent" for c in persist.await_args_list)
    process.assert_not_awaited()


async def test_media_task_failure_is_not_silently_treated_as_normal_stop(caplog):
    async def fail():
        raise RuntimeError("private-provider-response")
    task = asyncio.create_task(fail())
    await asyncio.wait({task})
    assert _media_tasks_failed(make_session(), {task: "send"}, {task})
    assert "private-provider-response" not in caplog.text


async def test_media_normal_stop_is_not_failure_but_prior_failed_close_is():
    task = asyncio.create_task(asyncio.sleep(0))
    await task
    session = make_session()
    assert not _media_tasks_failed(session, {task: "receive"}, {task})
    assert _media_tasks_failed(session, {task: "send"}, {task})
    session.status = MediaSessionStatus.FAILED
    assert _media_tasks_failed(session, {task: "receive"}, {task})


def test_speech_circuit_cools_down_rate_limits_and_repeated_timeouts(monkeypatch):
    from app.live_providers import speech_deadline

    clock = [100.0]
    monkeypatch.setattr(speech_deadline.time, "monotonic", lambda: clock[0])
    circuit = speech_deadline.SpeechCircuit()
    for _ in range(2):
        circuit.failure(TimeoutError())
        assert circuit.available()
    circuit.failure(TimeoutError())
    assert not circuit.available()
    clock[0] += 15
    assert circuit.available()
    circuit.failure(SimpleNamespace(response=SimpleNamespace(status_code=429)))
    assert not circuit.available()
    clock[0] += 30
    assert circuit.available()
