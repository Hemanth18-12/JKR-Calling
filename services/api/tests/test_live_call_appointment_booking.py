"""Stage 2 Fix 1 — real Postgres coverage for the two pieces service.py adds
around appointment booking: resolving a real contact_id at call creation
(_get_or_create_contact) and never letting a canned success reply escape a
real tool failure (_execute_tool_calls / _tool_failure_reply). See
docs/STAGE2_REAL_CALL_FIXES.md.

Deliberately separate from test_live_call_service.py, whose own docstring
scopes it to pure helpers with no DB session — these two helpers are
genuinely DB-backed (a real Contact lookup, a real execute_tool() call
against Postgres), so they get the same seed/cleanup-against-real-Postgres
treatment as test_twilio_media_stream_integration.py.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest
import pytest_asyncio

from sqlalchemy.engine import make_url

# These tests insert/delete rows and must never inherit the application
# database or a checked-in hosted database URL. Opt in with an explicitly
# provisioned disposable local PostgreSQL instance.
test_url = os.environ.get("JKR_TEST_DATABASE_URL")
if not test_url:
    pytest.skip("Set JKR_TEST_DATABASE_URL to a disposable local PostgreSQL database", allow_module_level=True)
if make_url(test_url).host not in {"localhost", "127.0.0.1", "::1"}:
    pytest.skip("Live appointment integration tests accept only local disposable PostgreSQL", allow_module_level=True)
os.environ["DATABASE_URL"] = test_url

from app.modules.live_call import service  # noqa: E402
from jkr_conversation.schemas import ToolCallRequest  # noqa: E402


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine_per_test():
    import jkr_db.session as session_module

    session_module._engine = None
    session_module._session_factory = None
    yield
    eng = session_module._engine
    session_module._engine = None
    session_module._session_factory = None
    if eng is not None:
        await eng.dispose()


class _FakeTurnResult:
    """Duck-types the two fields _execute_tool_calls actually reads off a
    ConversationTurnResult — same "minimal fake, not the real frozen
    dataclass" approach test_live_call_service.py's own _FakeResult already
    uses for _end_reason_for."""

    def __init__(self, tool_calls_requested, state=None):
        self.tool_calls_requested = tool_calls_requested
        self.state = state if state is not None else {}


async def _seed_workspace_agent_and_call(*, with_contact: bool = True, tool_enabled: bool | None = True) -> dict:
    """tool_enabled=None means "don't seed a ToolDefinition at all" (the
    not-configured case) rather than seeding one that's disabled."""
    from jkr_db.models.agents import Agent, AgentVersion, ToolDefinition
    from jkr_db.models.calls import CallSession
    from jkr_db.models.contacts import Contact
    from jkr_db.models.tenancy import Organization, Workspace
    from jkr_db.session import get_session, workspace_scoped_session

    workspace_id = uuid.uuid4()
    async with get_session() as db:
        org = Organization(name="Appointment Booking Test Org")
        db.add(org)
        await db.flush()
        db.add(Workspace(id=workspace_id, organization_id=org.id, name="Appointment Booking Test WS", slug=f"appt-test-{workspace_id}"))
        await db.flush()

    async with workspace_scoped_session(workspace_id) as db:
        agent = Agent(workspace_id=workspace_id, name="Booking Test Agent", business_identity="Aaha Dental Care", primary_language="en-IN", status="active")
        db.add(agent)
        await db.flush()
        agent_version = AgentVersion(
            workspace_id=workspace_id, agent_id=agent.id, version_number=1, status="published",
            primary_objective="book_appointment", ai_disclosure_text="I'm an AI assistant.",
            greeting_text="Hello, can we talk?", closing_text="Thank you.",
            supported_languages=["en-IN"], published_at=datetime.now(UTC),
        )
        db.add(agent_version)
        await db.flush()
        agent.published_version_id = agent_version.id

        if tool_enabled is not None:
            db.add(
                ToolDefinition(
                    workspace_id=workspace_id, name="book_appointment", description="Book a new appointment for the contact",
                    required_permission="contacts:edit", timeout_seconds=10, confirmation_required=True, is_enabled=tool_enabled,
                )
            )

        contact_id = None
        if with_contact:
            contact = Contact(workspace_id=workspace_id, full_name="Live test call", phone_e164="+919876500000")
            db.add(contact)
            await db.flush()
            contact_id = contact.id

        call_session = CallSession(
            workspace_id=workspace_id, direction="outbound", status="in_progress",
            agent_id=agent.id, agent_version_id=agent_version.id, contact_id=contact_id,
            idempotency_key=f"appt-test-{uuid.uuid4()}", language="en-IN", state={}, started_at=datetime.now(UTC),
            is_mock=False, disclosure_confirmed=True,
        )
        db.add(call_session)
        await db.flush()

    return {"workspace_id": workspace_id, "call_session": call_session, "contact_id": contact_id}


async def _cleanup(workspace_id: uuid.UUID) -> None:
    from jkr_db.models.tenancy import Workspace
    from jkr_db.session import get_session, workspace_scoped_session
    from sqlalchemy import select, text

    async with workspace_scoped_session(workspace_id) as db:
        for table in ("follow_up_tasks", "appointments", "tool_executions", "tool_definitions", "call_sessions", "contacts", "agent_versions"):
            await db.execute(text(f"DELETE FROM {table} WHERE workspace_id = :wsid"), {"wsid": str(workspace_id)})
        await db.execute(text("UPDATE agents SET published_version_id = NULL WHERE workspace_id = :wsid"), {"wsid": str(workspace_id)})
        await db.execute(text("DELETE FROM agents WHERE workspace_id = :wsid"), {"wsid": str(workspace_id)})
    async with get_session() as db:
        ws_row = (await db.execute(select(Workspace).where(Workspace.id == workspace_id))).scalar_one()
        org_id = ws_row.organization_id
        await db.execute(text("DELETE FROM workspaces WHERE id = :wsid"), {"wsid": str(workspace_id)})
        await db.execute(text("DELETE FROM organizations WHERE id = :oid"), {"oid": str(org_id)})


def _book_appointment_call() -> ToolCallRequest:
    return ToolCallRequest(
        tool_name="book_appointment",
        tool_input={"preferred_date": "tomorrow", "preferred_time": "morning", "reason_for_visit": "cleaning"},
        idempotency_suffix="book_appointment",
    )


# --- _get_or_create_contact ------------------------------------------------


@pytest.mark.asyncio
async def test_get_or_create_contact_is_find_or_create_by_phone_number():
    from jkr_db.models.contacts import Contact
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select

    seeded = await _seed_workspace_agent_and_call(with_contact=False)
    workspace_id = seeded["workspace_id"]
    try:
        async with workspace_scoped_session(workspace_id) as db:
            first = await service._get_or_create_contact(db, workspace_id=workspace_id, phone_e164="+919876511111")
            second = await service._get_or_create_contact(db, workspace_id=workspace_id, phone_e164="+919876511111")
            rows = (await db.execute(select(Contact).where(Contact.workspace_id == workspace_id))).scalars().all()
        assert first.id == second.id
        assert len(rows) == 1
    finally:
        await _cleanup(workspace_id)


@pytest.mark.asyncio
async def test_get_or_create_contact_does_not_leak_across_workspaces():
    from jkr_db.session import workspace_scoped_session

    seeded_a = await _seed_workspace_agent_and_call(with_contact=False)
    seeded_b = await _seed_workspace_agent_and_call(with_contact=False)
    try:
        async with workspace_scoped_session(seeded_a["workspace_id"]) as db:
            contact_a = await service._get_or_create_contact(db, workspace_id=seeded_a["workspace_id"], phone_e164="+919876522222")
        async with workspace_scoped_session(seeded_b["workspace_id"]) as db:
            contact_b = await service._get_or_create_contact(db, workspace_id=seeded_b["workspace_id"], phone_e164="+919876522222")
        assert contact_a.id != contact_b.id
        assert contact_a.workspace_id == seeded_a["workspace_id"]
        assert contact_b.workspace_id == seeded_b["workspace_id"]
    finally:
        await _cleanup(seeded_a["workspace_id"])
        await _cleanup(seeded_b["workspace_id"])


# --- _execute_tool_calls ----------------------------------------------------


@pytest.mark.asyncio
async def test_execute_tool_calls_books_a_real_appointment_when_contact_id_is_present():
    """Case A — the contact_id resolved at call creation actually reaches
    the tool, and a real Appointment row results."""
    from jkr_db.models.tools import Appointment
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select

    seeded = await _seed_workspace_agent_and_call(with_contact=True, tool_enabled=True)
    workspace_id, call_session, contact_id = seeded["workspace_id"], seeded["call_session"], seeded["contact_id"]
    try:
        result = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
        async with workspace_scoped_session(workspace_id) as db:
            tool_failed = await service._execute_tool_calls(
                db, workspace_id=workspace_id, call_session_id=call_session.id, call_session=call_session, result=result,
            )
            appointments = (await db.execute(select(Appointment).where(Appointment.workspace_id == workspace_id))).scalars().all()

        assert tool_failed is False
        assert "book_appointment" in result.state.get("tool_results", {})
        assert len(appointments) == 1
        assert appointments[0].contact_id == contact_id
    finally:
        await _cleanup(workspace_id)


@pytest.mark.asyncio
async def test_execute_tool_calls_reports_failure_and_books_nothing_without_a_contact():
    """Case B — a call session with no contact (the exact pre-fix state
    every /api/v1/live-call CallSession used to be in): the tool must fail,
    the caller must be told to override the spoken reply, and no
    Appointment may exist."""
    from jkr_db.models.tools import Appointment
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select

    seeded = await _seed_workspace_agent_and_call(with_contact=False, tool_enabled=True)
    workspace_id, call_session = seeded["workspace_id"], seeded["call_session"]
    assert call_session.contact_id is None
    try:
        result = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
        async with workspace_scoped_session(workspace_id) as db:
            tool_failed = await service._execute_tool_calls(
                db, workspace_id=workspace_id, call_session_id=call_session.id, call_session=call_session, result=result,
            )
            appointments = (await db.execute(select(Appointment).where(Appointment.workspace_id == workspace_id))).scalars().all()

        assert tool_failed is True
        assert "tool_results" not in result.state
        assert appointments == []
    finally:
        await _cleanup(workspace_id)


@pytest.mark.asyncio
async def test_execute_tool_calls_reports_unconfigured_booking_as_failure():
    """A missing definition must never produce a spoken booking confirmation."""
    from jkr_db.models.tools import Appointment
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select

    seeded = await _seed_workspace_agent_and_call(with_contact=True, tool_enabled=None)
    workspace_id, call_session = seeded["workspace_id"], seeded["call_session"]
    try:
        result = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
        async with workspace_scoped_session(workspace_id) as db:
            tool_failed = await service._execute_tool_calls(
                db, workspace_id=workspace_id, call_session_id=call_session.id, call_session=call_session, result=result,
            )
            appointments = (await db.execute(select(Appointment).where(Appointment.workspace_id == workspace_id))).scalars().all()

        assert tool_failed is True
        assert result.state["appointment_readiness"] == "APPOINTMENT_PENDING"
        assert appointments == []
    finally:
        await _cleanup(workspace_id)


@pytest.mark.asyncio
async def test_execute_tool_calls_is_idempotent_across_repeated_webhook_retries():
    """Case E — a Twilio webhook retry re-running the same turn must not
    double-book. Uses the exact idempotency_key format service.py builds
    (f"call-{call_session_id}-{idempotency_suffix}")."""
    from jkr_db.models.tools import Appointment
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select

    seeded = await _seed_workspace_agent_and_call(with_contact=True, tool_enabled=True)
    workspace_id, call_session = seeded["workspace_id"], seeded["call_session"]
    try:
        async with workspace_scoped_session(workspace_id) as db:
            result1 = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
            await service._execute_tool_calls(
                db, workspace_id=workspace_id, call_session_id=call_session.id, call_session=call_session, result=result1,
            )
            result2 = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
            await service._execute_tool_calls(
                db, workspace_id=workspace_id, call_session_id=call_session.id, call_session=call_session, result=result2,
            )
            appointments = (await db.execute(select(Appointment).where(Appointment.workspace_id == workspace_id))).scalars().all()

        assert len(appointments) == 1
        assert result1.state["tool_results"]["book_appointment"] == result2.state["tool_results"]["book_appointment"]
        from jkr_db.models.tools import FollowUpTask
        async with workspace_scoped_session(workspace_id) as db:
            tasks = (await db.scalars(select(FollowUpTask).where(FollowUpTask.call_session_id == call_session.id))).all()
            assert len(tasks) == 1
            assert tasks[0].payload["delivery_status"] == "queued"
            assert tasks[0].payload["appointment_id"] == str(appointments[0].id)
    finally:
        await _cleanup(workspace_id)


async def test_widget_requires_balance_and_settles_only_once(monkeypatch):
    from unittest.mock import AsyncMock

    from app.config import Settings
    from app.modules.coins import service as coins
    from importlib import import_module
    widget = import_module("app.modules.widget.router")
    from fastapi import HTTPException
    from jkr_db.session import workspace_scoped_session

    seeded = await _seed_workspace_agent_and_call()
    workspace = seeded["workspace_id"]
    call = seeded["call_session"]

    monkeypatch.setattr(widget, "_speak", AsyncMock(return_value=("say", "")))
    monkeypatch.setattr("jkr_conversation.engine.get_default_client", lambda: None)
    settings = Settings(_env_file=None)
    payload = widget.StartWidgetSessionRequest(agent_id=call.agent_id)
    try:
        config = await widget.get_widget_config(call.agent_id)
        assert config.business_identity == "Aaha Dental Care"
        from jkr_db.session import get_session
        from sqlalchemy import text
        async with get_session() as db:
            if await db.scalar(text("SELECT current_user")) == "jkr_app":
                assert not await db.scalar(text("SELECT id FROM widget_agent_routes"))
                assert not await db.scalar(text("SELECT id FROM agents"))
                assert not await db.scalar(text("SELECT has_table_privilege('jkr_app','widget_agent_routes','INSERT')"))
        with pytest.raises(HTTPException) as unknown:
            await widget.get_widget_config(uuid.uuid4())
        assert unknown.value.status_code == 404
        with pytest.raises(HTTPException) as denied:
            await widget.start_widget_session(payload, settings)
        assert denied.value.status_code == 402
        with pytest.raises(HTTPException) as invalid:
            await widget.end_widget_session(call.id)
        assert invalid.value.status_code == 404
        async with workspace_scoped_session(workspace) as db:
            wallet = await coins.get_or_create_wallet(db, workspace_id=workspace)
            wallet.trial_seconds_remaining = 120
        first = await widget.start_widget_session(payload, settings)
        second = await widget.start_widget_session(payload, settings)
        message = widget.WidgetMessageRequest(message="I need an appointment")
        reply = await widget.send_widget_message(uuid.UUID(first.session_id), message, settings)
        assert not reply.appointment_booked
        with pytest.raises(HTTPException) as locked:
            await widget.send_widget_message(uuid.UUID(second.session_id), message, settings)
        assert locked.value.status_code == 409
        assert widget._speak.await_count == 1
        end = await widget.end_widget_session(uuid.UUID(first.session_id))
        assert await widget.end_widget_session(uuid.UUID(first.session_id)) == end
        async with workspace_scoped_session(workspace) as db:
            wallet = await coins.get_wallet_balance(db, workspace_id=workspace)
            assert wallet.trial_seconds_remaining == 120 - end["duration_seconds"]
            assert wallet.reserved_seconds == 0 and wallet.balance_coins == 0
    finally:
        await _cleanup(workspace)


@pytest.mark.parametrize("language", ["en-IN", "te-IN", "te-en-IN", "hi-IN", "hi-en-IN"])
def test_exact_receipt_spoken_without_whatsapp_question(language):
    receipt = {"scheduled_for": "2026-12-29T11:30:00+00:00", "appointment_id": str(uuid.uuid4())}
    reply = service._confirmed_booking_reply(receipt, {"language": language, "timezone": "Asia/Kolkata"})
    assert "5 PM" in reply
    assert "?" not in reply and "whatsapp" not in reply.casefold()


@pytest.mark.asyncio
async def test_inbound_signed_routing_reservation_and_status(monkeypatch):
    """Synthetic provider, restricted PG. No network, messages or inference."""
    import base64
    import hashlib
    import hmac
    import json
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.modules.coins import service as coins
    from app.modules.live_call import inbound
    from jkr_db.models.agents import Agent
    from jkr_db.models.providers import PhoneNumber
    from jkr_db.session import workspace_scoped_session

    seeded = await _seed_workspace_agent_and_call()
    ws = seeded["workspace_id"]
    agent_id = seeded["call_session"].agent_id
    number = "+12025550127"
    mapping = dict(number=number, agent_id=str(agent_id), workspace_id=str(ws),
                   hours={str(day): ["00:00-24:00"] for day in range(7)})
    settings = Settings(
        _env_file=None, twilio_inbound_routes=json.dumps([mapping]), twilio_auth_token="fixture",
        twilio_account_sid="ACmock", session_secret="offline-fixture-" * 3, enable_live_calls=True,
        twilio_voice_transport="media_stream", public_webhook_base_url="https://example.invalid",
        sarvam_api_key="fixture",
    )
    form = dict(AccountSid="ACmock", CallSid="CA" + uuid.uuid4().hex, Direction="inbound",
                To=number, From="+919876500000", CallStatus="ringing")
    redis = AsyncMock()
    monkeypatch.setattr("jkr_db.pipeline.run_post_call_pipeline", AsyncMock())

    def signed(path=""):
        url = "https://example.invalid" + inbound.PATH + path
        data = url + "".join(k + form[k] for k in sorted(form))
        return base64.b64encode(hmac.new(b"fixture", data.encode(), hashlib.sha1).digest()).decode()

    async def answer():
        return await inbound.answer(settings=settings, form=form, signature=signed(), redis=redis)

    try:
        assert await answer() == inbound.REJECT  # no active number
        async with workspace_scoped_session(ws) as db:
            phone = PhoneNumber(workspace_id=ws, number_e164=number)
            db.add(phone)
            await db.flush()
            agent = await db.get(Agent, agent_id)
            agent.active_phone_number_id = phone.id
        assert await answer() == inbound.REJECT  # no wallet
        redis.set.assert_not_awaited()
        async with workspace_scoped_session(ws) as db:
            wallet = await coins.get_or_create_wallet(db, workspace_id=ws)
            wallet.trial_seconds_remaining = 120
        assert "<Connect><Stream" in await answer()
        assert await answer() == inbound.REJECT
        redis.set.assert_awaited_once()
        state = json.loads(redis.set.await_args.args[1])
        assert state["customer_name"] == "Customer"  # never expose matching CRM identity
        assert state["reserved_seconds"] == 120
        assert (datetime.fromisoformat(state["inbound_expires_at"]) -
                datetime.fromisoformat(state["answered_webhook_at"])).total_seconds() == 120
        async with workspace_scoped_session(ws) as db:
            wallet = await coins.get_wallet_balance(db, workspace_id=ws)
            assert wallet.reserved_seconds == 120
        form["CallStatus"] = "completed"
        for _ in range(2):
            await inbound.settle(settings=settings, form=form, signature=signed("/status"))
        async with workspace_scoped_session(ws) as db:
            wallet = await coins.get_wallet_balance(db, workspace_id=ws)
            assert wallet.reserved_seconds == 0 and wallet.trial_seconds_remaining == 120
    finally:
        await _cleanup(ws)


@pytest.mark.asyncio
async def test_changed_slot_revokes_stale_messages_and_rechecks_expected_time(monkeypatch):
    from datetime import timedelta
    from fastapi import HTTPException
    from jkr_db.models.tools import Appointment, FollowUpTask
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select
    from app.modules.operations.service import change_appointment, cancel_appointment
    from app.modules.operations.whatsapp import claim

    monkeypatch.setenv("APPOINTMENT_REMINDERS_ENABLED", "true")
    seeded = await _seed_workspace_agent_and_call()
    ws = seeded["workspace_id"]
    original = datetime.now(UTC) + timedelta(days=4)
    moved = original + timedelta(hours=1)
    try:
        async with workspace_scoped_session(ws) as db:
            row = Appointment(workspace_id=ws, contact_id=seeded["contact_id"], scheduled_for=original, status="scheduled")
            db.add(row)
            await db.flush()
            args = {"workspace_id": ws, "appointment_id": row.id}
            await change_appointment(db, **args, previous=original, scheduled_for=moved)
            assert row.scheduled_for == moved
            with pytest.raises(HTTPException) as err:
                await change_appointment(db, **args, previous=original, scheduled_for=moved + timedelta(hours=2))
            assert err.value.status_code == 409
            await cancel_appointment(db, **args)
            await cancel_appointment(db, **args)
            jobs = list(await db.scalars(select(FollowUpTask).where(FollowUpTask.workspace_id == ws)))
            assert sorted(t.payload["delivery_status"] for t in jobs) == ["queued", "superseded", "superseded"]
            cancellation = next(t for t in jobs if t.payload["outcome_category"] == "appointment_cancelled")
        assert await claim(ws) == cancellation.id
        assert await claim(ws) is None
    finally:
        await _cleanup(ws)


@pytest.mark.asyncio
async def test_map_request_uses_approved_branch_once_with_service_consent(monkeypatch):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from app.modules.operations import whatsapp
    from app.config import Settings
    from jkr_db.models.agents import ToolDefinition
    from jkr_db.models.calls import CallSession
    from jkr_db.models.contacts import Contact, ConsentEvent
    from jkr_db.models.tools import FollowUpTask
    from jkr_db.session import workspace_scoped_session

    seeded = await _seed_workspace_agent_and_call()
    ws = seeded["workspace_id"]
    send = AsyncMock(return_value=("submitted", "SMlocal", None))
    monkeypatch.setattr("jkr_db.tools_engine._dispatch_twilio_message", send)
    monkeypatch.setenv("TWILIO_WHATSAPP_LOCATION_CONTENT_SID_EN", "HX" + "2" * 32)
    monkeypatch.setattr(whatsapp, "status_url", lambda *a: "https://example.invalid/callback")
    try:
        async with workspace_scoped_session(ws) as db:
            call = await db.get(CallSession, seeded["call_session"].id)
            call.state = {"business_profile": {"branches": [
                {"name": "East", "address": "Example Road", "maps_url": "https://maps.app.goo.gl/test"},
            ]}}
            contact = await db.get(Contact, call.contact_id)
            contact.consent_status = "granted"
            db.add(ConsentEvent(workspace_id=ws, contact_id=contact.id, source="whatsapp_opt_in", purpose="service",
                                granted_at=datetime.now(UTC) - timedelta(minutes=1)))
            db.add(ToolDefinition(workspace_id=ws, name="send_whatsapp", description="WhatsApp",
                                  required_permission="contacts:edit", is_enabled=True))
            await db.flush()
            for branch in ("missing", "East", "East"):
                await whatsapp.queue_map(db, call, branch)
            send.assert_not_awaited()
        task_id = await whatsapp.claim(ws)
        assert task_id and await whatsapp.claim(ws) is None
        for _ in range(2):
            await whatsapp.submit(Settings(_env_file=None), ws, task_id)
        send.assert_awaited_once()
        assert send.await_args.kwargs["content_variables"]["3"] == "https://maps.app.goo.gl/test"
        assert send.await_args.kwargs["require_template"]
        async with workspace_scoped_session(ws) as db:
            task = await db.get(FollowUpTask, task_id)
            assert task.payload["delivery_status"] == "submitted"
    finally:
        await _cleanup(ws)


@pytest.mark.asyncio
async def test_deferred_calendar_export_claim_after_commit(monkeypatch):
    from unittest.mock import AsyncMock
    from app.modules.operations import calendar_worker
    from jkr_db.session import workspace_scoped_session

    seeded = await _seed_workspace_agent_and_call()
    ws, call = seeded["workspace_id"], seeded["call_session"]
    monkeypatch.setenv("DEFER_CALL_CALENDAR_SYNC", "true")
    export = AsyncMock(return_value=({"status": "confirmed"}, None))
    monkeypatch.setattr(calendar_worker, "sync_appointment", export)
    monkeypatch.setattr("jkr_db.tools_engine.sync_appointment", export)
    try:
        async with workspace_scoped_session(ws) as db:
            result = _FakeTurnResult(tool_calls_requested=[_book_appointment_call()])
            assert not await service._execute_tool_calls(
                db, workspace_id=ws, call_session_id=call.id, call_session=call, result=result,
            )
            assert result.state["tool_results"]["book_appointment"]["appointment_id"]
            assert not await calendar_worker.process_one(ws)
            export.assert_not_awaited()
        assert await calendar_worker.process_one(ws)
        assert not await calendar_worker.process_one(ws)
        export.assert_awaited_once()
    finally:
        await _cleanup(ws)


async def test_published_business_snapshot_in_media_turn():
    from app.config import Settings
    from app.modules.agents import service as agents
    from app.modules.agents.schemas import AgentVersionUpdate
    from app.modules.live_call.transport.transitional_bridge import process_known_transcript_turn
    from jkr_conversation.state import new_conversation_state
    from jkr_db.models.agents import Agent, AgentVersion
    from jkr_db.models.calls import CallSession
    from jkr_db.session import workspace_scoped_session

    first = await _seed_workspace_agent_and_call()
    other = await _seed_workspace_agent_and_call()
    ws, call = first["workspace_id"], first["call_session"]
    ids = dict(workspace_id=ws, agent_id=call.agent_id)
    try:
        async with workspace_scoped_session(ws) as db:
            assert await db.get(AgentVersion, other["call_session"].agent_version_id) is None
            agent = await db.get(Agent, call.agent_id)
            saved = await db.get(CallSession, call.id)
            for number, services in enumerate(["Cleaning and braces", "New catalogue"]):
                draft = await agents.create_version(db, **ids, clone_from_version_id=agent.published_version_id)
                update = AgentVersionUpdate(escalation_policy={"business_profile": {
                    "category": "Hospital or clinic", "business_type": "clinic", "timezone": "Asia/Kolkata",
                    "services": services, "prices": "Cleaning 1000 rupees",
                }})
                await agents.update_version(db, **ids, version_id=draft.id, escalation_policy=update.escalation_policy)
                assert draft.id != agent.published_version_id
                await agents.publish_version(db, **ids, version_id=draft.id)
                if not number:
                    saved.agent_version_id = agent.published_version_id
                    saved.state = dict(new_conversation_state(objective="book_appointment", language="en-IN"),
                                       live_real_call=True, sales_stage="permission", business_identity=agent.business_identity,
                                       business_profile=draft.escalation_policy["business_profile"])
        async with workspace_scoped_session(ws) as db:
            agent = await db.get(Agent, call.agent_id)
            latest = await db.get(AgentVersion, agent.published_version_id)
            assert latest.escalation_policy["business_profile"]["services"] == "New catalogue"
            runtime = {"business_identity": agent.business_identity, "recent_turns": [], "next_sequence_index": 1}
            for speech in ("Yes, you can talk now.", "Yes, which services do you have?"):
                result = await process_known_transcript_turn(
                    db, **ids, call_session_id=call.id, speech_result=speech, stt_metadata={},
                    redis_state=runtime, settings=Settings(_env_file=None, enable_live_calls=False),
                )
                assert "braces" in result.reply_text and "New catalogue" not in result.reply_text
                assert not result.force_close
    finally:
        await _cleanup(ws)
        await _cleanup(other["workspace_id"])


@pytest.mark.parametrize("enabled", [True, False])
async def test_live_interest_to_exact_booking_receipt(enabled):
    """Synthetic transcripts through the media handler and real workspace calendar."""
    from app.config import Settings
    from app.modules.live_call.transport.transitional_bridge import process_known_transcript_turn
    from jkr_conversation.state import new_conversation_state
    from jkr_db.models.calls import CallSession
    from jkr_db.models.tools import Appointment
    from jkr_db.session import workspace_scoped_session
    from sqlalchemy import select
    from zoneinfo import ZoneInfo

    seed = await _seed_workspace_agent_and_call(tool_enabled=enabled)
    ws, call = seed["workspace_id"], seed["call_session"]
    runtime = {"business_identity": "Example Clinic", "recent_turns": [], "next_sequence_index": 1}
    settings = Settings(_env_file=None, enable_live_calls=False)
    try:
        async with workspace_scoped_session(ws) as db:
            current = await db.get(CallSession, call.id)
            current.state = dict(new_conversation_state(objective="qualify_lead", language="en-IN"),
                                 live_real_call=True, sales_stage="interest", timezone="Asia/Kolkata")
        for speech in ("You can confirm my appointment.", "Tomorrow.", "5 PM.",
                       "Actually, change it to 6 PM.", "Yes.", "Yes."):
            async with workspace_scoped_session(ws) as db:
                result = await process_known_transcript_turn(
                    db, workspace_id=ws, agent_id=call.agent_id, call_session_id=call.id,
                    speech_result=speech, stt_metadata={}, redis_state=runtime, settings=settings,
                )
                reply = result.reply_text.lower()
                assert "would you be interested" not in reply
                if speech != "Yes." or not enabled:
                    assert "appointment is confirmed" not in reply
                if speech == "Actually, change it to 6 PM.":
                    assert "6:00 pm" in reply and "5:00 pm" not in reply
            async with workspace_scoped_session(ws) as db:
                rows = (await db.scalars(select(Appointment).where(Appointment.workspace_id == ws))).all()
                assert len(rows) == int(enabled and speech == "Yes.")
                if rows:
                    assert rows[0].scheduled_for.astimezone(ZoneInfo("Asia/Kolkata")).hour == 18
        if enabled:
            assert "appointment is confirmed" in runtime["recent_turns"][-3]["text"].lower()
    finally:
        await _cleanup(ws)


@pytest.mark.asyncio
@pytest.mark.parametrize("expired", [False, True])
async def test_confirmation_waits_for_workspace_consent_then_sends_saved_branch_once(monkeypatch, expired):
    from datetime import timedelta
    from unittest.mock import AsyncMock
    from app.config import Settings
    from app.modules.contacts.service import record_consent
    from app.modules.operations import whatsapp
    from jkr_db.models.agents import ToolDefinition
    from jkr_db.models.calls import CallSession
    from jkr_db.models.tools import FollowUpTask
    from jkr_db.session import workspace_scoped_session
    from jkr_db.tools_engine import execute_tool

    seeded = await _seed_workspace_agent_and_call()
    ws = seeded["workspace_id"]
    send = AsyncMock(return_value=("submitted", "SMlocal", None))
    monkeypatch.setattr("jkr_db.tools_engine._dispatch_twilio_message", send)
    monkeypatch.setenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", "HX" + "2" * 32)
    monkeypatch.setenv("DEFER_CALL_CALENDAR_SYNC", "true")
    settings = Settings(_env_file=None, public_webhook_base_url="https://example.invalid")
    site = {"name": "East", "address": "Example Road", "maps_url": "https://maps.app.goo.gl/test",
            "phone": "+12025550123"}
    try:
        async with workspace_scoped_session(ws) as db:
            call = await db.get(CallSession, seeded["call_session"].id)
            call.state = {"business_identity": "Example Clinic", "selected_branch": "East", "business_profile": {"branches": [
                site, {"name": "West", "address": "Other Road"},
            ]}}
            db.add(ToolDefinition(workspace_id=ws, name="send_whatsapp", description="WhatsApp",
                                  required_permission="contacts:edit", is_enabled=True))
            await db.flush()
            slot = (datetime.now(UTC) + timedelta(days=3)).replace(hour=6, minute=0, second=0, microsecond=0)
            result = await execute_tool(
                db, workspace_id=ws, tool_name="book_appointment", call_session_id=call.id,
                contact_id=call.contact_id, tool_input={"scheduled_for": slot.isoformat()},
                idempotency_key="test-booking",
            )
            assert result.status == "succeeded", result.error
            call.state = {**call.state, "selected_branch": "West"}
            send.assert_not_awaited()
        monkeypatch.setenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
        monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", (datetime.now(UTC) - timedelta(minutes=2)).isoformat())
        monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+15005550006")
        assert await whatsapp.claim(ws) is None
        monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+919876500000")
        task_id = await whatsapp.claim(ws)
        assert task_id
        await whatsapp.submit(settings, ws, task_id)
        send.assert_not_awaited()
        async with workspace_scoped_session(ws) as db:
            task = await db.get(FollowUpTask, task_id)
            assert task.payload["delivery_status"] == "awaiting_consent"
            await record_consent(db, workspace_id=ws, contact_id=task.contact_id, source="whatsapp_opt_in",
                                 purpose="service", campaign_category=None, evidence_url=None, expires_at=None)
        assert await whatsapp.claim(ws) == task_id
        await whatsapp.submit(settings, uuid.uuid4(), task_id)
        send.assert_not_awaited()
        if expired:
            # Advance only the worker clock after the last claim, leaving the
            # queued snapshot and the committed slot identical.
            class LateClock(datetime):
                @classmethod
                def now(cls, tz=None):
                    return (slot + timedelta(minutes=1)).astimezone(tz)

            monkeypatch.setattr(whatsapp, "datetime", LateClock)
            await whatsapp.submit(settings, ws, task_id)
            send.assert_not_awaited()
            async with workspace_scoped_session(ws) as db:
                task = await db.get(FollowUpTask, task_id)
                assert task.status == "failed"
                assert task.payload["error"] == "No active appointment"
            return
        for _ in range(2):
            await whatsapp.submit(settings, ws, task_id)
        send.assert_awaited_once()
        assert send.await_args.kwargs["content_variables"]["4"] == (
            f"East · Example Road · {site['maps_url']} · {site['phone']}"
        )
        assert send.await_args.kwargs["body"].count(site["phone"]) == 1
        assert send.await_args.kwargs["content_variables"]["1"] == "Example Clinic"
        assert "West" not in send.await_args.kwargs["body"]
        assert await whatsapp.claim(ws) is None
    finally:
        await _cleanup(ws)


# V5 scripted acceptance. These local profiles and customer turns are fictional.
_DIALOGUES = {'en-IN': ['Yes, you can talk now.',
           'What are your services?',
           'Which doctors are available?',
           'How much does dental cleaning cost?',
           'Are there any discounts?',
           'Where is your hospital located?',
           'Can you explain what a root canal is?',
           'Who is the Prime Minister?',
           'Why are you calling me?',
           'I want to book an appointment.',
           'Sunday works.',
           'At 5 PM IST.',
           'Actually, change it to 6 PM.',
           'Before confirming, tell me the consultation fee.',
           'Okay, continue with my appointment.',
           'Yes, I confirm my appointment.',
           'Thank you, goodbye.'],
 'te-IN': ['మాట్లాడండి',
           'మీ సేవలు ఏమిటి?',
           'ఏ డాక్టర్లు అందుబాటులో ఉన్నారు?',
           'పళ్లు శుభ్రం చేయడానికి ఎంత ఖర్చు?',
           'రాయితీ ఉందా?',
           'మీ ఆసుపత్రి ఎక్కడ ఉంది?',
           'రూట్ కెనాల్ అంటే ఏమిటి?',
           'ప్రధానమంత్రి ఎవరు?',
           'ఎందుకు కాల్ చేశారు?',
           'నాకు అపాయింట్\u200cమెంట్ కావాలి.',
           'ఆదివారం',
           'సాయంత్రం ఐదు గంటలకు',
           'సాయంత్రం ఆరు గంటలకు మార్చండి.',
           'ముందు వైద్యుని ఫీజు ఎంత?',
           'సరే, నా అపాయింట్\u200cమెంట్ కొనసాగించండి.',
           'అవును',
           'బై అండి'],
 'te-en-IN': ['అవును',
              'మీ services ఏంటి?',
              'ఏ doctors available?',
              'Dental cleaning ధర ఎంత?',
              'Discounts ఉన్నాయా?',
              'మీ hospital ఎక్కడ ఉంది?',
              'Root canal అంటే ఏంటి?',
              'Prime Minister ఎవరు?',
              'ఎందుకు కాల్ చేశారు?',
              'Appointment book చేయండి.',
              'Sunday works.',
              'At 5 PM IST.',
              '6 PM కి మార్చండి.',
              'ముందు consultation fee చెప్పండి.',
              'Okay, continue with my appointment.',
              'Yes, I confirm my appointment.',
              'బై అండి'],
 'hi-IN': ['हाँ बोलिए',
           'आपकी सेवाएं क्या हैं?',
           'कौन से डॉक्टर उपलब्ध हैं?',
           'दांतों की सफाई का कितना खर्च है?',
           'कोई छूट है?',
           'आपका अस्पताल कहाँ है?',
           'रूट कैनाल क्या है?',
           'प्रधानमंत्री कौन हैं?',
           'क्यों फोन किया?',
           'मुझे अपॉइंटमेंट चाहिए।',
           'रविवार',
           'शाम पाँच बजे',
           'शाम छह बजे कर दीजिए।',
           'पहले डॉक्टर की फीस बताइए।',
           'ठीक है, मेरी अपॉइंटमेंट जारी रखें।',
           'हाँ',
           'अलविदा'],
 'hi-en-IN': ['हाँ',
              'आपकी services क्या हैं?',
              'कौन से doctors available हैं?',
              'Dental cleaning की fees क्या है?',
              'कोई discounts हैं?',
              'आपका hospital कहाँ है?',
              'Root canal क्या है?',
              'Prime Minister कौन हैं?',
              'क्यों फोन किया?',
              'मेरा appointment बुक कर दीजिए।',
              'Sunday works.',
              'At 5 PM IST.',
              '6 PM कर दीजिए।',
              'पहले consultation fee बताइए।',
              'Okay, continue with my appointment.',
              'Yes, I confirm my appointment.',
              'अलविदा']}
_LOCAL_FACTS = {
    "te-IN": ("పళ్లు శుభ్రం చేయడం, పళ్లకు పూతలు, దంతాల సవరణ", "ఆదివారం మధ్యాహ్నం 3 నుంచి 7 వరకు డాక్టర్ రావు",
              "వైద్యుని ఫీజు 400 రూపాయలు; పళ్లు శుభ్రం చేయడానికి 1000 రూపాయలు",
              "రూట్ కెనాల్", "దంతం లోపలి భాగానికి చేసే చికిత్స. మీకు అవసరమా అనేది వైద్యుడిని అడగండి."),
    "hi-IN": ("दांतों की सफाई, फिलिंग और ब्रेसेज़", "रविवार को दोपहर 3 से शाम 7 तक डॉ. राव",
              "डॉक्टर की फीस 400 रुपये; दांतों की सफाई 1000 रुपये",
              "रूट कैनाल", "यह दाँत के अंदर का इलाज है। अपनी ज़रूरत के बारे में डॉक्टर से पूछें।"),
}


@pytest.mark.parametrize("language", list(_DIALOGUES))
async def test_fictional_dental_dialogue_with_committed_slot(language, monkeypatch):
    import json
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from sqlalchemy import select
    from app.config import Settings
    from app.modules.agents.business import BusinessProfile
    from app.modules.live_call.transport import transitional_bridge as bridge
    from jkr_conversation.sales_flow import outbound_opening
    from jkr_conversation.state import new_conversation_state
    from jkr_db.models.agents import AgentVersion
    from jkr_db.models.calls import CallSession
    from jkr_db.models.tools import Appointment, FollowUpTask
    from jkr_db.session import workspace_scoped_session

    # Pin the conversational clock to the Saturday before a strictly future Sunday.
    zone = ZoneInfo("Asia/Kolkata")
    now = datetime.now(zone)
    sunday = (now + timedelta(days=7 - now.isoweekday() or 7)).replace(
        hour=18, minute=0, second=0, microsecond=0
    )
    saturday = sunday - timedelta(days=1, hours=6)
    process = bridge.process_turn

    async def at_saturday(*args, **kwargs):
        return await process(*args, now=saturday.astimezone(UTC), **kwargs)

    monkeypatch.setattr(bridge, "process_turn", at_saturday)
    monkeypatch.setenv("APPOINTMENT_REMINDERS_ENABLED", "false")
    services, doctors, prices, topic, explanation = _LOCAL_FACTS.get(language, (
        "Cleaning, fillings and braces", "Dr Rao on Sundays 3–7 PM",
        "Consultation 400 rupees; Dental cleaning 1000 rupees", "Root canal",
        "A root canal treats the inside of a tooth. Please ask our dentist about your case.",
    ))
    profile = BusinessProfile(
        category="Dental clinic", business_type="clinic", timezone="Asia/Kolkata", services=services,
        prices=prices, facts={"Doctor availability": doctors, topic: explanation},
        branches=[{"name": "East", "address": "10 Fictional Lane, Test City"}],
    )
    seed = await _seed_workspace_agent_and_call()
    ws, call = seed["workspace_id"], seed["call_session"]
    name = "Aaha Dental Care"
    runtime = {"business_identity": name, "recent_turns": [], "next_sequence_index": 1}
    settings = Settings(_env_file=None, enable_live_calls=False)
    opening = outbound_opening(name, "book_appointment", None, language)
    assert name in opening and "?" in opening
    log = [("Agent", opening)]
    try:
        async with workspace_scoped_session(ws) as db:
            current = await db.get(CallSession, call.id)
            version = await db.get(AgentVersion, call.agent_version_id)
            assert version.status == "published"
            version.escalation_policy = {"business_profile": profile.model_dump()}
            current.language = language
            current.state = dict(
                new_conversation_state(objective="book_appointment", language=language),
                live_real_call=True, sales_stage="permission", timezone=profile.timezone,
                started_at=saturday.isoformat(), business_identity=name,
                business_profile=version.escalation_policy["business_profile"],
            )
        for index, speech in enumerate(_DIALOGUES[language]):
            async with workspace_scoped_session(ws) as db:
                turn = await bridge.process_known_transcript_turn(
                    db, workspace_id=ws, agent_id=call.agent_id, call_session_id=call.id,
                    speech_result=speech, stt_metadata={}, redis_state=runtime, settings=settings,
                )
            # Inspect the receipt from another transaction before treating the response as spoken.
            async with workspace_scoped_session(ws) as db:
                rows = (await db.scalars(select(Appointment).where(Appointment.workspace_id == ws))).all()
                state = (await db.get(CallSession, call.id)).state
                assert len(rows) == int(index >= 15)
                assert not state.get("tool_results", {}).get("create_human_callback")
                if index >= 15:
                    receipt = state["tool_results"]["book_appointment"]
                    assert str(rows[0].id) == str(receipt["appointment_id"])
                    assert rows[0].scheduled_for == sunday
            reply = turn.reply_text
            log.extend([("Caller", speech), ("Agent", reply)])
            assert not any(term in reply.casefold() for term in (
                "would you be interested", "ఆసక్తి ఉందా", "interest ఉందా", "interest है", "दिलचस्पी है",
            )), (index, reply)
            if index < 15:
                assert not turn.force_close
            if index in (1, 2, 3, 5, 6):
                assert {1: services.split(",")[0], 2: "3", 3: "1000", 5: "Fictional Lane",
                        6: explanation.split(".")[0].split("।")[0]}[index] in reply, (index, reply)
            if index == 3:
                assert "400" not in reply
            if index == 7:
                assert name in reply
            if index == 11:
                assert "5:00 PM" in reply
            if index >= 12:
                assert "5:00 PM" not in reply and "5 PM" not in reply
            if index in (12, 14):
                assert "6:00 PM" in reply and state.get("pending_slot_iso")
            if index == 13:
                assert "400" in reply and "1000" not in reply and not state.get("pending_slot_iso")
            if index == 15:
                assert "6 PM" in reply
            if index == 16:
                assert turn.force_close and "?" not in reply
        async with workspace_scoped_session(ws) as db:
            tasks = (await db.scalars(select(FollowUpTask).where(FollowUpTask.workspace_id == ws))).all()
            assert len(tasks) == 1 and tasks[0].payload["appointment_id"] == str(rows[0].id)
        print("REPLAY", json.dumps([language, log, str(rows[0].id), sunday.isoformat()], ensure_ascii=False))
    finally:
        await _cleanup(ws)
