"""Notification regression tests; no live provider, database or customer traffic."""
from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from jkr_db import appointment_notifications as notifications
from jkr_db import pipeline, tools_engine
from jkr_db.models.tools import Appointment, FollowUpTask

_SID = "HX" + "1" * 32


@pytest.fixture
def appointment():
    return Appointment(
        id=uuid.uuid4(), workspace_id=uuid.uuid4(), contact_id=uuid.uuid4(),
        call_session_id=uuid.uuid4(), status="scheduled",
        scheduled_for=datetime(2027, 1, 3, 20, 30, tzinfo=UTC),
        duration_minutes=45, location="Clinic\nReception",
    )


@pytest.fixture
def workspace(appointment):
    return SimpleNamespace(id=appointment.workspace_id, timezone="Asia/Kolkata",
                           name="Example Practice", default_language="en-IN")


@pytest.fixture
def twilio(monkeypatch):
    monkeypatch.setenv("TWILIO_ACCOUNT_SID", "fake-test-only")
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", "fake-test-only")
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "+15005550006")
    monkeypatch.setenv("TWILIO_FROM_NUMBER", "+15005550006")
    monkeypatch.delenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID", raising=False)
    monkeypatch.delenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", raising=False)
    monkeypatch.delenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE", raising=False)
    monkeypatch.delenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_HI", raising=False)
    client = AsyncMock()
    client.post = AsyncMock()
    manager = AsyncMock()
    manager.__aenter__.return_value = client
    factory = MagicMock(return_value=manager)
    monkeypatch.setattr(tools_engine.httpx, "AsyncClient", factory)
    return client.post


def _result(value):
    response = MagicMock()
    response.scalar_one_or_none.return_value = value
    return response


def _response(http_status, **body):
    return httpx.Response(http_status, json=body)


def test_template_sees_workspace_local_date_and_time(monkeypatch, appointment, workspace):
    monkeypatch.setenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", _SID)
    msg = notifications.build_appointment_confirmation(appointment, workspace)
    assert msg["content_sid"] == _SID
    assert msg["content_variables"] == {
        "1": "Example Practice", "2": "04-01-2027", "3": "02:00 AM IST",
        "4": "—", "5": str(appointment.id), "6": "Customer",
        "7": "Reply to this message to reschedule.",
    }
    assert "04-01-2027" in msg["body"] and "02:00 AM IST" in msg["body"]


@pytest.mark.parametrize("language,word", [("te-IN", "అపాయింట్"), ("hi-IN", "अपॉइंटमेंट")])
def test_configured_language_template(monkeypatch, appointment, workspace, language, word):
    family = language[:2]
    monkeypatch.setenv(f"TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_{family.upper()}", _SID)
    msg = notifications.build_appointment_confirmation(appointment, workspace, language=language)
    assert msg["template_language"] == family
    assert word in msg["body"]


def test_missing_local_template_falls_back_to_configured_english(monkeypatch, appointment, workspace):
    monkeypatch.delenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE", raising=False)
    monkeypatch.setenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", _SID)
    msg = notifications.build_appointment_confirmation(appointment, workspace, language="te-IN")
    assert msg["template_language"] == "en"
    assert msg["content_sid"] == _SID


def test_cancelled_appointment_is_not_a_confirmation(appointment, workspace):
    appointment.status = "cancelled"
    with pytest.raises(ValueError, match="not confirmed"):
        notifications.build_appointment_confirmation(appointment, workspace)


@pytest.mark.asyncio
async def test_twilio_content_template_not_body_and_pending_is_not_sent(twilio):
    twilio.return_value = _response(201, sid="SMfake", status="queued")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Saved locally",
        media_url="https://example.invalid/appointment.ics", content_sid=_SID,
        content_variables={"1": "Test", "2": "04-01-2027"}, require_template=True,
    )
    assert result == ("submitted", "SMfake", None)
    data = twilio.await_args.kwargs["data"]
    assert data["From"] == "whatsapp:+15005550006"
    assert data["To"] == "whatsapp:+919876543210"
    assert data["ContentSid"] == _SID
    assert json.loads(data["ContentVariables"]) == {"1": "Test", "2": "04-01-2027"}
    assert "Body" not in data and "MediaUrl" not in data


@pytest.mark.asyncio
async def test_no_approved_template_no_provider_traffic(twilio):
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test", require_template=True,
    )
    assert result[0] == "failed" and "approved" in result[2]
    twilio.assert_not_awaited()


@pytest.mark.asyncio
async def test_whatsapp_failure_does_not_send_sms_fallback(twilio):
    twilio.return_value = _response(400, code=63016, message="provider body must not be surfaced")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test",
    )
    assert result[0] == "failed"
    assert "approved template" in result[2]
    assert twilio.await_count == 1


@pytest.mark.asyncio
async def test_provider_claimed_success_without_sid_is_failed(twilio):
    twilio.return_value = _response(201, status="sent")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test",
    )
    assert result[0] == "failed"


@pytest.mark.asyncio
async def test_provider_undelivered_is_not_success(twilio):
    twilio.return_value = _response(201, sid="SMfake", status="undelivered")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test",
    )
    assert result[0] == "failed"


@pytest.mark.asyncio
async def test_simulation_never_contacts_twilio_even_if_credentials_configured(twilio):
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test", simulate=True,
    )
    assert result[0] == "mock_sent"
    twilio.assert_not_awaited()


@pytest.mark.asyncio
async def test_missing_credentials_are_failure_not_fake_success(monkeypatch, twilio):
    monkeypatch.delenv("TWILIO_AUTH_TOKEN")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test",
    )
    assert result[0] == "failed"
    twilio.assert_not_awaited()


@pytest.mark.asyncio
async def test_contact_opt_in_not_inferred_from_general_consent(monkeypatch, appointment, twilio):
    db = AsyncMock()
    contact = SimpleNamespace(phone_e164="+919876543210", is_suppressed=False, consent_status="granted")
    db.execute.side_effect = [_result(contact), _result(None), _result(None)]
    result = await tools_engine._run_send_message(
        db, channel="whatsapp", workspace_id=appointment.workspace_id,
        contact_id=appointment.contact_id, tool_input={"appointment_id": str(appointment.id)},
    )
    assert result["status"] == "failed" and "WhatsApp opt-in" in result["error"]
    twilio.assert_not_awaited()
    consent_stmt = str(db.execute.await_args.args[0])
    assert "revoked_at IS NULL" in consent_stmt and "expires_at" in consent_stmt
    assert "consent_events.source" in consent_stmt


@pytest.mark.asyncio
async def test_contact_suppression_checked_fresh(monkeypatch, appointment, twilio):
    db = AsyncMock()
    contact = SimpleNamespace(phone_e164="+919876543210", is_suppressed=False, consent_status="granted")
    db.execute.side_effect = [_result(contact), _result(uuid.uuid4())]
    result = await tools_engine._run_send_message(
        db, channel="whatsapp", workspace_id=appointment.workspace_id,
        contact_id=appointment.contact_id, tool_input={"appointment_id": str(appointment.id)},
    )
    assert result["status"] == "failed" and "suppression" in result["error"]
    twilio.assert_not_awaited()


@pytest.mark.asyncio
async def test_mock_call_tool_forces_simulation(monkeypatch, appointment):
    db = AsyncMock()
    db.execute.return_value = _result(SimpleNamespace(contact_id=appointment.contact_id, is_mock=True))
    send = AsyncMock(return_value={"status": "mock_sent"})
    monkeypatch.setattr(tools_engine, "_run_send_message", send)
    await tools_engine._dispatch(
        db, tool_name="send_whatsapp", workspace_id=appointment.workspace_id,
        contact_id=appointment.contact_id, call_session_id=appointment.call_session_id,
        tool_input={"body": "Test", "simulate": False},
    )
    assert send.await_args.kwargs["tool_input"]["simulate"] is True


@pytest.mark.asyncio
async def test_confirmation_uses_stable_id_and_agent_permission(monkeypatch, appointment):
    execute = AsyncMock()
    monkeypatch.setattr(tools_engine, "execute_tool", execute)
    agent = uuid.uuid4()
    db = AsyncMock()
    for _ in range(2):
        await notifications.send_appointment_confirmation(db, appointment=appointment, agent_version_id=agent)
    first, second = execute.await_args_list
    assert first.kwargs["idempotency_key"] == second.kwargs["idempotency_key"]
    assert first.kwargs["agent_version_id"] == agent
    assert first.kwargs["tool_name"] == "send_whatsapp"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,task_status", [("submitted", "pending"), ("mock_sent", "pending"), ("sent", "sent"), ("failed", "failed")])
async def test_followup_uses_real_slot_and_accurate_status(monkeypatch, appointment, workspace, status, task_status):
    db = AsyncMock()
    db.execute.side_effect = [_result(appointment), _result(workspace)]
    send = AsyncMock(return_value=SimpleNamespace(
        status="failed" if status == "failed" else "succeeded",
        output={"status": status, "provider_message_id": "SMfake"}, error=None,
    ))
    monkeypatch.setattr(pipeline, "send_appointment_confirmation", send)
    task = FollowUpTask(id=uuid.uuid4(), workspace_id=workspace.id,
                        contact_id=appointment.contact_id, call_session_id=appointment.call_session_id,
                        channel="whatsapp", status="pending", payload={})
    agent = uuid.uuid4()
    await pipeline._dispatch_follow_up(db, workspace_id=workspace.id, follow_up_task=task,
                                       category="appointment_booked", agent_version_id=agent, simulate=True)
    assert task.status == task_status
    assert task.payload["appointment_id"] == str(appointment.id)
    assert "20270103T203000Z/20270103T211500Z" in task.payload["google_calendar_url"]
    assert send.await_args.kwargs["agent_version_id"] == agent
    assert send.await_args.kwargs["simulate"] is True


@pytest.mark.asyncio
async def test_followup_missing_booked_slot_never_sends(monkeypatch, appointment):
    db = AsyncMock()
    db.execute.return_value = _result(None)
    send = AsyncMock()
    monkeypatch.setattr(pipeline, "send_appointment_confirmation", send)
    task = FollowUpTask(id=uuid.uuid4(), workspace_id=appointment.workspace_id,
                        contact_id=appointment.contact_id, call_session_id=appointment.call_session_id,
                        channel="whatsapp", status="pending", payload={})
    await pipeline._dispatch_follow_up(db, workspace_id=appointment.workspace_id,
                                       follow_up_task=task, category="appointment_booked")
    assert task.status == "failed"
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_rate_limit_retries_only_twice_and_includes_callback(twilio, monkeypatch):
    monkeypatch.setattr(tools_engine.asyncio, "sleep", AsyncMock())
    twilio.side_effect = [_response(429), _response(429), _response(201, sid="SMfake", status="delivered")]
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test", content_sid=_SID,
        callback_url="https://example.test/status",
    )
    assert result == ("delivered", "SMfake", None)
    assert twilio.await_count == 3
    assert twilio.await_args.kwargs["data"]["StatusCallback"] == "https://example.test/status"


@pytest.mark.asyncio
async def test_ambiguous_timeout_does_not_retry(twilio):
    twilio.side_effect = httpx.ReadTimeout("timeout")
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test", content_sid=_SID,
    )
    assert result[0] == "failed"
    assert twilio.await_count == 1


@pytest.mark.asyncio
async def test_invalid_destination_never_sent(twilio):
    result = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="123", body="Test", content_sid=_SID,
    )
    assert result[0] == "failed"
    twilio.assert_not_awaited()


@pytest.mark.parametrize("action", ["cancelled", "rescheduled", "reminder"])
def test_changes_never_reuse_booking_template(action, appointment, workspace, twilio, monkeypatch):
    monkeypatch.setenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", _SID)
    appointment.status = action if action != "reminder" else "scheduled"
    payload = notifications.build_appointment_confirmation(appointment, workspace, action=action)
    assert not payload["content_sid"]
    assert "is confirmed" not in payload["body"]
    monkeypatch.setenv(f"TWILIO_WHATSAPP_APPOINTMENT_{action.upper()}_CONTENT_SID_TE", _SID)
    telugu = notifications.build_appointment_confirmation(appointment, workspace, action=action, language="te-IN")
    assert telugu["template_language"] == "te" and telugu["content_sid"] == _SID
    assert not twilio.called


@pytest.mark.parametrize("lang,word", [("en", "Hello"), ("hi", "नमस्ते"), ("te", "నమస్కారం")])
def test_approved_site_only(monkeypatch, appointment, workspace, lang, word):
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", notifications.SANDBOX)
    appointment.notes = "private medical notes"
    link = "https://maps.app.goo.gl/example"
    east = {"name": "East", "address": "Example Road", "maps_url": link}
    west = {"name": "West", "address": "Other Road"}
    state = {"business_profile": {"branches": [west, east]}}
    assert not notifications.appointment_site(state, None)
    state["selected_branch"] = "East"
    assert not notifications.appointment_site(state, "West")
    site = notifications.appointment_site(state, None)
    result = notifications.build_appointment_confirmation(
        appointment, workspace, site=site, customer_name="Example", language=lang,
    )
    assert word in result["body"] and "02:00 AM IST" in result["body"]
    assert "Other Road" not in result["body"] and "private" not in result["body"]
    assert result["content_variables"]["4"] == f"East · Example Road · {link}"
    assert result["body"].count(link) == 1
    for url in ("", "https://maps.google.com.evil.test/maps/a", "https://user@google.com/maps/a"):
        east["maps_url"] = url
        assert not notifications.appointment_site(state, None).get("maps_url")
    appointment.location = "https://evil.test"
    msg = notifications.build_appointment_confirmation(appointment, workspace, language=lang)
    assert "https" not in msg["body"] and "Google Maps" not in msg["body"]


@pytest.mark.asyncio
@pytest.mark.parametrize("age,action,expected", [
    (-1, "booked", None), (1, "booked", "Body"), (24, "booked", "ContentSid"),
    (48, "cancelled", None), (73, "booked", None),
])
async def test_sandbox_window(twilio, monkeypatch, age, action, expected):
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:" + notifications.SANDBOX)
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+919876543210")
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", (datetime.now(UTC) - timedelta(hours=age)).isoformat())
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID", _SID)
    twilio.return_value = _response(201, sid="SMmock", status="queued")
    args = dict(channel="whatsapp", body="Test", require_template=True, appointment_action=action,
                content_variables={i: i for i in "1234567"})
    assert (await tools_engine._dispatch_twilio_message(to_e164="+15005550006", **args))[0] == "failed"
    twilio.assert_not_awaited()
    result = await tools_engine._dispatch_twilio_message(to_e164="+919876543210", **args)
    if expected is None:
        assert result[0] == "failed"
        twilio.assert_not_awaited()
    else:
        data = twilio.await_args.kwargs["data"]
        assert result[0] == "submitted" and expected in data
        if expected == "ContentSid":
            assert json.loads(data["ContentVariables"]) == {"1": "2", "2": "3"}
            assert "Body" not in data


@pytest.mark.asyncio
@pytest.mark.parametrize("sender,sid,recipient", [
    ("", _SID, "+919876543210"), ("bad", _SID, "+919876543210"),
    ("+15005550006", "HXwrong", "+919876543210"), ("+15005550006", _SID, ""),
])
async def test_bad_configuration_no_request(twilio, monkeypatch, sender, sid, recipient):
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", sender)
    status, _, _ = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", body="Test", to_e164=recipient, content_sid=sid, require_template=True,
    )
    assert status == "failed"
    twilio.assert_not_awaited()


@pytest.mark.asyncio
async def test_production_rejects_wrong_appointment_variable_count(twilio):
    status, _, error = await tools_engine._dispatch_twilio_message(
        channel="whatsapp", to_e164="+919876543210", body="Test", content_sid=_SID,
        content_variables={"1": "Old four-variable template"}, require_template=True, appointment_action="booked",
    )
    assert status == "failed" and "variables" in error
    twilio.assert_not_awaited()

@pytest.mark.parametrize("language", ["en-IN", "te-IN", "hi-IN", "te-en-IN", "hi-en-IN"])
def test_plain_text_confirmation_contains_committed_booking_reference(monkeypatch, appointment, workspace, language):
    monkeypatch.setenv("TWILIO_WHATSAPP_FROM", notifications.SANDBOX)
    appointment.scheduled_for = datetime(2027, 1, 3, 12, 30, tzinfo=UTC)
    link = "https://maps.app.goo.gl/example"
    site = {"name": "Test branch", "address": "Synthetic test address", "maps_url": link}
    message = notifications.build_appointment_confirmation(
        appointment, workspace, site=site, language=language,
    )
    assert message["content_sid"] == ""
    assert message["body"].count(str(appointment.id)) == 1
    assert message["content_variables"]["5"] == str(appointment.id)
    assert "03-01-2027" in message["body"]
    assert "06:00 PM IST" in message["body"]
    assert message["body"].count(link) == 1


@pytest.mark.parametrize("example", [
    "Your verified clinic address", "Actual nearby landmark", "Example phone number", "Sample business address"
])
def test_example_location_never_enters_a_confirmation(appointment, workspace, example):
    bad = {"name": "East", "address": example, "maps_url": "https://maps.app.goo.gl/test"}
    assert not notifications.appointment_site({"business_profile": {"branches": [bad]}}, None)
    with pytest.raises(ValueError, match="example"):
        notifications.build_appointment_confirmation(appointment, workspace, site=bad)
