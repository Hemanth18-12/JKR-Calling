"""Purely mocked recording callback dispatch and recording fetch regressions."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json

import httpx
import pytest
from fastapi import HTTPException

from app.config import Settings
from app.live_providers import twilio_telephony
from app.modules.live_call import record_turns, service

ACCOUNT = "AC" + "a" * 32
RECORD = "RE" + "b" * 32
RECORD_URL = f"https://api.twilio.com/2010-04-01/Accounts/{ACCOUNT}/Recordings/{RECORD}"
TOKEN = "c" * 32
SETTINGS = Settings(public_webhook_base_url="https://voice.example.test", twilio_auth_token="fake-token")
FORM = {"CallSid": "CA" + "d" * 32, "RecordingUrl": RECORD_URL, "RecordingSid": RECORD}


def signature(url: str, form: dict[str, str]) -> str:
    data = url + "".join(k + form[k] for k in sorted(form.keys()))
    return base64.b64encode(hmac.new(b"fake-token", data.encode(), hashlib.sha1).digest()).decode()


class FakeRedis:
    def __init__(self):
        self.data = {service._redis_key(TOKEN): json.dumps({"next_sequence_index": 1})}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, *, ex=None, nx=False, xx=False):
        if nx and key in self.data:
            return None
        if xx and key not in self.data:
            return None
        self.data[key] = value
        return True


def record_sig(form=FORM, *, grace=False):
    return signature(service._webhook_urls(SETTINGS, TOKEN)[3 if grace else 2], form)


async def dispatch(redis, form=FORM, *, grace=False):
    return await record_turns.dispatch_recording_turn(
        token=TOKEN, form=form, signature=record_sig(form, grace=grace),
        settings=SETTINGS, redis=redis, grace=grace,
    )


async def poll(redis, *, authenticated=True):
    turn_id = record_turns._turn_id(FORM, {}, grace=False)
    url = record_turns._reply_url(SETTINGS, TOKEN, turn_id)
    form = {"CallSid": FORM["CallSid"]}
    return await record_turns.poll_recording_turn(
        token=TOKEN, turn_id=turn_id, form=form,
        signature=signature(url, form) if authenticated else "invalid",
        settings=SETTINGS, redis=redis,
    )


async def test_slow_callback_redirects_then_returns_real_reply_once(monkeypatch):
    redis = FakeRedis()
    gate = asyncio.Event()
    calls = []

    async def slow_handler(**kwargs):
        calls.append(kwargs)
        await gate.wait()
        return "<Response><Say>Reply</Say></Response>"

    monkeypatch.setattr(service, "handle_recording_webhook", slow_handler)
    monkeypatch.setattr(record_turns, "FAST_RESPONSE_SECONDS", 0.001)
    first = await dispatch(redis)
    assert "<Pause" in first and "/webhooks/twilio/reply/" in first
    second = await dispatch(redis)  # Twilio retries while job still running
    assert second == first
    assert await poll(redis) == first
    assert len(calls) == 1
    with pytest.raises(HTTPException) as exc:
        await poll(redis, authenticated=False)
    assert exc.value.status_code == 403
    gate.set()
    await asyncio.gather(*record_turns._pending_tasks)
    assert await poll(redis) == "<Response><Say>Reply</Say></Response>"
    assert await dispatch(redis) == "<Response><Say>Reply</Say></Response>"
    assert len(calls) == 1


async def test_fast_grace_callback_returns_reply_without_redirect(monkeypatch):
    redis = FakeRedis()
    async def handler(**kwargs):
        return "<Response><Hangup/></Response>"
    monkeypatch.setattr(service, "handle_closing_grace_webhook", handler)
    assert await dispatch(redis, grace=True) == "<Response><Hangup/></Response>"


async def test_bad_signature_and_hangup_never_dispatch(monkeypatch):
    redis = FakeRedis()
    async def unexpected(**kwargs):
        pytest.fail("Unauthorized/hangup should not go to paid providers")
    monkeypatch.setattr(service, "handle_recording_webhook", unexpected)
    with pytest.raises(HTTPException):
        await record_turns.dispatch_recording_turn(
            token=TOKEN, form=FORM, signature="bad", settings=SETTINGS, redis=redis,
        )
    assert "<Hangup/>" in await dispatch(redis, {**FORM, "Digits": "hangup"})


async def test_timeout_marks_failure_without_another_provider_call(monkeypatch):
    redis = FakeRedis()
    async def stalled(**kwargs):
        await asyncio.Event().wait()
    monkeypatch.setattr(service, "handle_recording_webhook", stalled)
    monkeypatch.setattr(record_turns, "TURN_DEADLINE_SECONDS", 0.001)
    result = await dispatch(redis)
    assert "<Hangup/>" in result and "technical issue" in result
    assert json.loads(redis.data[service._redis_key(TOKEN)])["audio_failure_seen"] is True


async def test_poll_expires_if_worker_disappeared(monkeypatch):
    redis = FakeRedis()
    turn_id = record_turns._turn_id(FORM, {}, grace=False)
    redis.data[record_turns._job_key(TOKEN, turn_id)] = json.dumps({"deadline": 1})
    response = await poll(redis)
    assert "<Hangup/>" in response
    assert json.loads(redis.data[service._redis_key(TOKEN)])["audio_failure_seen"]


def test_record_gives_caller_time_to_start_and_uses_explicit_dtmf_terminator():
    assert service.RECORD_SILENCE_TIMEOUT_SECONDS >= 4
    assert 'finishOnKey="#"' in service._twiml_speak_and_record("say", "hello", action_url="https://voice.example.test/record")


@pytest.mark.parametrize("url", [
    "http://api.twilio.com/2010-04-01/Accounts/" + ACCOUNT + "/Recordings/" + RECORD,
    RECORD_URL.replace("api.twilio.com", "evil.example"),
    RECORD_URL.replace(ACCOUNT, "AC" + "e" * 32),
    RECORD_URL + "?auth=bad",
    RECORD_URL.replace("api.twilio.com", "api.twilio.com.evil.example"),
])
def test_reject_untrusted_recording_url(url):
    with pytest.raises(ValueError):
        twilio_telephony._recording_audio_url(account_sid=ACCOUNT, recording_url=url)


async def test_recording_waits_for_publication_instead_of_giving_up_after_first_404(monkeypatch):
    events = []
    async def fake_sleep(_seconds):
        pass

    def fake_response(request):
        events.append(request)
        return httpx.Response(404 if len(events) < 5 else 200, content=b"" if len(events) < 5 else b"RIFF fake WAV")

    original = httpx.AsyncClient
    monkeypatch.setattr(twilio_telephony.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(fake_response), **kwargs))
    monkeypatch.setattr(twilio_telephony.asyncio, "sleep", fake_sleep)
    content = await twilio_telephony.fetch_recording(account_sid=ACCOUNT, auth_token="test-secret", recording_url=RECORD_URL)
    assert content == b"RIFF fake WAV"
    assert len(events) == 5
    assert str(events[0].url) == RECORD_URL + ".wav"


async def test_auth_error_is_not_retried(monkeypatch):
    events = []
    def fake_response(request):
        events.append(request)
        return httpx.Response(401)
    original = httpx.AsyncClient
    monkeypatch.setattr(twilio_telephony.httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(fake_response), **kwargs))
    with pytest.raises(httpx.HTTPStatusError):
        await twilio_telephony.fetch_recording(account_sid=ACCOUNT, auth_token="test-secret", recording_url=RECORD_URL)
    assert len(events) == 1


async def test_completed_connection_without_customer_turn_is_not_completed_conversation(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    import uuid
    import sys

    workspace_id, call_id = uuid.uuid4(), uuid.uuid4()
    session = SimpleNamespace(
        status="in_progress", answered_at=datetime.now(UTC),
        state={}, duration_seconds=None,
    )
    greeting = SimpleNamespace(speaker="agent", text="Hello")
    class Result:
        def __init__(self, value):
            self.value = value
        def scalar_one_or_none(self):
            return self.value
        def scalars(self):
            return self
        def all(self):
            return self.value
    class DB:
        def __init__(self):
            self.results = iter((session, [greeting], None, None, None))
        async def execute(self, _query):
            return Result(next(self.results))
        def add(self, _obj):
            pass
        async def flush(self):
            pass
    async def pipeline(*args, **kwargs):
        pass
    monkeypatch.setitem(sys.modules, "jkr_db.pipeline", SimpleNamespace(run_post_call_pipeline=pipeline))
    await service._finalize_call(
        DB(), workspace_id=workspace_id, call_session_id=call_id,
        call_status="completed", end_reason="completed", had_exchange=True,
        settings=SETTINGS, provider_duration=20,
    )
    assert session.status == "abandoned"
    assert session.end_reason == "customer_hangup"
    assert session.duration_seconds == 0


async def test_provider_terminal_marker_prevents_processing(monkeypatch):
    redis = FakeRedis()
    redis.data[service._ended_redis_key(TOKEN)] = "1"
    async def unexpected(**kwargs):
        pytest.fail("Ended call should not run paid providers")
    monkeypatch.setattr(service, "handle_recording_webhook", unexpected)
    assert "<Hangup/>" in await dispatch(redis)
    assert await service._call_has_ended(redis, TOKEN)
