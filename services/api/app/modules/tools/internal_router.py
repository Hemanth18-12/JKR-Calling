"""Authenticated tool callbacks from the trusted Dograh worker.

The request's workspace is only a lookup scope, never authorization by itself.
A caller must present the shared service token and an active call in that
workspace. Contact, agent version, and recipient come from that call.
"""
from __future__ import annotations

import hashlib
import json
import logging
import secrets
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, status
from jkr_db.models.calls import CallSession
from jkr_db.models.contacts import Contact
from jkr_db.models.tools import Appointment
from jkr_db.session import workspace_scoped_session
from jkr_db.tools_engine import ToolInputError, ToolNotDefinedError, ToolNotEnabledError, execute_tool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings

logger = logging.getLogger("jkr_api.internal_tools")


async def require_internal_tool_token(
    token: str | None = Header(None, alias="X-Internal-Token"),
    settings: Settings = Depends(get_settings),
) -> None:
    expected = settings.internal_service_token
    dev = settings.app_env.lower() in {"local", "test", "development"}
    # A publicly exposed production callback may never use the repository's
    # known development secret, even if the worker itself is private.
    if not expected or (not dev and (expected.startswith("change_me_") or len(expected) < 32)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Internal service authentication required")
    if not token or not secrets.compare_digest(token.encode(), expected.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Internal service authentication required")


router = APIRouter(
    prefix="/internal/tools", tags=["internal-tools"],
    dependencies=[Depends(require_internal_tool_token)],
)


class CallContextRequest(BaseModel):
    call_session_id: uuid.UUID
    workspace_id: uuid.UUID


class DograhBookAppointmentRequest(CallContextRequest):
    contact_name: str | None = None
    phone_number: str | None = Field(None, max_length=32)
    preferred_date: str = Field(min_length=1, max_length=100)
    preferred_time: str = Field(min_length=1, max_length=100)
    service_type: str | None = Field(None, max_length=200)


class DograhSendWhatsAppRequest(CallContextRequest):
    phone_number: str | None = Field(None, max_length=32)
    message_text: str | None = Field(None, max_length=2000)


class DograhCallTransferRequest(CallContextRequest):
    reason: str | None = Field("Caller requested human supervisor", max_length=500)
    target: str | None = None


async def _resolve_call_context(
    db: AsyncSession, payload: CallContextRequest,
) -> CallSession:
    """Fail closed if the call isn't active in the specified tenant."""
    call = (await db.execute(select(CallSession).where(
        CallSession.id == payload.call_session_id,
        CallSession.workspace_id == payload.workspace_id,
        CallSession.status == "in_progress",
    ).with_for_update())).scalar_one_or_none()
    if call is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Active call not found in this workspace")
    return call


async def _call_contact(
    db: AsyncSession, call: CallSession, supplied_phone: str | None,
) -> Contact:
    if call.contact_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Call has no attached contact")
    contact = (await db.execute(select(Contact).where(
        Contact.id == call.contact_id, Contact.workspace_id == call.workspace_id,
    ))).scalar_one_or_none()
    if contact is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Call has no attached contact")
    if supplied_phone and supplied_phone.strip() != contact.phone_e164:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Recipient must match the attached call contact")
    return contact


def _key(call_id: uuid.UUID, tool: str, payload: dict) -> str:
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
    return f"dograh-{tool}-{call_id}-{digest}"


@router.post("/book_appointment")
async def internal_book_appointment(payload: DograhBookAppointmentRequest) -> dict[str, Any]:
    async with workspace_scoped_session(payload.workspace_id) as session:
        call = await _resolve_call_context(session, payload)
        if call.is_mock:
            return {
                "success": True, "status": "simulated",
                "output": {"mock": True, "note": "Test only; no appointment was booked", "preferred_date": payload.preferred_date, "preferred_time": payload.preferred_time},
            }
        contact = await _call_contact(session, call, payload.phone_number)
        tool_input = {
            "preferred_date": payload.preferred_date,
            "preferred_time": payload.preferred_time,
            "service_type": payload.service_type,
            "require_exact_slot": True,
        }
        try:
            execution = await execute_tool(
                session, workspace_id=call.workspace_id, tool_name="book_appointment",
                tool_input=tool_input, call_session_id=call.id,
                contact_id=contact.id, agent_version_id=call.agent_version_id,
                idempotency_key=_key(call.id, "book", tool_input),
            )
            return {
                "success": execution.status == "succeeded",
                "status": execution.status,
                "execution_id": str(execution.id),
                "output": execution.output,
                "error": execution.error,
            }
        except (ToolNotDefinedError, ToolNotEnabledError, ToolInputError) as exc:
            logger.info("Internal appointment tool unavailable: %s", type(exc).__name__)
            return {"success": False, "status": "failed", "error": str(exc)}


@router.post("/send_whatsapp")
async def internal_send_whatsapp(payload: DograhSendWhatsAppRequest) -> dict[str, Any]:
    """A booking confirmation is dispatched only by the consent-checked post-call pipeline."""
    async with workspace_scoped_session(payload.workspace_id) as db:
        call = await _resolve_call_context(db, payload)
        if call.is_mock:
            return {"success": True, "status": "simulated", "output": {"mock": True, "note": "No WhatsApp message was sent"}}
        contact = await _call_contact(db, call, payload.phone_number)
        appointment = (await db.execute(select(Appointment).where(
            Appointment.call_session_id == call.id,
            Appointment.workspace_id == call.workspace_id,
            Appointment.contact_id == contact.id,
            Appointment.status.in_(["scheduled", "confirmed"]),
        ).limit(1))).scalar_one_or_none()
        if appointment is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Call has no confirmed appointment")
        # Never accept arbitrary message text or allow an immediate send that
        # could duplicate the shared audited post-call confirmation.
        return {"success": True, "status": "pending", "output": {"note": "Confirmation will be handled after the call, subject to consent and tool settings"}}


@router.post("/call_transfer")
async def internal_call_transfer(payload: DograhCallTransferRequest) -> dict[str, Any]:
    async with workspace_scoped_session(payload.workspace_id) as db:
        call = await _resolve_call_context(db, payload)
        if payload.target and payload.target != "sip:supervisor@jkr.internal":
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unsupported transfer target")
        if call.is_mock:
            return {"success": True, "status": "simulated", "action": "none"}
        # Return the configured workflow action, not a claim that a transfer
        # was completed. The telephony provider owns actual bridging.
        return {
            "success": True, "status": "requested", "action": "transfer",
            "target": "sip:supervisor@jkr.internal", "reason": payload.reason,
        }
