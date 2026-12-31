"""Workspace-only Test Lab grants. These never modify customer consent."""
from __future__ import annotations

import hmac
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

import httpx
import phonenumbers
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from jkr_db.models.audit import AuditLog
from jkr_db.models.contacts import Contact, SuppressionEntry
from jkr_db.models.lab_destinations import LabDestination
from jkr_db.phone import InvalidPhoneNumberError, mask_for_display, normalize_e164
from jkr_messaging import get_redis
from pydantic import BaseModel, Field
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.deps import AuthContext, require_permission, workspace_db_for

router = APIRouter(prefix="/destinations")
permission = require_permission("calls:test")
scoped_db = workspace_db_for("calls:test")


class RequestCode(BaseModel):
    phone: str | None = Field(default=None, min_length=6, max_length=40)
    destination_id: UUID | None = None
    consent: Literal[True]


class CheckCode(BaseModel):
    code: str = Field(pattern=r"^[0-9]{6}$")


def phone_number(raw: str) -> str:
    if not re.fullmatch(r"\+[0-9 ()-]+", raw.strip()):
        raise HTTPException(422, "Include the country code, for example +91 followed by the mobile number.")
    try:
        return normalize_e164(raw.strip())
    except InvalidPhoneNumberError:
        raise HTTPException(422, "Check the country code and phone number.") from None


def configured(settings: Settings) -> bool:
    return bool(settings.testlab_verified_numbers_enabled and len(settings.testlab_otp_secret) >= 32
                and settings.twilio_auth_token and settings.testlab_sms_regions.strip()
                and re.fullmatch("AC[0-9a-fA-F]{32}", settings.twilio_account_sid)
                and re.fullmatch("MG[0-9a-fA-F]{32}", settings.testlab_sms_service_sid))


def _mac(key: str, value: str) -> str:
    return hmac.digest(key.encode(), value.encode(), "sha256").hex()


# Check every dimension before consuming any quota. One Redis operation across replicas.
_LIMIT = """
for i,key in ipairs(KEYS) do
    if tonumber(redis.call('GET',key) or 0) >= tonumber(ARGV[2*i-1]) then return 0 end
end
for i,key in ipairs(KEYS) do
    if redis.call('INCR',key) == 1 then redis.call('EXPIRE',key,ARGV[2*i]) end
end
return 1
"""


async def limit(redis, key: str, rules: list[tuple[str, int, int]]) -> None:
    keys = ["testlab:" + _mac(key, name) for name, _, _ in rules]
    args = [v for _, ceiling, seconds in rules for v in (ceiling, seconds)]
    try:
        allowed = await redis.eval(_LIMIT, len(keys), *keys, *args)
    except (RedisError, TimeoutError):
        raise HTTPException(503, "Test Lab safety checks are unavailable. Try again later.") from None
    if not allowed:
        raise HTTPException(429, "Too many requests. Wait at least a minute. Hourly limits also apply.")


async def authorize(db: AsyncSession, settings: Settings, workspace_id: UUID,
                    raw: str | None, destination_id: UUID | None) -> str:
    if (raw is None) == (destination_id is None):
        raise HTTPException(422, "Select one saved destination or enter one administrator-approved number.")
    phone = phone_number(raw) if raw is not None else None
    if phone and settings.is_authorized_test_number(phone):
        return phone
    if settings.testlab_verified_numbers_enabled:
        match = LabDestination.id == destination_id if destination_id else LabDestination.phone == phone
        # Hold a shared lock through admission so revoke cannot race the authorization decision.
        saved = await db.scalar(select(LabDestination.phone).where(
            LabDestination.workspace_id == workspace_id, match,
            LabDestination.state == "verified", LabDestination.verified_at.is_not(None),
        ).with_for_update(read=True))
        if saved:
            return saved
    if settings.authorized_test_numbers_list and not settings.authorized_test_numbers_valid:
        raise HTTPException(403, "Administrator list contains an invalid entry. Ask an admin to check every country code and remove wildcards, or use a verified destination.")
    raise HTTPException(403, "This number is not approved. Select a verified destination or ask your administrator.")


def audit(db, auth, row, event):
    db.add(AuditLog(workspace_id=auth.workspace_id, actor_user_id=auth.user.id,
                    action="testlab." + event, resource_type="test_destination", resource_id=str(row.id)))


def public(row):
    state = row.state
    if state == "pending" and row.expires_at <= datetime.now(UTC):
        state = "failed"
    return {"id": str(row.id), "masked": mask_for_display(row.phone), "state": state,
            "expires_at": row.expires_at.isoformat() if state == "pending" else None}


async def locked(db, auth, destination_id):
    row = await db.scalar(select(LabDestination).where(
        LabDestination.workspace_id == auth.workspace_id, LabDestination.id == destination_id,
    ).with_for_update())
    if not row:
        raise HTTPException(404, "Number removed or unavailable. Refresh the list.")
    return row


async def send_sms(settings, phone, code, workspace_id):
    async with httpx.AsyncClient(timeout=6, trust_env=False) as client:
        response = await client.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json",
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
            data={"To": phone, "MessagingServiceSid": settings.testlab_sms_service_sid,
                  "Body": f"JKR Calling test calls for workspace {str(workspace_id)[:8]}. Code {code} expires in 5 min. Never share this code. Ignore if unexpected."},
        )
        response.raise_for_status()
        if not response.json().get("sid"):
            raise ValueError("Missing message receipt")


def fail(row):
    row.state = "failed"
    row.digest = row.expires_at = None


def digest(settings, row, code):
    return _mac(settings.testlab_otp_secret,
                f"otp:{row.workspace_id}:{row.id}:{row.requester}:{row.phone}:{row.expires_at.timestamp()}:{code}")


@router.get("")
async def listing(auth: AuthContext = Depends(permission), db: AsyncSession = Depends(scoped_db),
                  settings: Settings = Depends(get_settings)):
    rows = await db.scalars(select(LabDestination).where(
        LabDestination.workspace_id == auth.workspace_id,
    ).order_by(LabDestination.created_at.desc()))
    return {"items": [public(row) for row in rows], "enabled": settings.testlab_verified_numbers_enabled,
            "can_send": configured(settings), "admin_list_invalid": bool(settings.authorized_test_numbers_list)
            and not settings.authorized_test_numbers_valid}


@router.post("")
async def request_code(payload: RequestCode, auth: AuthContext = Depends(permission),
                       db: AsyncSession = Depends(scoped_db), settings: Settings = Depends(get_settings)):
    if not configured(settings):
        raise HTTPException(503, "SMS verification is unavailable. Ask an administrator to enable Test Lab verification.")
    if (payload.phone is None) == (payload.destination_id is None):
        raise HTTPException(422, "Specify one number.")
    if payload.destination_id:
        existing = await locked(db, auth, payload.destination_id)
        if existing.requester != auth.user.id:
            raise HTTPException(403, "To request your own code, enter the number again.")
        phone = existing.phone
    else:
        phone = phone_number(payload.phone)
    region = phonenumbers.region_code_for_number(phonenumbers.parse(phone))
    if region not in {r.strip().upper() for r in settings.testlab_sms_regions.split(",")}:
        raise HTTPException(403, "SMS verification is unavailable for this country.")
    ws = auth.workspace_id
    if await db.scalar(select(SuppressionEntry.id).where(
        SuppressionEntry.workspace_id == ws, SuppressionEntry.phone_e164 == phone,
    )) or await db.scalar(select(Contact.id).where(
        Contact.workspace_id == ws, Contact.phone_e164 == phone,
        Contact.is_suppressed | Contact.consent_status.in_(["revoked", "opted_out", "denied"]),
    )):
        raise HTTPException(403, "This number is excluded from outbound contact.")
    row = await db.scalar(select(LabDestination).where(
        LabDestination.workspace_id == ws, LabDestination.phone == phone,
    ).with_for_update())
    if row and row.state == "verified":
        raise HTTPException(409, "Already verified. Choose this number from the saved list.")
    await limit(get_redis(), settings.testlab_otp_secret, [
        (f"cooldown:{phone}", 1, 60), (f"sms:{phone}", 3, 3600),
        (f"actor:{auth.user.id}", 6, 3600), (f"workspace:{ws}", 12, 3600), ("all-sms", 60, 3600),
    ])
    if row is None:
        row = LabDestination(workspace_id=ws, phone=phone, state="failed", requester=auth.user.id)
        db.add(row)
        await db.flush()
    row.requester = auth.user.id
    row.attempts = 0
    row.expires_at = datetime.now(UTC) + timedelta(minutes=5)
    row.state = "pending"
    code = f"{secrets.randbelow(1_000_000):06d}"
    row.digest = digest(settings, row, code)
    try:
        await send_sms(settings, phone, code, ws)
    except (httpx.HTTPError, ValueError, AttributeError):
        fail(row)
        audit(db, auth, row, "delivery_failed")
        return JSONResponse({"detail": "SMS dispatch failed. Check the number and retry after a minute."}, 502)
    audit(db, auth, row, "code_requested")
    return public(row)


@router.post("/{destination_id}/verify")
async def verify(destination_id: UUID, payload: CheckCode, auth: AuthContext = Depends(permission),
                 db: AsyncSession = Depends(scoped_db), settings: Settings = Depends(get_settings)):
    if not configured(settings):
        raise HTTPException(503, "Verification is disabled.")
    row = await locked(db, auth, destination_id)
    if row.state != "pending" or row.requester != auth.user.id:
        raise HTTPException(409, "No active code for this account. Request a new one.")
    # Return error responses normally so the transaction commits attempt counters and audit events.
    if row.expires_at <= datetime.now(UTC):
        fail(row)
        audit(db, auth, row, "expired")
        return JSONResponse({"detail": "Code expired. Request a new one."}, 410)
    if not hmac.compare_digest(row.digest, digest(settings, row, payload.code)):
        row.attempts += 1
        remaining = 5 - row.attempts
        if not remaining:
            fail(row)
        audit(db, auth, row, "incorrect_code" if remaining else "locked")
        message = f"Incorrect code. {remaining} attempts left." if remaining else "Attempt limit reached. Request another code."
        return JSONResponse({"detail": message}, 400)
    row.state = "verified"
    row.verified_at = datetime.now(UTC)
    row.digest = row.expires_at = None
    audit(db, auth, row, "verified")
    return public(row)


@router.delete("/{destination_id}")
async def revoke(destination_id: UUID, auth: AuthContext = Depends(permission),
                 db: AsyncSession = Depends(scoped_db)):
    row = await locked(db, auth, destination_id)
    audit(db, auth, row, "removed")
    await db.delete(row)
    return {"removed": True}
