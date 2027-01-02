"""Mock business-tool execution engine (spec §17/§18) — shared by voice-worker
(in-call tools like `book_appointment`, fired mid-conversation) and
intelligence-worker (post-call follow-up tools like `send_whatsapp`), so both
write `tool_executions` audit rows through one real, idempotency-checked path
rather than two divergent ad hoc ones. Lives in packages/db for the same
reason `safety_gate.py` does — see that module's docstring.

Only `book_appointment`, `reschedule_appointment`, `cancel_appointment`,
`create_human_callback`, `send_whatsapp`, and `send_sms` have real local side
effects (they write to schema this codebase actually models —
`appointments`/`human_handoffs`/`messages`). `check_calendar_slots` reads the workspace calendar.
`create_crm_lead`, `update_crm_stage`, and `send_email` are mock-only this
pass: there's no real calendar/CRM/email integration built yet (that's a
later pass's "integrations" work), so they return a synthetic response and
write nothing beyond the `tool_executions` audit row itself — never silently
pretended to be real.
"""

import asyncio
import json
import logging
import os
import re
import uuid
from datetime import UTC, datetime, timedelta

import httpx

logger = logging.getLogger(__name__)

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_db.appointment_slots import lock_calendar, slot_available
from jkr_db.models.agents import AgentTool, ToolDefinition
from jkr_db.models.calls import CallSession
from jkr_db.models.contacts import ConsentEvent, Contact, ContactTag, SuppressionEntry
from jkr_db.models.knowledge import KnowledgeChunk, RetrievalEvent
from jkr_db.models.tenancy import Workspace
from jkr_db.models.tools import Appointment, FollowUpTask, HumanHandoff, Message, ToolExecution

REAL_SIDE_EFFECT_TOOLS = {
    "book_appointment",
    "reschedule_appointment",
    "cancel_appointment",
    "create_human_callback",
    "transfer_call",
    "send_whatsapp",
    "send_sms",
    "send_email",
    "create_lead",
    "create_crm_lead",
    "update_lead",
    "update_crm_stage",
    "create_followup",
}


class ToolNotDefinedError(Exception):
    pass


class ToolNotEnabledError(Exception):
    pass


class ToolInputError(Exception):
    pass


# Deliberately forgiving, not a real NLU date parser — MockLLM's captured
# fields are whatever free text the customer/mock-customer said (e.g.
# "Saturday morning" from a human, or a generic canned reply like "Sure,
# tell me more about that." from campaign-worker's auto-play — see
# services/campaign-worker/app/dialer.py). Recognizes a handful of common
# day-name/relative-day patterns and a time-of-day word; anything else
# falls back to a sane default (3 days out, 11:00) rather than failing the
# whole tool call over an unparseable date, which would be a worse UX than
# a slightly-wrong slot the human team confirms anyway (spec §17: tool
# outputs are provisional until a human confirms).
_DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_TIME_WORDS = {"morning": 10, "afternoon": 14, "evening": 18, "night": 20}
_HOUR_PATTERN = re.compile(r"\b(\d{1,2})\s*(am|pm)\b", re.IGNORECASE)


def parse_fuzzy_datetime(date_text: str | None, time_text: str | None, *, now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    combined = f"{date_text or ''} {time_text or ''}".lower()

    target_date = now + timedelta(days=3)
    if "tomorrow" in combined:
        target_date = now + timedelta(days=1)
    else:
        for offset, day_name in enumerate(_DAY_NAMES):
            if day_name in combined:
                days_ahead = (offset - now.weekday()) % 7
                target_date = now + timedelta(days=days_ahead or 7)
                break

    hour = 11
    hour_match = _HOUR_PATTERN.search(combined)
    if hour_match:
        raw_hour = int(hour_match.group(1)) % 12
        hour = raw_hour + (12 if hour_match.group(2).lower() == "pm" else 0)
    else:
        for word, word_hour in _TIME_WORDS.items():
            if word in combined:
                hour = word_hour
                break

    return target_date.replace(hour=hour, minute=0, second=0, microsecond=0)


async def execute_tool(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    tool_name: str,
    tool_input: dict,
    idempotency_key: str,
    call_session_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    agent_version_id: uuid.UUID | None = None,
) -> ToolExecution:
    """Idempotent: replaying the same `idempotency_key` returns the original
    execution rather than running the tool twice — this is what makes it
    safe for a Dramatiq actor with `max_retries` to call this (see
    services/intelligence-worker/app/pipeline.py's follow-up dispatch).

    `agent_version_id` (voice-worker only — intelligence-worker's follow-up
    dispatch has no single agent "using" the tool, so it omits this) also
    enforces the per-agent-version `AgentTool.enabled` toggle from the Agent
    Studio Tools tab, not just the workspace-wide `ToolDefinition.is_enabled`
    — a version with no `AgentTool` row for this tool is treated as enabled,
    matching `seed_default_agent_tools`'s all-on default."""
    if tool_name in {"book_appointment", "reschedule_appointment", "cancel_appointment"}:
        await lock_calendar(db, workspace_id)
    if tool_name == "send_whatsapp" and tool_input.get("map_task"):
        try:
            map_id = uuid.UUID(str(tool_input["map_task"]))
        except ValueError as exc:
            raise ToolInputError("Invalid map request") from exc
        if not call_session_id or not agent_version_id or tool_input.get("appointment_id"):
            raise ToolInputError("Invalid map request")
        task = await db.scalar(select(FollowUpTask).where(
            FollowUpTask.id == map_id, FollowUpTask.workspace_id == workspace_id,
            FollowUpTask.contact_id == contact_id, FollowUpTask.call_session_id == call_session_id,
            FollowUpTask.channel == "whatsapp",
        ).with_for_update())
        if (not task or task.payload.get("outcome_category") != "requested_map"
                or task.payload.get("delivery_status") != "sending"):
            raise ToolInputError("No active map request")
        idempotency_key = f"map-{map_id}"
        tool_input = {"map_task": str(map_id), "branch": task.payload.get("branch"), "callback_url": tool_input.get("callback_url")}
    if tool_name == "send_whatsapp" and tool_input.get("appointment_id"):
        appointment = await _get_workspace_appointment(db, workspace_id=workspace_id, appointment_id=str(tool_input["appointment_id"]))
        if appointment.contact_id != contact_id or appointment.call_session_id != call_session_id:
            raise ToolInputError("Appointment must match the current recipient and call")
        await db.refresh(appointment, with_for_update=True)
        idempotency_key = f"appointment-confirmation:{workspace_id}:{appointment.id}"
        tool_input = dict(tool_input)
        tool_input.pop("verified_action", None)
        tool_input.pop("verified_site", None)
        tool_input.pop("call_business", None)
        tool_input.pop("call_language", None)
        if notification := tool_input.get("notification_id"):
            from jkr_db.appointment_notifications import utc_slot
            task = await db.scalar(select(FollowUpTask).where(
                FollowUpTask.id == uuid.UUID(notification), FollowUpTask.workspace_id == workspace_id,
                FollowUpTask.contact_id == contact_id, FollowUpTask.channel == "whatsapp",
            ))
            if (not task or task.payload.get("delivery_status") != "sending"
                    or task.payload.get("appointment_id") != str(appointment.id)
                    or task.payload.get("slot") != utc_slot(appointment.scheduled_for).isoformat()):
                raise ToolInputError("Stale appointment notification")
            action = task.payload["outcome_category"].removeprefix("appointment_")
            if action not in {"booked", "reminder", "cancelled", "rescheduled"}:
                raise ToolInputError("Invalid notification action")
            tool_input["verified_action"] = action
            tool_input["verified_site"] = task.payload.get("site") or {}
            if action != "booked":
                idempotency_key = f"appointment-{action}:{workspace_id}:{task.id}"
    existing = await db.execute(
        select(ToolExecution).where(ToolExecution.workspace_id == workspace_id, ToolExecution.idempotency_key == idempotency_key)
    )
    existing_row = existing.scalar_one_or_none()
    if existing_row is not None:
        return existing_row

    definition_result = await db.execute(
        select(ToolDefinition).where(ToolDefinition.workspace_id == workspace_id, ToolDefinition.name == tool_name)
    )
    definition = definition_result.scalar_one_or_none()
    if definition is None:
        raise ToolNotDefinedError(f"Tool '{tool_name}' has no ToolDefinition in this workspace")
    if not definition.is_enabled:
        raise ToolNotEnabledError(f"Tool '{tool_name}' is disabled in this workspace")

    if agent_version_id is not None:
        agent_tool_result = await db.execute(
            select(AgentTool.enabled).where(AgentTool.agent_version_id == agent_version_id, AgentTool.tool_definition_id == definition.id)
        )
        agent_tool_enabled = agent_tool_result.scalar_one_or_none()
        if agent_tool_enabled is False:
            raise ToolNotEnabledError(f"Tool '{tool_name}' is disabled for this agent version")

    now = datetime.now(UTC)
    execution = ToolExecution(
        workspace_id=workspace_id, call_session_id=call_session_id, tool_definition_id=definition.id,
        status="running", input=tool_input, idempotency_key=idempotency_key, started_at=now,
    )
    db.add(execution)
    await db.flush()

    try:
        output = await _dispatch(
            db, tool_name=tool_name, workspace_id=workspace_id, call_session_id=call_session_id,
            contact_id=contact_id, tool_input=tool_input,
        )
        execution.status = "failed" if output.get("status") == "failed" else "succeeded"
        execution.error = output.get("error") if execution.status == "failed" else None
        execution.output = output
    except ToolInputError as exc:
        execution.status = "failed"
        execution.error = str(exc)
    execution.completed_at = datetime.now(UTC)
    await db.flush()
    return execution


def _normalize_phone_number(raw_phone: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", (raw_phone or "").strip())
    if not cleaned:
        return ""
    if not cleaned.startswith("+"):
        if len(cleaned) == 10 and cleaned.startswith(("6", "7", "8", "9")):
            cleaned = "+91" + cleaned
        else:
            cleaned = "+" + cleaned
    return cleaned


async def _dispatch(
    db: AsyncSession, *, tool_name: str, workspace_id: uuid.UUID, call_session_id: uuid.UUID | None,
    contact_id: uuid.UUID | None, tool_input: dict,
) -> dict:
    if tool_name in ("check_calendar_slots", "check_availability"):
        try:
            slot = await _requested_slot(db, workspace_id, tool_input)
        except ToolInputError:
            return {"available": None, "available_slots": [], "status": "unverified"}
        available = await slot_available(db, workspace_id, slot)
        return {"available": available, "available_slots": [slot.isoformat()] if available else []}
    if tool_name == "book_appointment":
        return await _run_book_appointment(db, workspace_id=workspace_id, call_session_id=call_session_id, contact_id=contact_id, tool_input=tool_input)
    if tool_name in {"reschedule_appointment", "cancel_appointment"} and call_session_id:
        target = await _get_workspace_appointment(db, workspace_id=workspace_id, appointment_id=tool_input.get("appointment_id", ""))
        if target.contact_id != contact_id or target.call_session_id != call_session_id:
            raise ToolInputError("Verify identity with staff before changing a previous booking")
    if tool_name == "reschedule_appointment":
        return await _run_reschedule_appointment(db, workspace_id=workspace_id, tool_input=tool_input)
    if tool_name == "cancel_appointment":
        return await _run_cancel_appointment(db, workspace_id=workspace_id, tool_input=tool_input)
    if tool_name in ("create_human_callback", "transfer_call"):
        return await _run_create_human_callback(db, workspace_id=workspace_id, call_session_id=call_session_id, tool_input=tool_input)
    if tool_name in ("send_whatsapp", "send_sms"):
        if call_session_id is not None:
            session = (await db.execute(select(CallSession).where(
                CallSession.id == call_session_id, CallSession.workspace_id == workspace_id,
            ))).scalar_one_or_none()
            if session is None or session.contact_id != contact_id:
                raise ToolInputError("Message contact must match the current workspace call")
            if tool_input.get("appointment_id"):
                tool_input = {**tool_input, "call_business": (session.state or {}).get("business_identity"),
                              "call_language": session.language}
            if tool_input.get("map_task"):
                if session.is_mock:
                    raise ToolInputError("Cannot send a real location from a simulation")
                from jkr_db.business_evidence import public_profile
                choices = public_profile(session.state.get("business_profile") or {}).get("branches", [])
                selected = [b for b in choices if b.get("name") == tool_input.get("branch")]
                if len(selected) != 1 or not selected[0].get("maps_url"):
                    raise ToolInputError("No approved location")
                tool_input = {**tool_input, "location": selected[0]}
            if session.is_mock:
                tool_input = {**tool_input, "simulate": True}
        return await _run_send_message(db, channel="whatsapp" if tool_name == "send_whatsapp" else "sms", workspace_id=workspace_id, contact_id=contact_id, tool_input=tool_input)
    if tool_name in ("create_crm_lead", "create_lead"):
        return await _run_create_lead(db, workspace_id=workspace_id, contact_id=contact_id, tool_input=tool_input)
    if tool_name in ("update_crm_stage", "update_lead"):
        return await _run_update_lead(db, workspace_id=workspace_id, contact_id=contact_id, tool_input=tool_input)
    if tool_name == "create_followup":
        return await _run_create_followup(db, workspace_id=workspace_id, call_session_id=call_session_id, contact_id=contact_id, tool_input=tool_input)
    if tool_name == "get_information":
        return await _run_get_information(db, workspace_id=workspace_id, call_session_id=call_session_id, tool_input=tool_input)
    if tool_name == "send_email":
        return _run_send_email(tool_input)
    return {"mock": True, "tool": tool_name, "note": "No external integration configured this pass — synthetic response.", "external_ref": f"mock-{uuid.uuid4()}"}


async def _requested_slot(db: AsyncSession, workspace_id: uuid.UUID, data: dict) -> datetime:
    from zoneinfo import ZoneInfoNotFoundError
    from jkr_db.confirmed_slot import parse_confirmed_slot

    zone = await db.scalar(select(Workspace.timezone).where(Workspace.id == workspace_id))
    try:
        if "scheduled_for" in data:
            slot = datetime.fromisoformat(str(data["scheduled_for"]))
            if slot.utcoffset() is None or slot <= datetime.now(UTC):
                raise ValueError
            return slot
        return parse_confirmed_slot(
            str(data.get("preferred_date") or ""), str(data.get("preferred_time") or ""),
            timezone=zone or "Asia/Kolkata",
        )
    except (ValueError, ZoneInfoNotFoundError) as exc:
        raise ToolInputError("An exact future appointment date and time are required") from exc


async def _get_workspace_contact(db: AsyncSession, *, workspace_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
    """Same shape as _get_workspace_appointment below — a contact_id alone
    is never trusted as proof it belongs to this workspace (RLS scopes what
    a SELECT can *see*, but a blind INSERT using a caller-supplied
    contact_id would otherwise create a row in this workspace that
    references another tenant's contact). Raises the same ToolInputError a
    missing contact_id already raises, so a cross-tenant contact_id and a
    nonexistent one fail identically — never leaking which case it was."""
    result = await db.execute(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == workspace_id))
    contact = result.scalar_one_or_none()
    if contact is None:
        raise ToolInputError(f"Contact {contact_id} not found in this workspace")
    return contact


async def _run_book_appointment(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID | None, contact_id: uuid.UUID | None, tool_input: dict,
) -> dict:
    if contact_id is None:
        raise ToolInputError("book_appointment requires a contact_id (no real contact attached to this call)")
    contact = await _get_workspace_contact(db, workspace_id=workspace_id, contact_id=contact_id)
    mock_call = False
    if call_session_id is not None:
        call = (await db.execute(select(CallSession).where(
            CallSession.id == call_session_id, CallSession.workspace_id == workspace_id,
        ))).scalar_one_or_none()
        if call is None or call.contact_id != contact_id:
            raise ToolInputError("Appointment contact must match the current workspace call")
        mock_call = call.is_mock
    if (tool_input.get("require_exact_slot") or "scheduled_for" in tool_input
            or ":" in str(tool_input.get("preferred_time", ""))
            or re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(tool_input.get("preferred_date")))):
        scheduled_for = await _requested_slot(db, workspace_id, tool_input)
    else:
        # Legacy simulation accepts broad windows. Never shift a collision.
        from zoneinfo import ZoneInfo
        zone = await db.scalar(select(Workspace.timezone).where(Workspace.id == workspace_id))
        scheduled_for = parse_fuzzy_datetime(
            tool_input.get("preferred_date"), tool_input.get("preferred_time"),
            now=datetime.now(ZoneInfo(zone or "Asia/Kolkata")),
        )
    location = tool_input.get("location") or None

    # Idempotency check: if an appointment for this call session is already booked, return it
    if call_session_id is not None:
        existing_res = await db.execute(
            select(Appointment).where(
                Appointment.workspace_id == workspace_id,
                Appointment.call_session_id == call_session_id,
                Appointment.status.in_(("scheduled", "confirmed", "rescheduled")),
            ).limit(1)
        )
        existing_appt = existing_res.scalar_one_or_none()
        if existing_appt is not None:
            if existing_appt.scheduled_for != scheduled_for:
                raise ToolInputError("Call already has a different appointment")
            return {
                "appointment_id": str(existing_appt.id),
                "scheduled_for": existing_appt.scheduled_for.isoformat(),
                "location": existing_appt.location,
                "status": "already_scheduled",
                "idempotent": True,
            }

    if not await slot_available(db, workspace_id, scheduled_for):
        raise ToolInputError("Requested appointment slot is unavailable")

    appointment = Appointment(
        workspace_id=workspace_id, contact_id=contact_id, call_session_id=call_session_id,
        scheduled_for=scheduled_for, duration_minutes=30, status="scheduled",
        location=location,
        notes=tool_input.get("reason_for_visit"),
    )
    db.add(appointment)
    await db.flush()

    gcal_info = gsheet_info = None
    if not mock_call:
        if call_session_id and os.getenv("DEFER_CALL_CALENDAR_SYNC", "").lower() == "true":
            from jkr_db.models.calls import CallEvent
            db.add(CallEvent(workspace_id=workspace_id, call_session_id=call_session_id,
                             event_type="appointment_sync_pending",
                             payload={"appointment_id": str(appointment.id), "slot": scheduled_for.astimezone(UTC).isoformat()}))
        else:
            gcal_info, gsheet_info = await sync_appointment(db, appointment, contact)

    # --- Universal .ics Calendar Invite & 1-Tap Links ---
    ics_info = None
    try:
        from jkr_db.calendar_invite import get_appointment_calendar_links
        patient_name = contact.full_name or "Customer"
        summary = f"Appointment: {patient_name}"
        description = f"Appointment with {patient_name}\nLocation: {location}\nReason: {appointment.notes or 'General Consultation'}\nPhone: {contact.phone_e164}"
        calendar_links = get_appointment_calendar_links(
            appointment_id=appointment.id,
            summary=summary,
            description=description,
            start_time=scheduled_for,
            duration_minutes=30,
            location=location,
            workspace_id=workspace_id,
        )
        gcal_1tap = calendar_links["google_calendar_url"]
        if appointment.notes:
            appointment.notes = f"{appointment.notes}\n[Google Calendar: {gcal_1tap}]"
        else:
            appointment.notes = f"[Google Calendar: {gcal_1tap}]"
        await db.flush()

        ics_info = {
            "ics_download_url": calendar_links["ics_download_url"],
            "google_calendar_url": calendar_links["google_calendar_url"],
            "outlook_calendar_url": calendar_links["outlook_calendar_url"],
        }
    except Exception as exc:
        logger.warning("Failed to generate .ics calendar invite: %s", exc)

    # The worker can see the task only after the booking commits. Post-call
    # processing reuses this task, including failed or already sent tasks.
    whatsapp_info = None
    if not mock_call:
        from jkr_db.appointment_notifications import queue_appointment_confirmation
        whatsapp_info = await queue_appointment_confirmation(
            db, appointment=appointment, call_state=getattr(call, "state", None) if call_session_id else None,
        )

    res = {
        "appointment_id": str(appointment.id),
        "status": "scheduled",
        "scheduled_for": scheduled_for.isoformat(),
        "location": location,
        "contact_phone": contact.phone_e164,
    }
    if ics_info:
        res["calendar_invite"] = ics_info
    if gcal_info:
        res["google_calendar"] = gcal_info
    if gsheet_info:
        res["google_sheets"] = gsheet_info
    if whatsapp_info:
        res["whatsapp"] = whatsapp_info
    return res


async def _get_workspace_appointment(db: AsyncSession, *, workspace_id: uuid.UUID, appointment_id: str) -> Appointment:
    try:
        parsed_id = uuid.UUID(appointment_id)
    except (ValueError, TypeError) as exc:
        raise ToolInputError("appointment_id is required and must be a valid UUID") from exc
    result = await db.execute(select(Appointment).where(Appointment.id == parsed_id, Appointment.workspace_id == workspace_id))
    appointment = result.scalar_one_or_none()
    if appointment is None:
        raise ToolInputError(f"Appointment {appointment_id} not found in this workspace")
    return appointment


async def _run_reschedule_appointment(db: AsyncSession, *, workspace_id: uuid.UUID, tool_input: dict) -> dict:
    appointment = await _get_workspace_appointment(db, workspace_id=workspace_id, appointment_id=tool_input.get("appointment_id", ""))
    if appointment.status not in {"scheduled", "confirmed", "rescheduled"}:
        raise ToolInputError("Appointment is no longer active")
    slot = await _requested_slot(db, workspace_id, tool_input)
    if not await slot_available(db, workspace_id, slot, appointment.duration_minutes, exclude=appointment.id):
        raise ToolInputError("Requested appointment slot is unavailable")
    if appointment.external_calendar_event_id:
        raise ToolInputError("External calendar changes require staff verification")
    if appointment.scheduled_for == slot:
        return {"appointment_id": str(appointment.id), "scheduled_for": slot.isoformat(), "status": appointment.status}
    appointment.scheduled_for = slot
    appointment.status = "rescheduled"
    from jkr_db.appointment_notifications import queue_change
    await queue_change(db, appointment=appointment, action="rescheduled")
    await db.flush()
    return {"appointment_id": str(appointment.id), "scheduled_for": appointment.scheduled_for.isoformat(), "status": appointment.status}


async def _run_cancel_appointment(db: AsyncSession, *, workspace_id: uuid.UUID, tool_input: dict) -> dict:
    appointment = await _get_workspace_appointment(db, workspace_id=workspace_id, appointment_id=tool_input.get("appointment_id", ""))
    if appointment.status not in {"scheduled", "confirmed", "rescheduled", "cancelled"}:
        raise ToolInputError("Appointment is no longer active")
    if appointment.status != "cancelled":
        appointment.status = "cancelled"
        from jkr_db.appointment_notifications import queue_change
        await queue_change(db, appointment=appointment, action="cancelled")
    await db.flush()
    return {"appointment_id": str(appointment.id), "status": "cancelled"}


async def _run_create_human_callback(db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID | None, tool_input: dict) -> dict:
    if call_session_id is None:
        raise ToolInputError("create_human_callback requires a call_session_id")
    handoff = HumanHandoff(
        workspace_id=workspace_id, call_session_id=call_session_id,
        reason=tool_input.get("reason", "customer_requested"), status="pending",
        packet=tool_input.get("packet", {}),
    )
    db.add(handoff)
    await db.flush()
    return {"handoff_id": str(handoff.id)}


async def _dispatch_twilio_message(
    *, channel: str, to_e164: str, body: str, media_url: str | None = None,
    content_sid: str | None = None, content_variables: dict | None = None,
    appointment_action: str | None = None,
    require_template: bool = False, simulate: bool = False, callback_url: str | None = None,
) -> tuple[str, str | None, str | None]:
    """Submit to Twilio; queued/accepted is not evidence of delivery."""
    account_sid = os.getenv("TWILIO_ACCOUNT_SID", "")
    auth_token = os.getenv("TWILIO_AUTH_TOKEN", "")
    from_number = os.getenv("TWILIO_FROM_NUMBER", "")
    whatsapp_from = os.getenv("TWILIO_WHATSAPP_FROM", "").strip()

    if simulate:
        return ("mock_sent", f"mock-{uuid.uuid4()}", None)
    if not (account_sid and auth_token):
        return ("failed", None, "Twilio credentials are not configured")

    from jkr_db.phone import InvalidPhoneNumberError, normalize_e164
    if not to_e164:
        return ("failed", None, "Missing recipient")
    try:
        clean_to = normalize_e164(to_e164)
    except InvalidPhoneNumberError:
        return ("failed", None, "Invalid recipient")
    if clean_to != to_e164:
        return ("failed", None, "Expected an E.164 recipient")
    if channel == "whatsapp":
        if not whatsapp_from:
            return ("failed", None, "TWILIO_WHATSAPP_FROM is not configured")
        from jkr_db.appointment_notifications import SANDBOX, sandbox_age

        sender = whatsapp_from.removeprefix("whatsapp:")
        try:
            if normalize_e164(sender) != sender:
                raise InvalidPhoneNumberError
        except InvalidPhoneNumberError:
            return ("failed", None, "Invalid TWILIO_WHATSAPP_FROM")
        from_param = f"whatsapp:{sender}"
        to_param = f"whatsapp:{clean_to}"
        if appointment_action:
            if not content_variables or set(content_variables) != set("1234567") or not all(
                isinstance(v, str) and v.strip() and not re.search(r"[\r\n\t]", v) for v in content_variables.values()
            ):
                return ("failed", None, "Invalid appointment template variables")
        if sender == SANDBOX:
            age = sandbox_age(clean_to, datetime.now(UTC))
            if age is None:
                return ("failed", None, "Sandbox recipient or join time missing, invalid or expired")
            if age < timedelta(hours=24):
                content_sid = None
                require_template = False
                media_url = None
            elif appointment_action in {"booked", "reminder"} and content_variables:
                content_sid = os.getenv("TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID", "").strip()
                content_variables = {"1": content_variables["2"], "2": content_variables["3"]}
                require_template = True
            else:
                return ("failed", None, "No supported Sandbox template for this message outside the session")
        if require_template and not content_sid:
            return ("failed", None, "Configure an approved WhatsApp appointment template Content SID")
        if content_sid and not re.fullmatch(r"HX[0-9a-fA-F]{32}", content_sid):
            return ("failed", None, "Invalid Twilio WhatsApp Content SID")
    else:
        from_param = from_number
        to_param = clean_to

    if not from_param:
        return ("failed", None, "TWILIO_FROM_NUMBER is not configured")

    post_data = {"From": from_param, "To": to_param}
    if callback_url:
        post_data["StatusCallback"] = callback_url
    if channel == "whatsapp" and content_sid:
        # Twilio Content API replaces Body and MediaUrl with ContentSid/ContentVariables.
        post_data["ContentSid"] = content_sid
        post_data["ContentVariables"] = json.dumps(content_variables or {}, ensure_ascii=False)
    else:
        post_data["Body"] = body
        if media_url and channel == "whatsapp":
            post_data["MediaUrl"] = media_url
    url = f"https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
    try:
        async with httpx.AsyncClient(timeout=10.0, auth=(account_sid, auth_token)) as client:
            # A rate-limit rejection is safe to retry. Timeouts are ambiguous.
            for attempt in range(3):
                response = await client.post(url, data=post_data)
                if response.status_code != 429 or attempt == 2:
                    break
                await asyncio.sleep(0.25 * (2 ** attempt))
        logger.info("Twilio %s response status=%s", channel, response.status_code)
        try:
            data = response.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if response.is_success:
            provider_status = data.get("status")
            msg_sid = data.get("sid")
            if not isinstance(msg_sid, str) or not msg_sid:
                return ("failed", None, "Twilio did not return a message ID")
            if provider_status in {"failed", "undelivered", "canceled"}:
                return ("failed", msg_sid, "Twilio reported unsuccessful delivery")
            if provider_status in {"delivered", "read"}:
                return ("delivered", msg_sid, None)
            if provider_status == "sent":
                return ("sent", msg_sid, None)
            return ("submitted", msg_sid, None)
        errors = {
            "63007": "WhatsApp sender is not configured or active in Twilio",
            "63015": "WhatsApp sandbox recipient has not joined the sandbox",
            "63016": "WhatsApp customer-service window closed; use an approved template",
            "21608": "Twilio trial recipient is not verified",
        }
        code = str(data.get("code") or "")
        return ("failed", None, errors.get(code, f"Twilio HTTP {response.status_code}" + (f" (code {code})" if code.isdigit() else "")))
    except httpx.HTTPError as exc:
        # Never log request URLs, phone numbers, tokens, or raw response bodies.
        logger.warning("Twilio %s request failed (%s)", channel, type(exc).__name__)
        return ("failed", None, "Twilio connection failed; verify provider status before retrying")


async def _run_send_message(db: AsyncSession, *, channel: str, workspace_id: uuid.UUID, contact_id: uuid.UUID | None, tool_input: dict) -> dict:
    if contact_id is None:
        raise ToolInputError(f"send_{channel} requires a contact_id")
    contact = await _get_workspace_contact(db, workspace_id=workspace_id, contact_id=contact_id)
    now = datetime.now(UTC)
    suppressed = await db.execute(select(SuppressionEntry.id).where(
        SuppressionEntry.workspace_id == workspace_id,
        SuppressionEntry.phone_e164 == contact.phone_e164,
    ).limit(1))
    if contact.is_suppressed or suppressed.scalar_one_or_none() is not None or contact.consent_status not in {"granted", "opted_in"}:
        return {"status": "failed", "error": "Recipient consent is required and suppression must be clear", "channel": channel}

    body = tool_input.get("body", "")
    appointment_id = tool_input.get("appointment_id") if channel == "whatsapp" else None
    if channel == "whatsapp":
        from jkr_db.appointment_notifications import APPOINTMENT_PURPOSES
        purposes = APPOINTMENT_PURPOSES if appointment_id else ("marketing",)
        if tool_input.get("map_task"):
            purposes = ("service",)
        consent = await db.execute(select(ConsentEvent.id).where(
            ConsentEvent.workspace_id == workspace_id,
            ConsentEvent.contact_id == contact_id,
            ConsentEvent.source == "whatsapp_opt_in",
            ConsentEvent.purpose.in_(purposes),
            ConsentEvent.revoked_at.is_(None),
            ConsentEvent.granted_at <= now,
            or_(ConsentEvent.expires_at.is_(None), ConsentEvent.expires_at > now),
        ).limit(1))
        if consent.scalar_one_or_none() is None:
            return {"status": "failed", "error": "Recorded, unexpired WhatsApp opt-in is required", "channel": channel}

    content_sid = None
    content_variables = None
    if appointment_id:
        from jkr_db.appointment_notifications import build_appointment_confirmation, get_appointment_workspace
        appointment = await _get_workspace_appointment(db, workspace_id=workspace_id, appointment_id=str(appointment_id))
        if appointment.contact_id != contact_id:
            raise ToolInputError("Appointment does not belong to this contact")
        try:
            workspace = await get_appointment_workspace(db, workspace_id)
            confirmation = build_appointment_confirmation(
                appointment, workspace, language=contact.preferred_language or tool_input.get("call_language"),
                customer_name=contact.full_name, business_name=tool_input.get("call_business"),
                action=tool_input.get("verified_action", "booked"), site=tool_input.get("verified_site"),
            )
        except (ValueError, KeyError) as exc:
            raise ToolInputError("Confirmed appointment and valid workspace timezone required") from exc
        body = confirmation["body"]
        content_sid = confirmation["content_sid"]
        content_variables = confirmation["content_variables"]

    if tool_input.get("map_task"):
        site = tool_input["location"]
        lang = (contact.preferred_language or "en").split("-")[0].upper()
        if lang not in {"HI", "TE", "EN"}:
            lang = "EN"
        content_sid = os.getenv(f"TWILIO_WHATSAPP_LOCATION_CONTENT_SID_{lang}") or os.getenv("TWILIO_WHATSAPP_LOCATION_CONTENT_SID_EN")
        content_variables = {str(i): " ".join(site[key].split()) for i, key in enumerate(("name", "address", "maps_url"), 1)}
        body = " · ".join(content_variables.values())
    templated = bool(appointment_id or tool_input.get("map_task"))
    if templated and not tool_input.get("simulate") and os.getenv("WHATSAPP_PROVIDER", "twilio").strip().lower() != "twilio":
        return {"status": "failed", "error": "Appointment messaging requires the Twilio provider"}
    if templated and not tool_input.get("simulate") and not tool_input.get("callback_url"):
        return {"status": "failed", "error": "Appointment confirmation requires a delivery callback"}
    msg_status, provider_msg_id, error_detail = await _dispatch_twilio_message(
        channel=channel, to_e164=contact.phone_e164, body=body,
        media_url=tool_input.get("media_url"),
        content_sid=content_sid, content_variables=content_variables,
        appointment_action=tool_input.get("verified_action", "booked") if appointment_id else None,
        require_template=templated, simulate=tool_input.get("simulate") is True,
        callback_url=tool_input.get("callback_url") if templated else None,
    )
    message = Message(
        workspace_id=workspace_id,
        contact_id=contact_id,
        channel=channel,
        direction="outbound",
        body=body,
        status=msg_status,
        provider_message_id=provider_msg_id,
        sent_at=now if msg_status in {"sent", "delivered"} else None,
    )
    db.add(message)
    await db.flush()
    return {
        "message_id": str(message.id),
        "status": msg_status,
        "channel": channel,
        "recipient_phone": contact.phone_e164,
        "provider_message_id": provider_msg_id,
        "error": error_detail,
    }


async def _run_create_lead(db: AsyncSession, *, workspace_id: uuid.UUID, contact_id: uuid.UUID | None, tool_input: dict) -> dict:
    name = tool_input.get("name") or tool_input.get("full_name") or "New Inbound Lead"
    phone = tool_input.get("phone") or tool_input.get("phone_e164") or ""
    tags = tool_input.get("tags") or ["ai-lead", "inbound"]
    normalized_phone = _normalize_phone_number(phone) if phone else ""

    contact = None
    if contact_id:
        result = await db.execute(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == workspace_id))
        contact = result.scalar_one_or_none()
    elif normalized_phone:
        result = await db.execute(select(Contact).where(Contact.phone_e164 == normalized_phone, Contact.workspace_id == workspace_id))
        contact = result.scalar_one_or_none()

    if contact is None and normalized_phone:
        contact = Contact(
            workspace_id=workspace_id,
            phone_e164=normalized_phone,
            full_name=name,
            consent_status="none",
            lead_source="ai_call",
        )
        db.add(contact)
        await db.flush()
        for t in tags:
            db.add(ContactTag(workspace_id=workspace_id, contact_id=contact.id, tag=t))
        await db.flush()
    elif contact:
        for t in tags:
            tag_exists = await db.execute(
                select(ContactTag).where(
                    ContactTag.workspace_id == workspace_id,
                    ContactTag.contact_id == contact.id,
                    ContactTag.tag == t,
                )
            )
            if not tag_exists.scalar_one_or_none():
                db.add(ContactTag(workspace_id=workspace_id, contact_id=contact.id, tag=t))
        await db.flush()

    return {
        "status": "created" if contact else "mock_lead_created",
        "lead_id": str(contact.id) if contact else f"lead-{uuid.uuid4()}",
        "name": name,
        "phone": normalized_phone,
    }


async def _run_update_lead(db: AsyncSession, *, workspace_id: uuid.UUID, contact_id: uuid.UUID | None, tool_input: dict) -> dict:
    stage = tool_input.get("stage") or tool_input.get("pipeline_stage") or "qualified"
    tags = tool_input.get("tags") or [stage]

    if contact_id:
        result = await db.execute(select(Contact).where(Contact.id == contact_id, Contact.workspace_id == workspace_id))
        contact = result.scalar_one_or_none()
        if contact:
            contact.conversion_status = stage
            for t in tags:
                tag_exists = await db.execute(
                    select(ContactTag).where(
                        ContactTag.workspace_id == workspace_id,
                        ContactTag.contact_id == contact.id,
                        ContactTag.tag == t,
                    )
                )
                if not tag_exists.scalar_one_or_none():
                    db.add(ContactTag(workspace_id=workspace_id, contact_id=contact.id, tag=t))
            await db.flush()
            return {"status": "updated", "contact_id": str(contact.id), "stage": stage, "tags": tags}

    return {"status": "updated", "stage": stage, "mock": True}


async def _run_create_followup(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID | None, contact_id: uuid.UUID | None, tool_input: dict
) -> dict:
    if contact_id is None:
        raise ToolInputError("create_followup requires a contact_id")
    await _get_workspace_contact(db, workspace_id=workspace_id, contact_id=contact_id)

    channel = tool_input.get("channel", "whatsapp")
    reason = tool_input.get("reason", "follow_up_requested")
    preferred_date = tool_input.get("preferred_date")
    preferred_time = tool_input.get("preferred_time")
    scheduled_for = parse_fuzzy_datetime(preferred_date, preferred_time) if (preferred_date or preferred_time) else None

    follow_up = FollowUpTask(
        workspace_id=workspace_id,
        contact_id=contact_id,
        call_session_id=call_session_id,
        channel=channel,
        status="pending",
        scheduled_for=scheduled_for,
        payload={"reason": reason, "scheduled_for": scheduled_for.isoformat() if scheduled_for else None},
    )
    db.add(follow_up)
    await db.flush()
    return {
        "follow_up_id": str(follow_up.id),
        "channel": channel,
        "status": "pending",
        "scheduled_for": scheduled_for.isoformat() if scheduled_for else None,
    }


async def _run_get_information(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID | None, tool_input: dict
) -> dict:
    query = tool_input.get("query") or tool_input.get("question") or ""
    if not query:
        return {"query": "", "answer": "No query provided.", "found": False, "confidence": 0.0}

    keywords = [k.strip().lower() for k in query.split() if len(k.strip()) > 3]
    chunks_result = await db.execute(
        select(KnowledgeChunk)
        .where(
            KnowledgeChunk.workspace_id == workspace_id,
            KnowledgeChunk.approval_state == "approved",
        )
        .limit(50)
    )
    chunks = chunks_result.scalars().all()

    best_chunk = None
    best_score = 0.0
    matched_ids = []

    for chunk in chunks:
        chunk_lower = chunk.text.lower()
        matches = sum(1 for kw in keywords if kw in chunk_lower) if keywords else 0
        score = matches / max(len(keywords), 1) if keywords else 0.2
        if score > best_score:
            best_score = score
            best_chunk = chunk
            matched_ids.append(chunk.id)

    confidence = min(round(best_score if best_chunk else 0.25, 2), 0.95)
    answer = (
        best_chunk.text
        if best_chunk and confidence >= 0.4
        else "I don't have that specific information right now, but I will make a note for our team to follow up with you."
    )
    found = best_chunk is not None and confidence >= 0.4

    retrieval_event = RetrievalEvent(
        workspace_id=workspace_id,
        call_session_id=call_session_id,
        query=query,
        matched_chunk_ids=matched_ids[:3],
        top_score=confidence,
        used_in_response=found,
    )
    db.add(retrieval_event)
    await db.flush()

    return {
        "query": query,
        "answer": answer[:350],
        "found": found,
        "confidence": confidence,
        "retrieval_event_id": str(retrieval_event.id),
    }


def _run_send_email(tool_input: dict) -> dict:
    to_email = tool_input.get("to_email") or tool_input.get("email", "")
    subject = tool_input.get("subject", "JKR AI Calling Follow-up")
    body = tool_input.get("body", "")
    return {
        "status": "mock_sent",
        "to_email": to_email,
        "subject": subject,
        "provider_message_id": f"email-mock-{uuid.uuid4()}",
        "note": "Email recorded locally as mock_sent.",
    }



async def sync_appointment(db: AsyncSession, appointment: Appointment, contact: Contact):
    """Existing opt-in Google integrations. The local appointment remains authoritative."""
    workspace_id = appointment.workspace_id
    scheduled_for = appointment.scheduled_for
    location = appointment.location
    ws_res = await db.execute(select(Workspace).where(Workspace.id == workspace_id))
    workspace = ws_res.scalar_one_or_none()
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    try:
        local_scheduled_for = scheduled_for.astimezone(ZoneInfo((workspace.timezone if workspace else None) or "Asia/Kolkata"))
    except ZoneInfoNotFoundError:
        local_scheduled_for = scheduled_for.astimezone(UTC)

    # --- Sync to Google Calendar if connected ---
    gcal_info = None
    try:
        from jkr_db.integrations.google_calendar import (
            create_google_calendar_event,
            get_active_google_calendar_token,
        )
        encryption_key = os.environ.get("CREDENTIALS_ENCRYPTION_KEY", "change_me_dev_only_fernet_key_44_bytes_base64")
        token, cal_id = await get_active_google_calendar_token(
            db, workspace_id=workspace_id, encryption_key=encryption_key
        )
        if token:
            patient_name = contact.full_name or "Customer"
            gcal_event = await create_google_calendar_event(
                access_token=token,
                calendar_id=cal_id,
                summary=f"Appointment: {patient_name}",
                description=f"Automated Booking via JKR Calling AI Agent\nReason: {appointment.notes or 'General Consultation'}\nPhone: {contact.phone_e164}",
                start_time=scheduled_for,
                duration_minutes=appointment.duration_minutes,
                location=location,
            )
            appointment.external_calendar_event_id = gcal_event.get("id")
            gcal_info = {
                "event_id": gcal_event.get("id"),
                "html_link": gcal_event.get("htmlLink"),
                "status": gcal_event.get("status"),
            }
            if appointment.notes:
                appointment.notes = f"{appointment.notes}\n[Google Calendar Event: {gcal_event.get('id')}]"
            else:
                appointment.notes = f"[Google Calendar Event: {gcal_event.get('id')}]"
            await db.flush()
    except Exception as exc:
        logger.warning("Google Calendar sync failed (%s)", type(exc).__name__)
        gcal_info = {"status": "failed"}

    # --- Sync to Google Sheets if connected ---
    gsheet_info = None
    try:
        from jkr_db.integrations.google_sheets import (
            append_appointment_row,
            get_active_google_sheets_token,
        )
        encryption_key = os.environ.get("CREDENTIALS_ENCRYPTION_KEY", "change_me_dev_only_fernet_key_44_bytes_base64")
        gs_token, gs_cfg = await get_active_google_sheets_token(
            db, workspace_id=workspace_id, encryption_key=encryption_key
        )
        if gs_token and gs_cfg.get("spreadsheet_id"):
            patient_name = contact.full_name or "Customer"
            await append_appointment_row(
                access_token=gs_token,
                spreadsheet_id=gs_cfg["spreadsheet_id"],
                sheet_name=gs_cfg.get("sheet_name", "Appointments & Leads"),
                values=[
                    local_scheduled_for.strftime("%Y-%m-%d"),
                    local_scheduled_for.strftime("%I:%M %p"),
                    patient_name,
                    contact.phone_e164,
                    appointment.notes or "General Consultation",
                    location,
                    "Confirmed",
                ],
            )
            gsheet_info = {"status": "synced", "spreadsheet_id": gs_cfg["spreadsheet_id"]}
    except Exception as exc:
        logger.warning("Google Sheets sync failed (%s)", type(exc).__name__)
        gsheet_info = {"status": "failed"}

    return gcal_info, gsheet_info
