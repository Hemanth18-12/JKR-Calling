from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import Request, APIRouter, Cookie, Depends, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from jkr_db.session import workspace_scoped_session
from app.deps import AuthContext, get_auth_context, require_permission, with_workspace, workspace_db_for
from app.modules.operations import service
from app.modules.operations.schemas import AppointmentCreate, AppointmentOut, FollowUpTaskOut, HumanHandoffOut

router = APIRouter(tags=["operations"])


@router.get("/follow-ups", response_model=list[FollowUpTaskOut])
async def list_follow_ups(
    status: str | None = Query(default=None),
    auth: AuthContext = Depends(require_permission("calls:view")),
    db: AsyncSession = Depends(workspace_db_for("calls:view")),
) -> list[FollowUpTaskOut]:
    rows = await service.list_follow_ups(db, workspace_id=auth.workspace_id, status_filter=status)
    return [FollowUpTaskOut(**r) for r in rows]


@router.post("/follow-ups/{task_id}/complete", response_model=FollowUpTaskOut)
async def complete_follow_up(
    task_id: uuid.UUID,
    auth: AuthContext = Depends(require_permission("contacts:edit")),
    db: AsyncSession = Depends(workspace_db_for("contacts:edit")),
) -> FollowUpTaskOut:
    task = await service.complete_follow_up(db, workspace_id=auth.workspace_id, task_id=task_id)
    rows = await service.list_follow_ups(db, workspace_id=auth.workspace_id, status_filter=None)
    return next(FollowUpTaskOut(**r) for r in rows if r["id"] == task.id)


@router.get("/handoffs", response_model=list[HumanHandoffOut])
async def list_handoffs(
    status: str | None = Query(default=None),
    auth: AuthContext = Depends(require_permission("calls:view")),
    db: AsyncSession = Depends(workspace_db_for("calls:view")),
) -> list[HumanHandoffOut]:
    rows = await service.list_handoffs(db, workspace_id=auth.workspace_id, status_filter=status)
    return [HumanHandoffOut(**r) for r in rows]


class HandoffActionRequest(BaseModel):
    action: str


@router.post("/handoffs/{handoff_id}/action", response_model=HumanHandoffOut)
async def act_on_handoff(
    handoff_id: uuid.UUID,
    payload: HandoffActionRequest,
    auth: AuthContext = Depends(require_permission("calls:transfer")),
    db: AsyncSession = Depends(workspace_db_for("calls:transfer")),
) -> HumanHandoffOut:
    await service.resolve_handoff(db, workspace_id=auth.workspace_id, handoff_id=handoff_id, resolver_id=auth.user.id, action=payload.action)
    rows = await service.list_handoffs(db, workspace_id=auth.workspace_id, status_filter=None)
    return next(HumanHandoffOut(**r) for r in rows if r["id"] == handoff_id)


@router.get("/appointments", response_model=list[AppointmentOut])
async def list_appointments(
    status: str | None = Query(default=None),
    auth: AuthContext = Depends(require_permission("calls:view")),
    db: AsyncSession = Depends(workspace_db_for("calls:view")),
) -> list[AppointmentOut]:
    rows = await service.list_appointments(db, workspace_id=auth.workspace_id, status_filter=status)
    return [AppointmentOut(**r) for r in rows]


@router.post("/appointments", response_model=AppointmentOut, status_code=201)
async def create_appointment_endpoint(
    payload: AppointmentCreate,
    auth: AuthContext = Depends(require_permission("contacts:edit")),
    db: AsyncSession = Depends(workspace_db_for("contacts:edit")),
) -> AppointmentOut:
    row = await service.create_appointment(
        db,
        workspace_id=auth.workspace_id,
        contact_id=payload.contact_id,
        customer_name=payload.customer_name,
        phone=payload.phone,
        scheduled_for=payload.scheduled_for,
        duration_minutes=payload.duration_minutes,
        location=payload.location,
        notes=payload.notes,
    )
    return AppointmentOut(**row)


class MoveAppointment(BaseModel):
    previous: datetime
    scheduled_for: datetime


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
async def move_appointment(
    appointment_id: uuid.UUID, payload: MoveAppointment,
    auth: AuthContext = Depends(require_permission("contacts:edit")),
    db: AsyncSession = Depends(workspace_db_for("contacts:edit")),
) -> AppointmentOut:
    await service.change_appointment(db, workspace_id=auth.workspace_id, appointment_id=appointment_id,
                                     scheduled_for=payload.scheduled_for, previous=payload.previous)
    rows = await service.list_appointments(db, workspace_id=auth.workspace_id, status_filter=None)
    return next(AppointmentOut(**r) for r in rows if r["id"] == appointment_id)


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
async def cancel_appointment(
    appointment_id: uuid.UUID,
    auth: AuthContext = Depends(require_permission("contacts:edit")),
    db: AsyncSession = Depends(workspace_db_for("contacts:edit")),
) -> AppointmentOut:
    await service.cancel_appointment(db, workspace_id=auth.workspace_id, appointment_id=appointment_id)
    rows = await service.list_appointments(db, workspace_id=auth.workspace_id, status_filter=None)
    return next(AppointmentOut(**r) for r in rows if r["id"] == appointment_id)


@router.get("/appointments/export/csv")
async def export_appointments_csv_endpoint(
    auth: AuthContext = Depends(require_permission("calls:view")),
    db: AsyncSession = Depends(workspace_db_for("calls:view")),
) -> Response:
    csv_text = await service.export_appointments_csv(db, workspace_id=auth.workspace_id)
    return Response(
        content=csv_text,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="appointments-export.csv"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/appointments/test/invite.ics")
async def download_test_appointment_ics() -> Response:
    from datetime import UTC, datetime, timedelta
    from jkr_db.calendar_invite import generate_ics_content

    start_time = datetime.now(UTC) + timedelta(days=2, hours=3)
    ics_text = generate_ics_content(
        appointment_id=uuid.uuid4(),
        summary="Consultation Appointment: Sample Caller",
        description="Test appointment invite generated by JKR AI Calling.\nPhone: +919876543210\nLocation: Virtual Call",
        start_time=start_time,
        duration_minutes=30,
        location="Google Meet / Phone Call",
    )
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="test_appointment.ics"',
            "Cache-Control": "private, no-store",
        },
    )


@router.get("/appointments/{appointment_id}/invite.ics")
async def download_appointment_ics(
    appointment_id: uuid.UUID,
    workspace_id: uuid.UUID | None = Query(default=None),
    expires: int | None = Query(default=None),
    signature: str | None = Query(default=None),
    jkr_session: str | None = Cookie(default=None),
    settings: Settings = Depends(get_settings),
) -> Response:
    from jkr_db.calendar_invite import verify_calendar_invite
    if signature is not None or expires is not None:
        if not workspace_id or expires is None or not signature or not verify_calendar_invite(
            appointment_id=appointment_id, workspace_id=workspace_id, expires=expires,
            signature=signature, secret=settings.session_secret,
        ):
            raise HTTPException(403, "Invalid or expired calendar link")
    else:
        auth = await with_workspace(workspace_id=workspace_id, auth=await get_auth_context(jkr_session))
        if "calls:view" not in auth.permissions and not auth.user.is_platform_super_admin:
            raise HTTPException(403, "Missing permission: calls:view")
        workspace_id = auth.workspace_id
    async with workspace_scoped_session(workspace_id) as db:
        ics_text, filename = await service.get_appointment_ics(db, appointment_id=appointment_id, workspace_id=workspace_id)
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
        },
    )



@router.post("/appointments/whatsapp/status/{workspace_id}/{task_id}", status_code=204)
async def whatsapp_delivery_status(
    workspace_id: uuid.UUID, task_id: uuid.UUID, request: Request, settings: Settings = Depends(get_settings),
) -> Response:
    from app.live_providers.twilio_telephony import validate_twilio_signature
    from app.modules.operations.whatsapp import status_url, update_delivery

    form = {key: str(value) for key, value in (await request.form()).items()}
    if not settings.twilio_auth_token or not validate_twilio_signature(
        auth_token=settings.twilio_auth_token, url=status_url(settings, workspace_id, task_id),
        params=form, signature=request.headers.get("X-Twilio-Signature", ""),
    ):
        raise HTTPException(403, "Invalid Twilio signature")
    await update_delivery(workspace_id, task_id, form.get("MessageSid", ""), form.get("MessageStatus", ""))
    return Response(status_code=204)
