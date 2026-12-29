"""Workspace calendar checks shared by manual and conversational bookings."""
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_db.models.tools import Appointment


async def lock_calendar(db: AsyncSession, workspace_id: UUID) -> None:
    # Serialize writers before reading availability. The transaction owns
    # the lock through commit or rollback, including when no rows exist.
    key = int.from_bytes(workspace_id.bytes[:8], "big", signed=True)
    await db.execute(select(func.pg_advisory_xact_lock(key)))


async def slot_available(
    db: AsyncSession, workspace_id: UUID, slot: datetime, minutes: int = 30,
    *, exclude: UUID | None = None,
) -> bool:
    if slot.utcoffset() is None or minutes <= 0:
        raise ValueError("An aware timestamp and positive duration are required")
    start = slot.astimezone(UTC)
    query = select(Appointment.id).where(
        Appointment.workspace_id == workspace_id,
        Appointment.status.in_(("scheduled", "confirmed", "rescheduled")),
        Appointment.scheduled_for < start + timedelta(minutes=minutes),
        Appointment.scheduled_for + Appointment.duration_minutes * timedelta(minutes=1) > start,
    )
    if exclude:
        query = query.where(Appointment.id != exclude)
    return await db.scalar(query.limit(1)) is None
