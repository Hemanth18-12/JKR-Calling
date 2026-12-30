"""Bounded contact import without consent, updates, messages or dispatch."""
import csv
import io
from uuid import UUID

from fastapi import HTTPException
from jkr_db.enums import LanguageCode
from jkr_db.models.contacts import Contact, SuppressionEntry
from jkr_db.phone import InvalidPhoneNumberError, normalize_e164
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .schemas import ContactImport

_REQUIRED = {"full_name", "phone"}
_OPTIONAL = {"preferred_language", "lead_source"}


def parse_contacts(source: str) -> list[dict]:
    reader = csv.reader(io.StringIO(source.lstrip("\ufeff"), newline=""), strict=True)
    try:
        header = [cell.strip() for cell in next(reader, [])]
        if len(header) != len(set(header)) or not _REQUIRED <= set(header) <= _REQUIRED | _OPTIONAL:
            raise HTTPException(422, "Use full_name,phone with optional preferred_language,lead_source columns.")
        contacts = []
        for row in reader:
            if not row:
                continue
            if len(contacts) >= 200:
                raise HTTPException(422, "Import up to 200 contacts at a time.")
            if len(row) != len(header) or any("\x00" in value for value in row):
                raise HTTPException(422, f"Check the columns on row {reader.line_num}.")
            values = dict(zip(header, (v.strip() for v in row), strict=True))
            language = values.get("preferred_language")
            if (not 1 <= len(values["full_name"]) <= 200 or len(values["phone"]) > 32
                    or len(values.get("lead_source", "")) > 100 or (language and language not in LanguageCode)):
                raise HTTPException(422, f"Check the name, phone, source or language on row {reader.line_num}.")
            try:
                phone = normalize_e164(values["phone"])
            except InvalidPhoneNumberError:
                raise HTTPException(422, f"Check the phone number on row {reader.line_num}.") from None
            contacts.append(dict(full_name=values["full_name"], phone_e164=phone,
                                 preferred_language=language or None, lead_source=values.get("lead_source") or None))
        if not contacts:
            raise HTTPException(422, "Add at least one row below the header.")
        return contacts
    except csv.Error:
        raise HTTPException(422, f"Malformed CSV near row {reader.line_num}.") from None


async def import_contacts(db: AsyncSession, workspace_id: UUID, data: ContactImport) -> dict:
    if not data.authorized:
        raise HTTPException(422, "Confirm you are authorized to add these contacts.")
    rows = parse_contacts(data.csv_text)
    suppressed = set(await db.scalars(select(SuppressionEntry.phone_e164).where(
        SuppressionEntry.workspace_id == workspace_id,
        SuppressionEntry.phone_e164.in_([row["phone_e164"] for row in rows]),
    )))
    values = [dict(row, workspace_id=workspace_id, consent_status="none", is_suppressed=row["phone_e164"] in suppressed)
              for row in rows]
    result = await db.scalars(insert(Contact).values(values).on_conflict_do_nothing(
        constraint="uq_contact_workspace_phone",
    ).returning(Contact.id))
    added = len(result.all())
    return {"added": added, "duplicates": len(rows) - added}
