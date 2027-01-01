"""Process committed appointment notifications under tenant RLS."""
import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime

from sqlalchemy import or_, select
from jkr_db.tools_engine import ToolNotDefinedError, ToolNotEnabledError, ToolInputError

from app.config import Settings
from jkr_db.appointment_notifications import (
    APPOINTMENT_PURPOSES, SANDBOX, sandbox_age, send_appointment_confirmation, utc_slot,
)
from jkr_db.models.calls import CallSession
from jkr_db.models.agents import ToolDefinition
from jkr_db.models.contacts import ConsentEvent, Contact
from jkr_db.models.tenancy import Workspace
from jkr_db.models.tools import Appointment, FollowUpTask, Message
from jkr_db.session import get_session, workspace_scoped_session

logger = logging.getLogger(__name__)


def status_url(settings: Settings, workspace_id: uuid.UUID, task_id: uuid.UUID) -> str:
    base = settings.effective_public_webhook_base_url.rstrip("/")
    return f"{base}/api/v1/appointments/whatsapp/status/{workspace_id}/{task_id}"


async def queue_map(db, call: CallSession, branch: str) -> None:
    """Serialize on the parent row. Only a branch name enters the task."""
    from app.modules.agents.business import Branch

    choices = (call.state.get("business_profile") or {}).get("branches", [])
    match = [b for b in choices if b.get("name") == branch]
    if len(match) != 1 or call.is_mock or not call.contact_id:
        return
    try:
        if not Branch.model_validate(match[0]).maps_url:
            return
    except ValueError:
        return
    await db.execute(select(CallSession.id).where(
        CallSession.workspace_id == call.workspace_id, CallSession.id == call.id
    ).with_for_update())
    exists = await db.scalar(select(FollowUpTask.id).where(
        FollowUpTask.workspace_id == call.workspace_id, FollowUpTask.call_session_id == call.id,
        FollowUpTask.payload["outcome_category"].as_string() == "requested_map",
        FollowUpTask.payload["branch"].as_string() == branch,
    ).limit(1))
    if not exists:
        db.add(FollowUpTask(workspace_id=call.workspace_id, call_session_id=call.id, contact_id=call.contact_id,
                            channel="whatsapp", status="pending", payload={
                                "outcome_category": "requested_map", "branch": branch, "delivery_status": "queued",
                            }))
        await db.flush()


async def claim(workspace_id: uuid.UUID) -> uuid.UUID | None:
    # Persist the claim before external I/O. An interrupted send requires
    # reconciliation, since the provider may already have accepted it.
    scope = []
    if os.getenv("TWILIO_WHATSAPP_FROM", "").strip().removeprefix("whatsapp:") == SANDBOX:
        recipient = os.getenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "").strip()
        now = datetime.now(UTC)
        age = sandbox_age(recipient, now)
        if age is None:
            return None
        # A Sandbox test must leave other contacts and pre-join jobs untouched.
        scope = [
            FollowUpTask.created_at >= now - age,
            FollowUpTask.contact_id.in_(select(Contact.id).where(
                Contact.workspace_id == workspace_id, Contact.phone_e164 == recipient,
            )),
        ]
    async with workspace_scoped_session(workspace_id) as db:
        task = await db.scalar(select(FollowUpTask).where(
            *scope,
            FollowUpTask.workspace_id == workspace_id,
            FollowUpTask.channel == "whatsapp",
            FollowUpTask.status == "pending",
            FollowUpTask.payload["outcome_category"].as_string().in_(
                ["appointment_booked", "appointment_rescheduled", "appointment_cancelled", "appointment_reminder", "requested_map"]
            ),
            or_(FollowUpTask.scheduled_for.is_(None), FollowUpTask.scheduled_for <= datetime.now(UTC)),
            FollowUpTask.payload["delivery_status"].as_string() == "queued",
        ).order_by(FollowUpTask.created_at).limit(1).with_for_update(skip_locked=True))
        if task is None:
            return None
        task.payload = {**task.payload, "delivery_status": "sending"}
        return task.id


async def submit(settings: Settings, workspace_id: uuid.UUID, task_id: uuid.UUID) -> None:
    async with workspace_scoped_session(workspace_id) as db:
        task = await db.scalar(select(FollowUpTask).where(
            FollowUpTask.workspace_id == workspace_id, FollowUpTask.id == task_id,
        ).with_for_update())
        if not task or task.payload.get("delivery_status") != "sending":
            return
        is_map = task.payload.get("outcome_category") == "requested_map"
        if not is_map:
            appointment_id = task.payload.get("appointment_id")
            action = task.payload.get("outcome_category", "appointment_booked").removeprefix("appointment_")
            active = {"booked": ["scheduled", "confirmed"], "cancelled": ["cancelled"],
                      "rescheduled": ["rescheduled"], "reminder": ["scheduled", "confirmed", "rescheduled"]}
            target = Appointment.id == uuid.UUID(appointment_id) if appointment_id else False
            appointment = await db.scalar(select(Appointment).where(
                target,
                Appointment.workspace_id == workspace_id,
                Appointment.contact_id == task.contact_id,
                Appointment.call_session_id == task.call_session_id,
                Appointment.status.in_(active.get(action, [])),
                Appointment.scheduled_for > datetime.now(UTC),
            ).order_by(Appointment.created_at.desc()).limit(1).with_for_update())
            if (not appointment or task.payload.get("appointment_id") != str(appointment.id)
                    or (task.payload.get("slot") and task.payload["slot"] != utc_slot(appointment.scheduled_for).isoformat())):
                task.status = "failed"
                task.payload = {**task.payload, "delivery_status": "failed", "error": "No active appointment"}
                return
            # Hold before consuming the booking idempotency key. The tool also
            # checks fresh consent and suppression at submission time.
            if action == "booked":
                now = datetime.now(UTC)
                contact = await db.scalar(select(Contact).where(
                    Contact.workspace_id == workspace_id, Contact.id == task.contact_id,
                ).with_for_update())
                if not contact or not contact.phone_e164:
                    task.status = "failed"
                    task.payload = {**task.payload, "delivery_status": "failed", "error": "Missing recipient"}
                    return
                opted_in = await db.scalar(select(ConsentEvent.id).where(
                    ConsentEvent.workspace_id == workspace_id, ConsentEvent.contact_id == task.contact_id,
                    ConsentEvent.source == "whatsapp_opt_in", ConsentEvent.purpose.in_(APPOINTMENT_PURPOSES),
                    ConsentEvent.granted_at <= now, ConsentEvent.revoked_at.is_(None),
                    or_(ConsentEvent.expires_at.is_(None), ConsentEvent.expires_at > now),
                ).limit(1))
                if not opted_in and await db.scalar(select(ToolDefinition.is_enabled).where(
                    ToolDefinition.workspace_id == workspace_id, ToolDefinition.name == "send_whatsapp",
                )):
                    task.status = "failed"
                    task.payload = {**task.payload, "delivery_status": "awaiting_consent",
                                    "error": "Record an explicit WhatsApp appointment opt-in in Contacts"}
                    return
        agent = None
        if task.call_session_id:
            call = await db.scalar(select(CallSession).where(
                CallSession.workspace_id == workspace_id, CallSession.id == task.call_session_id,
            ))
            if not call or call.is_mock:
                task.status = "failed"
                task.payload = {**task.payload, "delivery_status": "failed", "error": "Invalid call"}
                return
            agent = call.agent_version_id
        url = status_url(settings, workspace_id, task_id)
        try:
            if not url.startswith("https://"):
                raise ValueError("HTTPS callback required")
            if is_map:
                from jkr_db.tools_engine import execute_tool
                execution = await execute_tool(
                    db, workspace_id=workspace_id, call_session_id=task.call_session_id, contact_id=task.contact_id,
                    agent_version_id=agent, tool_name="send_whatsapp", idempotency_key=f"map-{task.id}",
                    tool_input={"map_task": str(task.id), "callback_url": url},
                )
            else:
                execution = await send_appointment_confirmation(
                    db, appointment=appointment, agent_version_id=agent, callback_url=url,
                    task_id=task.id,
                )
            output = execution.output or {}
            delivery = output.get("status", "failed")
            error = output.get("error") or execution.error
        except (ToolNotDefinedError, ToolNotEnabledError):
            delivery, error, output = "failed", "Notification could not be submitted", {"reason": "whatsapp_tool_disabled"}
        except ToolInputError:
            delivery, error, output = "failed", "Recipient or appointment could not be verified", {}
        except ValueError:
            delivery, error, output = "failed", "Check the appointment and HTTPS callback configuration", {}
        except Exception as exc:
            logger.warning("Appointment notification failed (%s)", type(exc).__name__)
            delivery, error, output = "failed", "Notification could not be submitted", {}
        task.status = "failed" if delivery == "failed" else "sent" if delivery in {"sent", "delivered"} else "pending"
        task.payload = {**task.payload, "delivery_status": delivery,
                        "provider_message_id": output.get("provider_message_id"), "error": error,
                        "failure_category": output.get("reason")}


async def run(settings: Settings) -> None:
    if settings.whatsapp_provider != "twilio":
        logger.warning("Appointment worker requires WHATSAPP_PROVIDER=twilio")
        return
    while True:
        try:
            async with get_session() as db:
                workspaces = (await db.scalars(select(Workspace.id))).all()
            for workspace_id in workspaces:
                task_id = await claim(workspace_id)
                if task_id:
                    await submit(settings, workspace_id, task_id)
        except Exception as exc:
            logger.warning("Appointment notification worker failed (%s)", type(exc).__name__)
        await asyncio.sleep(10)


async def update_delivery(workspace_id: uuid.UUID, task_id: uuid.UUID, sid: str, status: str) -> None:
    mapped = {"accepted": "submitted", "queued": "submitted", "sending": "submitted",
              "sent": "sent", "delivered": "delivered", "read": "delivered",
              "undelivered": "failed", "failed": "failed", "canceled": "failed"}.get(status)
    if not mapped or not sid:
        return
    async with workspace_scoped_session(workspace_id) as db:
        task = await db.scalar(select(FollowUpTask).where(
            FollowUpTask.workspace_id == workspace_id, FollowUpTask.id == task_id,
            # Lock before checking SID. A fast webhook can arrive while submit
            # still holds this row with the new provider ID uncommitted.
            FollowUpTask.channel == "whatsapp",
        ).with_for_update())
        if not task or task.payload.get("provider_message_id") != sid:
            return
        if task.payload.get("delivery_status") in {"delivered", "failed"}:
            return
        if mapped == "submitted" and task.payload.get("delivery_status") == "sent":
            return
        message = await db.scalar(select(Message).where(
            Message.workspace_id == workspace_id, Message.contact_id == task.contact_id,
            Message.channel == "whatsapp", Message.provider_message_id == sid,
        ))
        if not message:
            return
        message.status = mapped
        if mapped in {"sent", "delivered"} and not message.sent_at:
            message.sent_at = datetime.now(UTC)
        task.payload = {**task.payload, "delivery_status": mapped}
        task.status = "failed" if mapped == "failed" else "pending" if mapped == "submitted" else "sent"
