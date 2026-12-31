from __future__ import annotations

import hmac
import json
import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import platform_db
from app.deps import AuthContext, get_auth_context, require_permission, with_workspace, workspace_db
from app.modules.coins import service
from app.modules.coins.schemas import (
    COIN_TIERS,
    AdminDashboardOverview,
    AdminReviewRequest,
    CoinTier,
    CoinTopupRequestCreate,
    CoinTopupRequestOut,
    CoinTransactionOut,
    CoinWalletOut,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/coins", tags=["coins"])
admin_router = APIRouter(prefix="/admin/coins", tags=["admin-coins"])

ADMIN_EMAIL = "jkrcalling4@gmail.com"


def require_super_admin(auth: AuthContext = Depends(get_auth_context)) -> AuthContext:
    clean_email = auth.user.email.strip().lower()
    if not auth.user.is_platform_super_admin or clean_email != ADMIN_EMAIL:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Access restricted: Only {ADMIN_EMAIL} is authorized to access platform administration.",
        )
    return auth


# --- Workspace-scoped endpoints ---

@router.get("/tiers", response_model=list[CoinTier])
async def get_coin_tiers() -> list[CoinTier]:
    return COIN_TIERS


@router.get("/wallet", response_model=CoinWalletOut)
async def get_wallet(
    auth: AuthContext = Depends(require_permission("billing:view")),
    db: AsyncSession = Depends(workspace_db),
) -> CoinWalletOut:
    return await service.get_wallet_balance(db, workspace_id=auth.workspace_id)


@router.get("/transactions", response_model=list[CoinTransactionOut])
async def get_transactions(
    auth: AuthContext = Depends(require_permission("billing:view")),
    db: AsyncSession = Depends(workspace_db),
) -> list[CoinTransactionOut]:
    return await service.list_transactions(db, workspace_id=auth.workspace_id)


@router.post("/reconcile")
async def reconcile_calls(
    auth: AuthContext = Depends(require_permission("billing:manage")),
    db: AsyncSession = Depends(workspace_db),
) -> dict:
    reconciled = await service.reconcile_stuck_calls(db, workspace_id=auth.workspace_id)
    return {"reconciled_count": len(reconciled), "calls": reconciled}


@router.get("/topup-requests", response_model=list[CoinTopupRequestOut])
async def get_topup_requests(
    auth: AuthContext = Depends(require_permission("billing:view")),
    db: AsyncSession = Depends(workspace_db),
) -> list[CoinTopupRequestOut]:
    return await service.list_topup_requests(db, workspace_id=auth.workspace_id)


@router.post("/topup-requests", response_model=CoinTopupRequestOut)
async def create_topup_request(
    payload: CoinTopupRequestCreate,
    auth: AuthContext = Depends(require_permission("billing:manage")),
    db: AsyncSession = Depends(workspace_db),
) -> CoinTopupRequestOut:
    return await service.create_topup_request(
        db,
        workspace_id=auth.workspace_id,
        user_id=auth.user.id,
        payload=payload,
    )


@router.get("/screenshots/{request_id}")
async def get_screenshot(
    request_id: uuid.UUID,
    auth: AuthContext = Depends(get_auth_context),
    db: AsyncSession = Depends(platform_db),
):
    path = await service.get_screenshot_file_path(db, request_id=request_id, user=auth.user)
    return FileResponse(
        path,
        media_type=service.screenshot_media_type(path),
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/screenshots/signed/{token}")
async def get_signed_screenshot(
    token: str,
    db: AsyncSession = Depends(platform_db),
):
    """Serves payment screenshot to external crawlers (WhatsApp) using a signed short-lived token."""
    from app.modules.coins.whatsapp_service import verify_signed_screenshot_token
    from jkr_db.models.coins import CoinTopupRequest
    from sqlalchemy import select

    valid, req_id, err = verify_signed_screenshot_token(token)
    if not valid or req_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Access denied: {err}")

    res = await db.execute(select(CoinTopupRequest).where(CoinTopupRequest.id == req_id))
    topup = res.scalar_one_or_none()
    if topup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Screenshot not found.")

    file_path = service.resolve_screenshot_path(topup.screenshot_path)
    if not file_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Screenshot file not found on disk.")

    return FileResponse(
        file_path,
        media_type=service.screenshot_media_type(file_path),
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


# --- WhatsApp Inbound Webhook (Twilio & Meta) ---

@router.get("/webhooks/whatsapp")
async def whatsapp_webhook_verification(
    request: Request,
    hub_mode: str = Query(None, alias="hub.mode"),
    hub_verify_token: str = Query(None, alias="hub.verify_token"),
    hub_challenge: str = Query(None, alias="hub.challenge"),
):
    """Meta WhatsApp Cloud API verification handshake."""
    from app.config import get_settings
    settings = get_settings()
    expected_token = settings.meta_whatsapp_verify_token or settings.whatsapp_webhook_secret
    if expected_token and hub_mode == "subscribe" and hub_verify_token and hmac.compare_digest(hub_verify_token, expected_token):
        return Response(content=hub_challenge or "", media_type="text/plain")
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid verification token")


@router.post("/webhooks/whatsapp")
async def whatsapp_webhook(
    request: Request,
    db: AsyncSession = Depends(platform_db),
):
    """Handles incoming approval / rejection replies from WhatsApp via Twilio or Meta."""
    from app.config import get_settings
    from app.modules.coins.whatsapp_service import (
        process_inbound_whatsapp_webhook,
        verify_meta_signature,
        verify_twilio_signature,
    )

    settings = get_settings()
    content_type = request.headers.get("content-type", "").lower()
    raw_body = await request.body()

    from_phone = ""
    message_text = ""
    button_payload = None

    # Handle Twilio WhatsApp webhook (application/x-www-form-urlencoded)
    if "application/x-www-form-urlencoded" in content_type:
        from urllib.parse import parse_qs
        values = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)
        if any(len(items) != 1 for items in values.values()):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Duplicate webhook fields.")
        parsed = {k: v[0] for k, v in values.items()}

        twilio_sig = request.headers.get("x-twilio-signature")
        if not settings.twilio_auth_token or not twilio_sig:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing Twilio authentication.")
        full_url = settings.effective_public_webhook_base_url.rstrip("/") + request.url.path
        if request.url.query:
            full_url += "?" + request.url.query
        is_valid = verify_twilio_signature(full_url, parsed, twilio_sig, settings.twilio_auth_token)
        if not is_valid:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Twilio signature.")

        from_phone = parsed.get("From", "")
        message_text = parsed.get("Body", "")
        button_payload = parsed.get("ButtonPayload") or parsed.get("ButtonText")

    # Handle Meta WhatsApp Cloud API webhook (application/json)
    elif "application/json" in content_type:
        meta_sig = request.headers.get("x-hub-signature-256")
        if not settings.whatsapp_webhook_secret or not meta_sig:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing Meta authentication.")
        is_valid = verify_meta_signature(raw_body, meta_sig, settings.whatsapp_webhook_secret)
        if not is_valid:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Meta signature.")

        try:
            body_json = json.loads(raw_body.decode("utf-8"))
            entry = (body_json.get("entry") or [{}])[0]
            change = (entry.get("changes") or [{}])[0]
            val = change.get("value") or {}
            messages = val.get("messages") or []
            if messages:
                msg = messages[0]
                from_phone = msg.get("from", "")
                if msg.get("type") == "text":
                    message_text = (msg.get("text") or {}).get("body", "")
                elif msg.get("type") == "button":
                    button_payload = (msg.get("button") or {}).get("payload")
                    message_text = (msg.get("button") or {}).get("text", "")
                elif msg.get("type") == "interactive":
                    interactive = msg.get("interactive") or {}
                    button_reply = interactive.get("button_reply") or {}
                    button_payload = button_reply.get("id")
                    message_text = button_reply.get("title", "")
        except Exception as json_err:
            logger.warning("Error parsing Meta webhook JSON: %s", type(json_err).__name__)

    if not from_phone:
        return Response(content="<Response/>", media_type="text/xml")

    # Process command
    code, reply_msg = await process_inbound_whatsapp_webhook(
        db,
        from_phone=from_phone,
        message_text=message_text,
        settings=settings,
        button_payload=button_payload,
    )

    # Return Twilio TwiML format if Twilio or JSON if Meta
    if "application/x-www-form-urlencoded" in content_type:
        escaped_reply = reply_msg.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        twiml = f'<?xml version="1.0" encoding="UTF-8"?><Response><Message>{escaped_reply}</Message></Response>'
        return Response(content=twiml, media_type="text/xml")

    return {"status": "success", "reply": reply_msg}


# --- Admin review endpoints ---

@admin_router.get("/topup-requests", response_model=list[CoinTopupRequestOut])
async def admin_list_topup_requests(
    status: Annotated[str | None, Query()] = None,
    auth: AuthContext = Depends(require_super_admin),
    db: AsyncSession = Depends(platform_db),
) -> list[CoinTopupRequestOut]:
    return await service.admin_list_topup_requests(db, status_filter=status)


@admin_router.post("/topup-requests/{request_id}/approve", response_model=CoinTopupRequestOut)
async def admin_approve_topup(
    request_id: uuid.UUID,
    payload: AdminReviewRequest,
    auth: AuthContext = Depends(require_super_admin),
    db: AsyncSession = Depends(platform_db),
) -> CoinTopupRequestOut:
    return await service.admin_approve_topup(
        db,
        request_id=request_id,
        reviewer_id=auth.user.id,
        notes=payload.notes,
    )


@admin_router.post("/topup-requests/{request_id}/reject", response_model=CoinTopupRequestOut)
async def admin_reject_topup(
    request_id: uuid.UUID,
    payload: AdminReviewRequest,
    auth: AuthContext = Depends(require_super_admin),
    db: AsyncSession = Depends(platform_db),
) -> CoinTopupRequestOut:
    return await service.admin_reject_topup(
        db,
        request_id=request_id,
        reviewer_id=auth.user.id,
        notes=payload.notes,
    )


@admin_router.post("/topup-requests/{request_id}/resend-notification", response_model=service.ResendNotificationResponse)
async def admin_resend_notification(
    request_id: uuid.UUID,
    auth: AuthContext = Depends(require_super_admin),
    db: AsyncSession = Depends(platform_db),
) -> service.ResendNotificationResponse:
    return await service.resend_admin_notification(db, request_id=request_id)


@admin_router.get("/overview", response_model=AdminDashboardOverview)
async def admin_get_overview(
    auth: AuthContext = Depends(require_super_admin),
    db: AsyncSession = Depends(platform_db),
) -> AdminDashboardOverview:
    return await service.get_admin_dashboard_overview(db)


