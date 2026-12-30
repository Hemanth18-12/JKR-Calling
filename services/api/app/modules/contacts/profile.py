"""Purpose-limited contact history. Never return raw message bodies or tool payloads."""
from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from jkr_db.models.agents import Agent
from jkr_db.models.calls import CallSession
from jkr_db.models.contacts import Contact, ContactField
from jkr_db.models.tools import Appointment, FollowUpTask, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .schemas import Activity, ProfileEdit, ProfileOut
from .service import get_contact

_FIELDS = ("crm.notes", "crm.interests", "crm.assigned_agent_id")


async def _fields(db, workspace_id, contact_id):
    result = await db.scalars(select(ContactField).where(
        ContactField.workspace_id == workspace_id, ContactField.contact_id == contact_id,
        ContactField.key.in_(_FIELDS),
    ))
    return {field.key: field for field in result}


async def _history(db, workspace_id, contact_id):
    items = []
    for kind, model in (("call", CallSession), ("appointment", Appointment),
                        ("message", Message), ("follow_up", FollowUpTask)):
        columns = [model.id, model.status, model.created_at]
        if model is CallSession:
            columns.extend([model.direction.label("channel"), model.is_mock])
        if model in (Appointment, FollowUpTask):
            columns.append(model.scheduled_for)
        if model in (Message, FollowUpTask):
            columns.append(model.channel)
        result = await db.execute(select(*columns).where(
            model.workspace_id == workspace_id, model.contact_id == contact_id,
        ).order_by(model.created_at.desc()).limit(20))
        items.extend(Activity(kind=kind, **row) for row in result.mappings())
    return sorted(items, key=lambda i: i.created_at, reverse=True)


async def read_profile(db: AsyncSession, *, workspace_id: UUID, contact_id: UUID,
                       include_history: bool, can_edit: bool) -> ProfileOut:
    contact = await get_contact(db, workspace_id=workspace_id, contact_id=contact_id)
    values = {k: field.value for k, field in (await _fields(db, workspace_id, contact_id)).items()}
    return ProfileOut(
        notes=values.get("crm.notes", ""), interests=values.get("crm.interests", ""),
        assigned_agent_id=values.get("crm.assigned_agent_id") or None,
        next_callback_at=contact.next_callback_at if include_history else None,
        history=await _history(db, workspace_id, contact_id) if include_history else None,
        can_edit=can_edit,
    )


async def update_profile(db: AsyncSession, *, workspace_id: UUID, contact_id: UUID, data: ProfileEdit):
    contact = await db.scalar(select(Contact).where(
        Contact.workspace_id == workspace_id, Contact.id == contact_id,
    ).with_for_update())
    if contact is None:
        raise HTTPException(404, "Contact not found")
    if data.assigned_agent_id is not None and not await db.scalar(select(Agent.id).where(
        Agent.workspace_id == workspace_id, Agent.id == data.assigned_agent_id, Agent.status != "archived",
    )):
        raise HTTPException(422, "Choose an available agent from this workspace")
    fields = await _fields(db, workspace_id, contact_id)
    for key, value in zip(_FIELDS, (data.notes, data.interests, str(data.assigned_agent_id or "")), strict=True):
        if key in fields:
            fields[key].value = value
        elif value:
            db.add(ContactField(workspace_id=workspace_id, contact_id=contact_id, key=key, value=value))
    # Manual labels never grant consent, remove suppression, book or schedule a call.
    if data.conversion_status is not None:
        contact.conversion_status = data.conversion_status
    contact.preferred_language = data.preferred_language
    await db.flush()
    return contact
