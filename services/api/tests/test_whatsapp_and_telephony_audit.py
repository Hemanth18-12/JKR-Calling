"""Audit regression tests for WhatsApp delivery status lifecycle, Twilio error codes, and Inworld circuit tracking."""
from __future__ import annotations

from datetime import UTC, datetime
import types
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from jkr_db.tools_engine import _dispatch_twilio_message

from app.live_providers.streaming_tts import TTSFailureClass, TTSStreamFailed
from app.live_providers.tts_recovery import reset_tts_circuits, tts_circuit_status
from app.modules.live_call.transport.tts_bridge import TTSStreamingSession
from app.modules.operations import whatsapp as wa_ops


@pytest.mark.asyncio
async def test_twilio_whatsapp_accept_201_maps_to_submitted_not_delivered(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", datetime.now(UTC).isoformat())
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+918019101606")

    req = httpx.Request("POST", "https://api.twilio.com/2010-04-01/Accounts/ACtest/Messages.json")
    resp = httpx.Response(201, json={"sid": "SM123", "status": "queued"}, request=req)

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return resp

    with patch("jkr_db.tools_engine.httpx.AsyncClient", return_value=_FakeClient()):
        status, sid, err = await _dispatch_twilio_message(
            channel="whatsapp",
            to_e164="+918019101606",
            body="Appointment confirmed",
            simulate=False,
        )
    assert status == "submitted"
    assert sid == "SM123"
    assert err is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("error_code", "expected_fragment"),
    [
        (63007, "not configured or active"),
        (63015, "sandbox"),
        (63016, "template"),
    ],
)
async def test_twilio_whatsapp_error_codes_surface_actionable_messages(monkeypatch, error_code, expected_fragment):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "ACtest")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "tok")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", datetime.now(UTC).isoformat())
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+918019101606")

    req = httpx.Request("POST", "https://api.twilio.com/2010-04-01/Accounts/ACtest/Messages.json")
    resp = httpx.Response(400, json={"code": error_code, "message": "failed"}, request=req)

    class _FakeClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            return resp

    with patch("jkr_db.tools_engine.httpx.AsyncClient", return_value=_FakeClient()):
        status, sid, err = await _dispatch_twilio_message(
            channel="whatsapp",
            to_e164="+918019101606",
            body="Appointment confirmed",
            simulate=False,
        )
    assert status == "failed"
    assert sid is None
    assert expected_fragment in (err or "").lower()


@pytest.mark.asyncio
async def test_duplicate_whatsapp_callback_does_not_regress_delivered():
    ws_id = uuid.uuid4()
    task_id = uuid.uuid4()
    task = types.SimpleNamespace(
        payload={"delivery_status": "delivered", "provider_message_id": "SM123"},
        status="sent",
        contact_id=uuid.uuid4(),
    )
    fake_db = MagicMock()
    fake_db.scalar = AsyncMock(return_value=task)

    class _FakeCtx:
        async def __aenter__(self):
            return fake_db

        async def __aexit__(self, *args):
            return False

    with patch.object(wa_ops, "workspace_scoped_session", return_value=_FakeCtx()):
        await wa_ops.update_delivery(ws_id, task_id, "SM123", "sent")

    assert task.payload["delivery_status"] == "delivered"
    assert fake_db.scalar.await_count == 1


@pytest.mark.asyncio
async def test_tts_bridge_maps_inworld_stream_failure_to_inworld_circuit():
    reset_tts_circuits()

    class _FakeInworldStreamingTTS:
        async def events(self):
            yield TTSStreamFailed(
                response_id="resp_1",
                failure_class=TTSFailureClass.PAYMENT_REQUIRED,
                message="402 quota exhausted",
            )

    media_session = MagicMock()
    media_session.call_session_id = uuid.uuid4()
    session = TTSStreamingSession(provider=_FakeInworldStreamingTTS(), media_session=media_session)
    await session._run_consumer()
    status = tts_circuit_status()
    assert status["inworld_tts"]["state"] == "open"
    assert status["inworld_tts"]["last_http_status"] == 402
    reset_tts_circuits()
