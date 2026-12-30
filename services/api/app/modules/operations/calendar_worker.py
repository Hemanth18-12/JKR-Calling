"""Post-commit export of voice bookings. An ambiguous claim is never automatically replayed."""
import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from jkr_db.models.calls import CallEvent, CallSession
from jkr_db.models.contacts import Contact
from jkr_db.models.tenancy import Workspace
from jkr_db.models.tools import Appointment
from jkr_db.session import get_session, workspace_scoped_session
from jkr_db.tools_engine import sync_appointment

logger = logging.getLogger(__name__)


async def process_one(workspace_id: uuid.UUID) -> bool:
    async with workspace_scoped_session(workspace_id) as db:
        task = await db.scalar(select(CallEvent).where(
            CallEvent.workspace_id == workspace_id, CallEvent.event_type == "appointment_sync_pending",
        ).order_by(CallEvent.created_at).limit(1).with_for_update(skip_locked=True))
        if not task:
            return False
        task.event_type = "appointment_sync_sending"
        task_id = task.id

    async with workspace_scoped_session(workspace_id) as db:
        task = await db.get(CallEvent, task_id, with_for_update=True)
        if not task or task.event_type != "appointment_sync_sending":
            return False
        appointment = await db.scalar(select(Appointment).join(
            CallSession, CallSession.id == Appointment.call_session_id
        ).where(
            Appointment.workspace_id == workspace_id, CallSession.workspace_id == workspace_id,
            CallSession.id == task.call_session_id, CallSession.is_mock.is_(False),
            CallSession.contact_id == Appointment.contact_id,
            Appointment.id == uuid.UUID(task.payload["appointment_id"]),
            Appointment.status.in_(["scheduled", "confirmed"]),
            Appointment.scheduled_for == datetime.fromisoformat(task.payload["slot"]),
            Appointment.scheduled_for > datetime.now(UTC),
        ).with_for_update(of=Appointment))
        contact = await db.get(Contact, appointment.contact_id) if appointment else None
        if not appointment or not contact or contact.workspace_id != workspace_id:
            task.event_type = "appointment_sync_skipped"
            return True
        calendar, sheets = await sync_appointment(db, appointment, contact)
        task.payload = {**task.payload, "calendar": (calendar or {}).get("status", "unavailable"),
                        "sheets": (sheets or {}).get("status", "unavailable")}
        task.event_type = "appointment_sync_checked"
        return True


async def run() -> None:
    while True:
        try:
            async with get_session() as db:
                workspaces = list(await db.scalars(select(Workspace.id)))
            for workspace_id in workspaces:
                try:
                    await process_one(workspace_id)
                except Exception as exc:
                    logger.warning("Calendar export needs review (%s)", type(exc).__name__)
        except Exception as exc:
            logger.warning("Calendar queue unavailable (%s)", type(exc).__name__)
        await asyncio.sleep(10)
