from __future__ import annotations

import re
import uuid

import httpx
from fastapi import HTTPException, status
from jkr_db.models.agents import Agent
from jkr_db.models.calls import CallEvent, CallLatencyMetric, CallOutcome, CallRecording, CallSession, CallTurn
from jkr_db.models.calls import InterruptionEvent as InterruptionEventModel
from jkr_db.models.contacts import Contact
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings


import logging

logger = logging.getLogger(__name__)


def _headers(settings: Settings) -> dict:
    return {"X-Internal-Token": settings.internal_service_token}


async def _post_to_voice_worker(
    settings: Settings,
    path: str,
    payload: dict,
    timeout: float = 30.0,
) -> dict:
    async with httpx.AsyncClient(base_url=settings.voice_worker_base_url, timeout=timeout) as client:
        try:
            response = await client.post(
                path,
                json=payload,
                headers=_headers(settings),
            )
        except httpx.ConnectError as exc:
            # Self-healing auto-spawn for localhost/Render container
            from app.voice_worker_supervisor import ensure_voice_worker_running
            spawned = await ensure_voice_worker_running(settings)
            if spawned:
                try:
                    response = await client.post(
                        path,
                        json=payload,
                        headers=_headers(settings),
                    )
                except httpx.ConnectError:
                    raise HTTPException(
                        status.HTTP_503_SERVICE_UNAVAILABLE, "voice-worker is not reachable — is it running?"
                    ) from exc
            else:
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE, "voice-worker is not reachable — is it running?"
                ) from exc

    if response.status_code >= 400:
        try:
            detail = response.json().get("detail", "voice-worker error")
        except ValueError:
            detail = response.text[:200] or "voice-worker error"
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail)
    return response.json()


async def start_test_call(
    db: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    agent_id: uuid.UUID,
    contact_name: str | None,
    contact_id: uuid.UUID | None = None,
    phone_e164: str | None = None,
) -> dict:
    from app.modules.coins.service import check_call_allowed
    allowed, balance, reason = await check_call_allowed(db, workspace_id=workspace_id)
    if not allowed:
        raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, reason)

    agent_result = await db.execute(select(Agent).where(Agent.id == agent_id, Agent.workspace_id == workspace_id))
    if agent_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")

    # A text simulation must never select an unrelated contact or create
    # a real-looking fallback customer. Only resolve explicitly supplied IDs
    # or numbers already present in this workspace.
    phone_e164 = (phone_e164 or "").strip() or None
    if phone_e164 and not re.fullmatch(r"\+[1-9]\d{7,14}", phone_e164):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Test phone must use E.164 format")
    resolved_contact_id = None
    if contact_id is not None or phone_e164 is not None:
        query = select(Contact).where(Contact.workspace_id == workspace_id)
        if contact_id is not None:
            query = query.where(Contact.id == contact_id)
        else:
            query = query.where(Contact.phone_e164 == phone_e164)
        contact = (await db.execute(query)).scalar_one_or_none()
        if contact_id is not None and contact is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Contact not found in this workspace")
        if contact is not None:
            if phone_e164 and phone_e164 != contact.phone_e164:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Test phone does not match the selected contact")
            resolved_contact_id = contact.id

    payload = {
        "workspace_id": str(workspace_id),
        "agent_id": str(agent_id),
        "contact_name": contact_name,
        "contact_id": str(resolved_contact_id) if resolved_contact_id else None,
        "phone_e164": phone_e164,
    }

    return await _post_to_voice_worker(settings, "/sessions", payload, timeout=30.0)


async def submit_user_turn(
    db: AsyncSession, *, settings: Settings, workspace_id: uuid.UUID, call_id: uuid.UUID, text: str
) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    return await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/user-turn",
        {"workspace_id": str(workspace_id), "text": text},
        timeout=30.0,
    )


async def end_call(db: AsyncSession, *, settings: Settings, workspace_id: uuid.UUID, call_id: uuid.UUID) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    res_data = await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/end",
        {"workspace_id": str(workspace_id)},
        timeout=30.0,
    )
    try:
        from jkr_db.pipeline import run_post_call_pipeline
        await run_post_call_pipeline(
            db, workspace_id=workspace_id, call_id=call_id,
            encryption_key=settings.credentials_encryption_key,
        )
    except Exception as exc:
        logger.exception("run_post_call_pipeline failed for call %s: %s", call_id, exc)
    return res_data


async def list_calls(db: AsyncSession, *, workspace_id: uuid.UUID, status_filter: str | None = None) -> list[dict]:
    query = (
        select(CallSession, Contact.full_name, CallOutcome.category)
        .outerjoin(Contact, Contact.id == CallSession.contact_id)
        .outerjoin(CallOutcome, CallOutcome.call_session_id == CallSession.id)
        .where(CallSession.workspace_id == workspace_id)
        .order_by(CallSession.started_at.desc().nullslast(), CallSession.id.desc())
    )
    if status_filter:
        query = query.where(CallSession.status == status_filter)
    result = await db.execute(query)
    return [
        {
            "call_id": cs.id, "status": cs.status, "direction": cs.direction, "contact_name": contact_name,
            "outcome_category": outcome_category, "started_at": cs.started_at, "duration_seconds": cs.duration_seconds,
            "is_mock": cs.is_mock, "campaign_id": cs.campaign_id,
        }
        for cs, contact_name, outcome_category in result.all()
    ]


async def get_call_detail(db: AsyncSession, *, workspace_id: uuid.UUID, call_id: uuid.UUID) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    call_session = session_result.scalar_one_or_none()
    if call_session is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    turns_result = await db.execute(
        select(CallTurn).where(CallTurn.call_session_id == call_id).order_by(CallTurn.sequence_index)
    )
    interruptions_result = await db.execute(
        select(InterruptionEventModel).where(InterruptionEventModel.call_session_id == call_id).order_by(InterruptionEventModel.occurred_at)
    )
    latency_result = await db.execute(
        select(CallLatencyMetric).where(CallLatencyMetric.call_session_id == call_id).order_by(CallLatencyMetric.recorded_at)
    )
    outcome_result = await db.execute(select(CallOutcome).where(CallOutcome.call_session_id == call_id))
    timing_result = await db.execute(
        select(CallEvent.payload).where(
            CallEvent.workspace_id == workspace_id, CallEvent.call_session_id == call_id,
            CallEvent.event_type == "voice_timing",
        ).order_by(CallEvent.created_at, CallEvent.id).limit(200)
    )
    diagnostic_result = await db.execute(
        select(CallEvent).where(
            CallEvent.workspace_id == workspace_id,
            CallEvent.call_session_id == call_id,
            CallEvent.event_type == "audio_input_diagnostic",
        ).order_by(CallEvent.created_at.desc()).limit(50)
    )
    recording_result = await db.execute(
        select(CallRecording.id).where(
            CallRecording.workspace_id == workspace_id,
            CallRecording.call_session_id == call_id,
        )
    )

    return {
        "call_session": call_session,
        "turns": list(turns_result.scalars().all()),
        "interruptions": list(interruptions_result.scalars().all()),
        "voice_timings": list(timing_result.scalars().all()),
        "latency_metrics": list(latency_result.scalars().all()),
        "outcome": outcome_result.scalar_one_or_none(),
        "audio_input_events": list(reversed(diagnostic_result.scalars().all())),
        "has_recording": recording_result.scalar_one_or_none() is not None,
    }


async def whisper_call(
    db: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    call_id: uuid.UUID,
    text: str,
    supervisor_name: str = "Supervisor",
) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    return await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/whisper",
        {"workspace_id": str(workspace_id), "text": text, "supervisor_name": supervisor_name},
        timeout=10.0,
    )


async def barge_call(
    db: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    call_id: uuid.UUID,
    action: str = "takeover",
    supervisor_name: str = "Supervisor",
) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    return await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/barge",
        {"workspace_id": str(workspace_id), "action": action, "supervisor_name": supervisor_name},
        timeout=10.0,
    )


async def listen_call(
    db: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    call_id: uuid.UUID,
    supervisor_id: str = "supervisor",
) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    return await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/listen",
        {"workspace_id": str(workspace_id), "supervisor_id": supervisor_id},
        timeout=10.0,
    )


async def terminate_call(
    db: AsyncSession,
    *,
    settings: Settings,
    workspace_id: uuid.UUID,
    call_id: uuid.UUID,
    reason: str = "supervisor_terminated",
) -> dict:
    session_result = await db.execute(
        select(CallSession).where(CallSession.id == call_id, CallSession.workspace_id == workspace_id)
    )
    if session_result.scalar_one_or_none() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Call not found")

    res_data = await _post_to_voice_worker(
        settings,
        f"/sessions/{call_id}/end",
        {"workspace_id": str(workspace_id), "end_reason": reason},
        timeout=10.0,
    )
    try:
        from jkr_db.pipeline import run_post_call_pipeline
        await run_post_call_pipeline(
            db, workspace_id=workspace_id, call_id=call_id,
            encryption_key=settings.credentials_encryption_key,
        )
    except Exception as exc:
        logger.exception("run_post_call_pipeline failed for call %s: %s", call_id, exc)
    return res_data
