"""Fictional contact profile, history and export checks in a rolled-back transaction."""
import csv
import io
import os
from uuid import uuid4

import pytest
from fastapi import HTTPException
from jkr_db.models.agents import Agent
from jkr_db.models.contacts import Contact, SuppressionEntry
from jkr_db.models.tenancy import Organization, Workspace
from jkr_db.models.tools import Message
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.modules.contacts.profile import read_profile, update_profile
from app.modules.contacts.schemas import ContactImport, ProfileEdit
from app.modules.contacts.importer import import_contacts, parse_contacts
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
            db.add(SuppressionEntry(workspace_id=workspace_id, phone_e164="+12025550155", reason="manual_block"))
            await db.flush()
            upload = ContactImport(
                csv_text="full_name,phone,preferred_language\nSame,+12025550143,hi-IN\nBlocked,+12025550155,te-IN\nRepeat,+1 202-555-0155,",
                authorized=False,
            )
            with pytest.raises(HTTPException):
                await import_contacts(db, workspace_id, upload)
            upload.authorized = True
            assert await import_contacts(db, workspace_id, upload) == {"added": 1, "duplicates": 2}
            assert await import_contacts(db, workspace_id, upload) == {"added": 0, "duplicates": 3}
            imported = await db.scalar(select(Contact).where(Contact.phone_e164 == "+12025550155"))
            assert imported.is_suppressed and imported.consent_status == "none"
            assert imported.full_name == "Blocked"
            await db.rollback()
    finally:
        await engine.dispose()

@pytest.mark.parametrize("source", [
    "full_name,phone,consent_status\nA,+12025550143,granted",
    "full_name,phone,phone\nA,+12025550143,+12025550144",
    "name,phone\nA,+12025550143",
    "full_name,phone\nA,private",
    "full_name,phone,preferred_language\nA,+12025550143,en-GB",
    "full_name,phone\n" + "A,+12025550143\n" * 201,
])
def test_import_rejects_unsupported_or_invalid_data(source):
    with pytest.raises(HTTPException) as error:
        parse_contacts(source)
    assert error.value.status_code == 422 and "private" not in error.value.detail


def test_import_requires_create_permission_before_opening_session():
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.deps import with_workspace
    from app.modules.contacts.router import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[with_workspace] = lambda: SimpleNamespace(
        user=SimpleNamespace(is_platform_super_admin=False), workspace_id=uuid4(), permissions={"contacts:view"},
    )
    with TestClient(app) as client:
        result = client.post("/contacts/import/csv", json={
            "authorized": True, "csv_text": "full_name,phone\nFixture,+12025550143",
        })
        assert result.status_code == 403
