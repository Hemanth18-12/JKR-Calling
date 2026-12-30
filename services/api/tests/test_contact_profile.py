"""Fictional contact profile, history and export checks in a rolled-back transaction."""
import csv
import io
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from jkr_db.models.agents import Agent
from jkr_db.models.contacts import Contact
from jkr_db.models.tenancy import Organization, Workspace
from jkr_db.models.tools import Message
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.modules.contacts.profile import read_profile, update_profile
from app.modules.contacts.schemas import ProfileEdit
from app.modules.contacts.service import export_contacts_csv

DATA = dict(notes="Follow up in May", interests="Samples", assigned_agent_id=None,
            preferred_language="te-en-IN", conversion_status="warm")


@pytest.mark.parametrize("invalid", [
    {"conversion_status": "suppressed"}, {"is_suppressed": False}, {"consent_status": "granted"},
    {"preferred_language": "en-US"}, {"notes": "x" * 1001}, {"next_callback_at": "2030-04-04"},
])
def test_profile_edits_cannot_trigger_actions(invalid):
    with pytest.raises(ValidationError):
        ProfileEdit(**(DATA | invalid))


@pytest.mark.asyncio
async def test_profile_and_history_isolation_and_masked_export():
    url = os.environ.get("JKR_TEST_DATABASE_URL")
    if not url or make_url(url).host != "127.0.0.1":
        pytest.skip("Requires explicit disposable local PostgreSQL")
    engine = create_async_engine(url)
    try:
        async with AsyncSession(engine) as db:
            org = Organization(name="CRM fixture")
            db.add(org)
            await db.flush()
            workspace_id = uuid4()
            db.add(Workspace(id=workspace_id, organization_id=org.id, slug=str(workspace_id), name="CRM"))
            await db.flush()
            await db.execute(text(f"SET LOCAL app.current_workspace_id = '{workspace_id}'"))
            contact = Contact(workspace_id=workspace_id, full_name=' =2+2', phone_e164="+12025550143", is_suppressed=True)
            agent = Agent(workspace_id=workspace_id, name="Fixture", business_identity="Fixture")
            db.add_all([contact, agent])
            await db.flush()
            db.add(Message(workspace_id=workspace_id, contact_id=contact.id, body="private body",
                           channel="whatsapp", direction="outbound", status="submitted"))
            keys = dict(workspace_id=workspace_id, contact_id=contact.id)
            with pytest.raises(HTTPException) as err:
                await update_profile(db, **keys, data=ProfileEdit(**(DATA | {"assigned_agent_id": uuid4()})))
            assert err.value.status_code == 422
            await update_profile(db, **keys, data=ProfileEdit(**(DATA | {"assigned_agent_id": agent.id})))
            assert contact.is_suppressed and contact.consent_status == "none"
            assert contact.conversion_status == "warm"
            read = await read_profile(db, **keys, include_history=True, can_edit=True)
            assert read.notes == DATA["notes"] and read.assigned_agent_id == agent.id
            assert read.history[0].status == "submitted"
            assert "private body" not in read.model_dump_json()
            assert (await read_profile(db, **keys, include_history=False, can_edit=False)).history is None
            with pytest.raises(HTTPException) as err:
                await read_profile(db, workspace_id=uuid4(), contact_id=contact.id, include_history=True, can_edit=True)
            assert err.value.status_code == 404
            masked = await export_contacts_csv(db, workspace_id=workspace_id)
            assert contact.phone_e164 not in masked
            assert list(csv.reader(io.StringIO(masked)))[1][1] == "' =2+2"
            assert contact.phone_e164 in await export_contacts_csv(db, workspace_id=workspace_id, unmasked=True)
            await db.rollback()
    finally:
        await engine.dispose()
