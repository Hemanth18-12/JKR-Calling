from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from jkr_db.models.coins import CoinTopupRequest, CoinTransaction, CoinWallet
from jkr_db.models.identity import User
from jkr_db.models.tenancy import Workspace
from jkr_db.session import get_session
from sqlalchemy import and_, desc, event, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.modules.coins.schemas import (
    COIN_TIERS,
    CoinTier,
    CoinTopupRequestCreate,
    CoinTopupRequestOut,
    CoinTransactionOut,
    CoinWalletOut,
    ResendNotificationResponse,
)
from app.modules.coins.whatsapp_service import (
    generate_short_request_code,
    send_whatsapp_admin_alert,
)

logger = logging.getLogger("jkr.coins.service")
ADMIN_EMAIL = "jkrcalling4@gmail.com"

SCREENSHOTS_DIR = Path(__file__).resolve().parents[4] / "storage" / "screenshots"
SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)


MAX_SCREENSHOT_BYTES = 5 * 1024 * 1024
MAX_SCREENSHOT_BASE64_CHARS = 7_500_000


def detect_image_type(image_bytes: bytes) -> tuple[str, str] | None:
    """Validates image magic bytes and returns (extension, media_type)."""
    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png", "image/png"
    if image_bytes.startswith(b"\xff\xd8\xff"):
        return ".jpg", "image/jpeg"
    if len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return ".webp", "image/webp"
    return None


def resolve_screenshot_path(stored_name: str) -> Path:
    """Resolves a screenshot filename safely inside SCREENSHOTS_DIR."""
    root = SCREENSHOTS_DIR.resolve()
    candidate = (SCREENSHOTS_DIR / stored_name).resolve()
    if not candidate.is_relative_to(root):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid screenshot path.")
    return candidate


def screenshot_media_type(file_path: Path) -> str:
    try:
        header = file_path.read_bytes()[:16]
    except OSError:
        return "application/octet-stream"
    detected = detect_image_type(header)
    if detected is not None:
        return detected[1]
    ext = file_path.suffix.lower()
    return {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}.get(
        ext, "application/octet-stream"
    )


def _to_topup_out(topup: CoinTopupRequest, ws_name: str | None, u_email: str | None) -> CoinTopupRequestOut:
    return CoinTopupRequestOut(
        id=topup.id,
        workspace_id=topup.workspace_id,
        workspace_name=ws_name,
        user_id=topup.user_id,
        user_email=u_email,
        tier_id=topup.tier_id,
        price_inr=topup.price_inr,
        base_coins=topup.base_coins,
        bonus_coins=topup.bonus_coins,
        total_coins=topup.total_coins,
        screenshot_url=f"/api/v1/coins/screenshots/{topup.id}",
        status=topup.status,
        request_code=getattr(topup, "request_code", None),
        utr_reference=getattr(topup, "utr_reference", None),
        approved_via=getattr(topup, "approved_via", None),
        notification_status=getattr(topup, "notification_status", "pending"),
        notify_error=getattr(topup, "notify_error", None),
        admin_notes=topup.admin_notes,
        reviewed_by=topup.reviewed_by,
        reviewed_at=topup.reviewed_at,
        created_at=topup.created_at,
    )


async def get_or_create_wallet(db: AsyncSession, *, workspace_id: uuid.UUID) -> CoinWallet:
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert

        await db.execute(insert(CoinWallet).values(workspace_id=workspace_id).on_conflict_do_nothing(
            index_elements=[CoinWallet.workspace_id],
        ))
    query = select(CoinWallet).where(CoinWallet.workspace_id == workspace_id).with_for_update()
    wallet = await db.scalar(query.execution_options(populate_existing=True))
    if wallet is None:
        wallet = CoinWallet(workspace_id=workspace_id)
        db.add(wallet)
        await db.flush()
    return wallet


async def grant_welcome_trial(db: AsyncSession, *, user_id: uuid.UUID, workspace_id: uuid.UUID) -> None:
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert

    wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
    grant = insert(CoinTransaction).values(
        user_id=user_id, workspace_id=workspace_id, amount_coins=0,
        transaction_type="welcome_trial", reference_id=str(user_id),
        description="120 free calling seconds", balance_after=wallet.balance_coins,
    ).on_conflict_do_nothing().returning(CoinTransaction.id)
    if await db.scalar(grant) is not None:
        wallet.trial_seconds_remaining += 120
        await db.flush()


async def reserve_call(db: AsyncSession, *, workspace_id: uuid.UUID, call_id: uuid.UUID) -> int:
    wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
    if wallet.reserved_call_id == call_id:
        return wallet.reserved_seconds
    if wallet.reserved_call_id is not None:
        raise HTTPException(409, "A call is already using this wallet.")
    seconds = wallet.trial_seconds_remaining + wallet.balance_coins
    if seconds <= 0:
        raise HTTPException(402, "No calling seconds available.")
    wallet.reserved_seconds = seconds
    wallet.reserved_call_id = call_id
    await db.flush()
    return seconds


async def get_wallet_balance(db: AsyncSession, *, workspace_id: uuid.UUID) -> CoinWalletOut:
    wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
    return CoinWalletOut(
        workspace_id=wallet.workspace_id,
        balance_coins=wallet.balance_coins,
        trial_seconds_remaining=wallet.trial_seconds_remaining,
        reserved_seconds=wallet.reserved_seconds,
        available_seconds=0 if wallet.reserved_call_id else wallet.balance_coins + wallet.trial_seconds_remaining,
        total_recharged_coins=wallet.total_recharged_coins,
        total_spent_coins=wallet.total_spent_coins,
    )


async def check_call_allowed(db: AsyncSession, *, workspace_id: uuid.UUID) -> tuple[bool, int, str]:
    wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
    if wallet.reserved_call_id:
        return False, 0, "A call is already using this wallet."
    if wallet.balance_coins + wallet.trial_seconds_remaining <= 0:
        return (
            False,
            wallet.balance_coins,
            "Insufficient coin balance. Your balance is 0 coins. Please top up your wallet to make calls (1 coin = 1 second of AI talk time).",
        )
    return True, wallet.balance_coins + wallet.trial_seconds_remaining, ""


async def create_topup_request(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    payload: CoinTopupRequestCreate,
) -> CoinTopupRequestOut:
    tier = next((t for t in COIN_TIERS if t.id == payload.tier_id), None)
    if tier is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Invalid tier_id '{payload.tier_id}'. Valid options: {[t.id for t in COIN_TIERS]}",
        )

    utr_clean = (payload.utr_reference or "").strip()
    if len(utr_clean) < 4 or any(ch.isspace() for ch in utr_clean):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "A valid payment reference is required.")

    # Bound the full request field, including its optional data URI prefix.
    if len(payload.screenshot_base64) > MAX_SCREENSHOT_BASE64_CHARS:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Screenshot exceeds 5 MB limit.")
    data_str = payload.screenshot_base64.strip()
    if "," in data_str:
        data_str = data_str.split(",", 1)[1].strip()

    try:
        image_bytes = base64.b64decode(data_str, validate=True)
    except Exception as exc:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Invalid screenshot base64 encoding."
        ) from exc

    if not image_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Screenshot file is empty.")
    if len(image_bytes) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Screenshot exceeds 5 MB limit.")
    detected = detect_image_type(image_bytes)
    if detected is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Unsupported screenshot format. Upload a PNG, JPEG, or WebP image.",
        )
    ext, _media_type = detected
    # Reject truncated containers rather than accepting just their magic bytes.
    complete = {
        ".png": len(image_bytes) >= 57 and image_bytes[12:16] == b"IHDR"
        and b"IDAT" in image_bytes and image_bytes.endswith(b"IEND\xaeB`\x82"),
        ".jpg": len(image_bytes) >= 32 and b"\xff\xda" in image_bytes and image_bytes.endswith(b"\xff\xd9"),
        ".webp": len(image_bytes) >= 20 and image_bytes[12:16] in {b"VP8 ", b"VP8L", b"VP8X"}
        and int.from_bytes(image_bytes[4:8], "little") == len(image_bytes) - 8,
    }
    if not complete[ext]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Incomplete screenshot file.")

    # Persist a content fingerprint in the existing private filename field. Older
    # UUID-only proofs remain readable and covered by the reference check.
    digest = hashlib.sha256(image_bytes).hexdigest()
    reference = utr_clean.lower()
    if db.get_bind().dialect.name == "postgresql":
        # Serialize submissions even when the same proof has a different UTR.
        # Acquire locks in a consistent order across workspaces.
        for key in ("topup:" + reference, "proof:" + digest):
            await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(key))))

    matches = await db.scalars(select(CoinTopupRequest).where(
        CoinTopupRequest.status.in_(("pending", "approved")),
        or_(func.lower(func.trim(CoinTopupRequest.utr_reference)) == reference,
            CoinTopupRequest.screenshot_path.startswith(digest + "-")),
    ).limit(2))
    existing = matches.all()
    if existing:
        prior = existing[0]
        if (len(existing) == 1 and prior.status == "pending"
                and prior.workspace_id == workspace_id and prior.user_id == user_id
                and prior.tier_id == tier.id and (prior.utr_reference or "").strip().lower() == reference
                and prior.screenshot_path.startswith(digest + "-")):
            ws_name = await db.scalar(select(Workspace.name).where(Workspace.id == workspace_id))
            email = await db.scalar(select(User.email).where(User.id == user_id))
            return _to_topup_out(prior, ws_name, email)
        raise HTTPException(status.HTTP_409_CONFLICT, "Payment reference or proof already submitted.")

    req_id = uuid.uuid4()
    req_code = generate_short_request_code(req_id)
    filename = f"{digest}-{req_id}{ext}"
    file_path = resolve_screenshot_path(filename)
    file_path.write_bytes(image_bytes)

    topup = CoinTopupRequest(
        id=req_id,
        workspace_id=workspace_id,
        user_id=user_id,
        tier_id=tier.id,
        price_inr=tier.price_inr,
        base_coins=tier.base_coins,
        bonus_coins=tier.bonus_coins,
        total_coins=tier.total_coins,
        screenshot_path=str(filename),
        status="pending",
        request_code=req_code,
        utr_reference=utr_clean,
        notification_status="pending",
    )
    db.add(topup)
    await db.flush()

    # Fetch user/ws metadata
    ws_res = await db.execute(select(Workspace.name).where(Workspace.id == workspace_id))
    ws_name = ws_res.scalar_one_or_none() or "Unknown Workspace"
    u_res = await db.execute(select(User.email).where(User.id == user_id))
    u_email = u_res.scalar_one_or_none() or "unknown@user"

    # Fire asynchronous alert to admin via WhatsApp + Brevo backup (never slow down request)
    async def _bg_dispatch_alert(t_id: uuid.UUID):
        try:
            async with get_session() as bg_db:
                await send_whatsapp_admin_alert(
                    db=bg_db,
                    topup_id=t_id,
                    settings=get_settings(),
                )
        except Exception as alert_err:
            logger.error("Background WhatsApp alert dispatch error for topup %s: %s", t_id, type(alert_err).__name__)

    # A separate session cannot see the request until this transaction
    # commits. A failed transaction must never send an approval prompt.
    def after_commit(_session):
        asyncio.create_task(_bg_dispatch_alert(req_id))

    event.listen(db.sync_session, "after_commit", after_commit, once=True)

    return _to_topup_out(topup, ws_name, u_email)


async def list_topup_requests(
    db: AsyncSession, *, workspace_id: uuid.UUID
) -> list[CoinTopupRequestOut]:
    res = await db.execute(
        select(CoinTopupRequest, Workspace.name, User.email)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
        .where(CoinTopupRequest.workspace_id == workspace_id)
        .order_by(desc(CoinTopupRequest.created_at))
    )
    items = []
    for topup, ws_name, u_email in res.all():
        items.append(_to_topup_out(topup, ws_name, u_email))
    return items


async def list_transactions(
    db: AsyncSession, *, workspace_id: uuid.UUID
) -> list[CoinTransactionOut]:
    from jkr_db.models.calls import CallSession

    res = await db.execute(
        select(CoinTransaction)
        .where(CoinTransaction.workspace_id == workspace_id)
        .order_by(desc(CoinTransaction.created_at))
        .limit(100)
    )
    txs = res.scalars().all()

    # Pre-fetch matching call sessions for call_deduction transactions
    call_ids = []
    for tx in txs:
        if tx.transaction_type == "call_deduction" and tx.reference_id:
            try:
                call_ids.append(uuid.UUID(tx.reference_id))
            except (ValueError, TypeError):
                pass

    call_map: dict[str, CallSession] = {}
    if call_ids:
        calls_res = await db.execute(
            select(CallSession).where(CallSession.workspace_id == workspace_id, CallSession.id.in_(call_ids))
        )
        for cs in calls_res.scalars().all():
            call_map[str(cs.id)] = cs

    out = []
    for tx in txs:
        cs = call_map.get(tx.reference_id) if tx.reference_id else None
        dialed_at = cs.started_at if cs else None
        answered_at = cs.answered_at if cs else None
        ended_at = cs.ended_at if cs else None
        billable_seconds = cs.duration_seconds if (cs and cs.duration_seconds is not None) else (
            abs(tx.amount_coins) if tx.transaction_type == "call_deduction" else None
        )
        coins_charged = abs(tx.amount_coins) if tx.amount_coins < 0 else 0

        out.append(
            CoinTransactionOut(
                id=tx.id,
                workspace_id=tx.workspace_id,
                user_id=tx.user_id,
                amount_coins=tx.amount_coins,
                transaction_type=tx.transaction_type,
                reference_id=tx.reference_id,
                description=tx.description,
                balance_after=tx.balance_after,
                created_at=tx.created_at,
                dialed_at=dialed_at,
                answered_at=answered_at,
                ended_at=ended_at,
                billable_seconds=billable_seconds,
                coins_charged=coins_charged,
            )
        )
    return out


async def admin_list_topup_requests(
    db: AsyncSession, *, status_filter: str | None = None
) -> list[CoinTopupRequestOut]:
    query = (
        select(CoinTopupRequest, Workspace.name, User.email)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
        .order_by(desc(CoinTopupRequest.created_at))
    )
    if status_filter and status_filter != "all":
        query = query.where(CoinTopupRequest.status == status_filter)

    res = await db.execute(query)
    items = []
    for topup, ws_name, u_email in res.all():
        items.append(_to_topup_out(topup, ws_name, u_email))
    return items


async def admin_approve_topup(
    db: AsyncSession,
    *,
    request_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    notes: str | None = None,
) -> CoinTopupRequestOut:
    res = await db.execute(
        select(CoinTopupRequest, Workspace.name, User.email)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
        .where(CoinTopupRequest.id == request_id)
        .with_for_update(of=CoinTopupRequest)
        .execution_options(populate_existing=True)
    )
    row = res.first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Top-up request not found.")
    topup, ws_name, u_email = row

    if topup.status != "pending":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot approve request with status '{topup.status}'. Only pending requests can be approved.",
        )

    reference = (topup.utr_reference or "").strip().lower()
    if len(reference) < 4 or topup.total_coins <= 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "Invalid payment reference or amount.")
    if db.get_bind().dialect.name == "postgresql":
        # Serialize approvals across workspaces for the same payment, even
        # when two distinct request IDs were submitted concurrently.
        await db.execute(select(func.pg_advisory_xact_lock(func.hashtext("topup:" + reference))))
    duplicate = await db.scalar(select(CoinTopupRequest.id).where(
        CoinTopupRequest.status == "approved",
        func.lower(func.trim(CoinTopupRequest.utr_reference)) == reference,
    ).limit(1))
    if duplicate is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Payment reference already credited.")

    wallet = await get_or_create_wallet(db, workspace_id=topup.workspace_id)
    wallet.balance_coins += topup.total_coins
    wallet.total_recharged_coins += topup.total_coins

    now = datetime.now(UTC)
    topup.status = "approved"
    topup.reviewed_by = reviewer_id
    topup.reviewed_at = now
    topup.admin_notes = notes
    if not topup.approved_via:
        topup.approved_via = "admin_portal"

    tx = CoinTransaction(
        workspace_id=topup.workspace_id,
        user_id=topup.user_id,
        amount_coins=topup.total_coins,
        transaction_type="topup",
        reference_id=str(topup.id),
        description=f"UPI Top-up approved (Rs. {topup.price_inr} for {topup.total_coins} coins)",
        balance_after=wallet.balance_coins,
    )
    db.add(tx)
    await db.flush()

    return _to_topup_out(topup, ws_name, u_email)


async def admin_reject_topup(
    db: AsyncSession,
    *,
    request_id: uuid.UUID,
    reviewer_id: uuid.UUID,
    notes: str | None = None,
) -> CoinTopupRequestOut:
    res = await db.execute(
        select(CoinTopupRequest, Workspace.name, User.email)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
        .where(CoinTopupRequest.id == request_id)
        .with_for_update(of=CoinTopupRequest)
        .execution_options(populate_existing=True)
    )
    row = res.first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Top-up request not found.")
    topup, ws_name, u_email = row

    if topup.status != "pending":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Cannot reject request with status '{topup.status}'. Only pending requests can be rejected.",
        )

    now = datetime.now(UTC)
    topup.status = "rejected"
    topup.reviewed_by = reviewer_id
    topup.reviewed_at = now
    topup.admin_notes = notes
    if not topup.approved_via:
        topup.approved_via = "admin_portal"
    await db.flush()

    return _to_topup_out(topup, ws_name, u_email)


async def resend_admin_notification(
    db: AsyncSession, *, request_id: uuid.UUID
) -> ResendNotificationResponse:
    res = await db.execute(select(CoinTopupRequest).where(CoinTopupRequest.id == request_id))
    topup = res.scalar_one_or_none()
    if topup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Top-up request not found.")

    settings = get_settings()
    success = await send_whatsapp_admin_alert(db=db, topup_id=topup.id, settings=settings)
    await db.flush()

    status_str = topup.notification_status
    if success:
        return ResendNotificationResponse(
            success=True,
            notification_status=status_str,
            message=f"Notification status is {status_str}.",
        )
    else:
        return ResendNotificationResponse(
            success=False,
            notification_status=status_str,
            message=f"Notification dispatch failed: {topup.notify_error or 'Provider error'}",
        )


async def deduct_call_coins(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    call_id: uuid.UUID,
    duration_seconds: int,
) -> int:
    wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
    coins_to_deduct = max(0, int(duration_seconds))

    # 1. Idempotency guard: check if this call was already charged in the ledger
    existing_tx_res = await db.execute(
        select(CoinTransaction).where(
            CoinTransaction.workspace_id == workspace_id,
            CoinTransaction.transaction_type == "call_deduction",
            CoinTransaction.reference_id == str(call_id),
        )
    )
    existing_tx = existing_tx_res.scalar_one_or_none()
    if existing_tx is not None:
        # Already charged — return current balance without charging twice
        return wallet.balance_coins

    if wallet.reserved_call_id == call_id:
        coins_to_deduct = min(coins_to_deduct, wallet.reserved_seconds)
        wallet.reserved_call_id = None
        wallet.reserved_seconds = 0
    elif wallet.reserved_call_id is not None:
        raise HTTPException(409, "Wallet reserved by another call.")
    if coins_to_deduct == 0:
        return wallet.balance_coins

    trial_used = min(wallet.trial_seconds_remaining, coins_to_deduct)
    wallet.trial_seconds_remaining -= trial_used
    coins_to_deduct = min(wallet.balance_coins, coins_to_deduct - trial_used)
    wallet.balance_coins -= coins_to_deduct
    wallet.total_spent_coins += coins_to_deduct

    tx = CoinTransaction(
        workspace_id=workspace_id,
        user_id=None,
        amount_coins=-coins_to_deduct,
        transaction_type="call_deduction",
        reference_id=str(call_id),
        description=f"Call usage: {duration_seconds}s connected AI conversation ({trial_used} trial seconds, {coins_to_deduct} coins)",
        balance_after=wallet.balance_coins,
    )
    db.add(tx)
    await db.flush()
    return wallet.balance_coins


async def reconcile_stuck_calls(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    max_age_minutes: int = 15,
) -> list[dict[str, Any]]:
    """Reconciles calls stuck in 'in_progress' or 'queued' beyond max_age_minutes.
    Finalizes duration and ledger idempotently using provider or timestamp data.
    """
    from datetime import timedelta
    from jkr_db.models.calls import CallSession

    cutoff = datetime.now(UTC) - timedelta(minutes=max_age_minutes)
    query = (
        select(CallSession)
        .where(
            CallSession.status.in_(["in_progress", "queued", "dialing", "ringing"]),
            or_(
                CallSession.started_at <= cutoff,
                and_(CallSession.started_at.is_(None), CallSession.created_at <= cutoff),
            ),
        )
    )
    if workspace_id is not None:
        query = query.where(CallSession.workspace_id == workspace_id)

    res = await db.execute(query.with_for_update(skip_locked=True))
    stuck_calls = res.scalars().all()
    reconciled: list[dict[str, Any]] = []

    now = datetime.now(UTC)
    for cs in stuck_calls:
        limit = (cs.state or {}).get("inbound_limit_seconds")
        if limit and cs.answered_at and now < cs.answered_at + timedelta(seconds=limit):
            continue  # A longer permitted inbound conversation may still be active.
        if cs.answered_at is None:
            # Customer never answered — zero charge
            cs.status = "no_answer"
            cs.end_reason = "unanswered_timeout"
            cs.ended_at = now
            cs.duration_seconds = 0
        else:
            # The provider disconnect callback was lost.
            cs.status = "completed"
            cs.end_reason = "reconciled_stuck_timeout"
            cs.ended_at = now
            # Apply the same evidence requirement to outbound and inbound
            # sessions. A missing disconnect event is not customer talk time.
            from jkr_db.models.calls import CallTurn

            last = await db.scalar(select(func.max(CallTurn.ended_at)).where(
                CallTurn.workspace_id == cs.workspace_id, CallTurn.call_session_id == cs.id,
                CallTurn.speaker == "customer", func.trim(CallTurn.text) != "",
            ))
            elapsed = max(0, int((min(last, now) - cs.answered_at).total_seconds())) if last else 0
            cs.duration_seconds = min(limit or 300, elapsed)

        # Zero-duration calls also need to release reservations.
        await deduct_call_coins(
            db, workspace_id=cs.workspace_id, call_id=cs.id, duration_seconds=cs.duration_seconds,
        )

        reconciled.append({
            "call_id": str(cs.id),
            "workspace_id": str(cs.workspace_id),
            "status": cs.status,
            "duration_seconds": cs.duration_seconds,
        })

    await db.flush()
    return reconciled


async def get_screenshot_file_path(
    db: AsyncSession, *, request_id: uuid.UUID, user: User
) -> Path:
    res = await db.execute(select(CoinTopupRequest).where(CoinTopupRequest.id == request_id))
    topup = res.scalar_one_or_none()
    if topup is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Screenshot not found.")

    # Access security: creator, workspace member with billing:view, or platform super admin
    is_admin = user.is_platform_super_admin and user.email.strip().lower() == ADMIN_EMAIL
    if not is_admin and topup.user_id != user.id:
        from jkr_db.models.tenancy import Permission, RolePermission, WorkspaceMember

        has_billing_view = await db.scalar(
            select(Permission.key)
            .join(RolePermission, RolePermission.permission_id == Permission.id)
            .join(WorkspaceMember, WorkspaceMember.role_id == RolePermission.role_id)
            .where(
                WorkspaceMember.workspace_id == topup.workspace_id,
                WorkspaceMember.user_id == user.id,
                WorkspaceMember.status == "active",
                Permission.key == "billing:view",
            )
            .limit(1)
        )
        if not has_billing_view:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "You do not have permission to view this screenshot."
            )

    file_path = resolve_screenshot_path(topup.screenshot_path)
    if not file_path.exists():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Screenshot file not found on disk.")

    return file_path


async def get_admin_dashboard_overview(db: AsyncSession) -> AdminDashboardOverview:
    from datetime import timedelta
    from jkr_db.models.calls import CallSession
    from jkr_db.models.tenancy import WorkspaceMember
    from sqlalchemy import func
    from app.modules.coins.schemas import AdminDashboardOverview, AdminTierRevenue, AdminUserSummary

    now = datetime.now(UTC)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    week_start = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)

    # 1. Revenue totals
    tot_rev_res = await db.execute(
        select(func.coalesce(func.sum(CoinTopupRequest.price_inr), 0))
        .where(CoinTopupRequest.status == "approved")
    )
    total_revenue_inr = int(tot_rev_res.scalar() or 0)

    month_rev_res = await db.execute(
        select(func.coalesce(func.sum(CoinTopupRequest.price_inr), 0))
        .where(CoinTopupRequest.status == "approved", CoinTopupRequest.created_at >= month_start)
    )
    revenue_this_month_inr = int(month_rev_res.scalar() or 0)

    week_rev_res = await db.execute(
        select(func.coalesce(func.sum(CoinTopupRequest.price_inr), 0))
        .where(CoinTopupRequest.status == "approved", CoinTopupRequest.created_at >= week_start)
    )
    revenue_this_week_inr = int(week_rev_res.scalar() or 0)

    # 2. Revenue breakdown by tier
    tier_counts = await db.execute(
        select(
            CoinTopupRequest.tier_id,
            func.count(CoinTopupRequest.id),
            func.coalesce(func.sum(CoinTopupRequest.price_inr), 0),
        )
        .where(CoinTopupRequest.status == "approved")
        .group_by(CoinTopupRequest.tier_id)
    )
    tier_map = {r[0]: (int(r[1]), int(r[2])) for r in tier_counts.all()}
    revenue_by_tier = []
    for t in COIN_TIERS:
        cnt, rev = tier_map.get(t.id, (0, 0))
        revenue_by_tier.append(
            AdminTierRevenue(
                tier_id=t.id,
                price_inr=t.price_inr,
                total_coins=t.total_coins,
                approved_count=cnt,
                total_revenue_inr=rev,
            )
        )

    # 3. Top-up request counts
    req_counts = await db.execute(
        select(
            CoinTopupRequest.status,
            func.count(CoinTopupRequest.id),
            func.coalesce(func.sum(CoinTopupRequest.total_coins), 0),
        )
        .group_by(CoinTopupRequest.status)
    )
    req_map = {r[0]: (int(r[1]), int(r[2])) for r in req_counts.all()}
    pending_count = req_map.get("pending", (0, 0))[0]
    approved_count = req_map.get("approved", (0, 0))[0]
    rejected_count = req_map.get("rejected", (0, 0))[0]
    total_coins_recharged = req_map.get("approved", (0, 0))[1]

    # 4. Usage overview
    wallet_usage = await db.execute(
        select(func.coalesce(func.sum(CoinWallet.total_spent_coins), 0))
    )
    total_coins_spent = int(wallet_usage.scalar() or 0)

    calls_usage = await db.execute(
        select(func.count(CallSession.id), func.coalesce(func.sum(CallSession.duration_seconds), 0))
    )
    total_calls_count, total_call_seconds = calls_usage.one()
    total_calls_count = int(total_calls_count or 0)
    total_call_seconds = int(total_call_seconds or 0)

    # 5. User Overview
    users_count_res = await db.execute(select(func.count(User.id)))
    total_users_count = int(users_count_res.scalar() or 0)

    ws_count_res = await db.execute(select(func.count(Workspace.id)))
    total_workspaces_count = int(ws_count_res.scalar() or 0)

    # Load users with their workspaces and wallets
    user_rows = await db.execute(
        select(
            User.id,
            User.email,
            User.full_name,
            User.created_at,
            User.last_login_at,
            Workspace.id.label("workspace_id"),
            Workspace.name.label("workspace_name"),
            func.coalesce(CoinWallet.balance_coins, 0),
            func.coalesce(CoinWallet.total_recharged_coins, 0),
            func.coalesce(CoinWallet.total_spent_coins, 0),
        )
        .outerjoin(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .outerjoin(Workspace, Workspace.id == WorkspaceMember.workspace_id)
        .outerjoin(CoinWallet, CoinWallet.workspace_id == Workspace.id)
        .order_by(desc(User.created_at))
        .limit(100)
    )
    users_list = []
    seen_users = set()
    for row in user_rows.all():
        u_id = row[0]
        if u_id in seen_users:
            continue
        seen_users.add(u_id)
        users_list.append(
            AdminUserSummary(
                user_id=u_id,
                email=row[1],
                full_name=row[2],
                signup_date=row[3],
                last_login_at=row[4],
                workspace_id=row[5],
                workspace_name=row[6] or "No Workspace",
                coin_balance=int(row[7]),
                total_recharged_coins=int(row[8]),
                total_spent_coins=int(row[9]),
            )
        )

    return AdminDashboardOverview(
        total_revenue_inr=total_revenue_inr,
        revenue_this_month_inr=revenue_this_month_inr,
        revenue_this_week_inr=revenue_this_week_inr,
        revenue_by_tier=revenue_by_tier,
        pending_requests_count=pending_count,
        approved_requests_count=approved_count,
        rejected_requests_count=rejected_count,
        total_coins_recharged=total_coins_recharged,
        total_coins_spent=total_coins_spent,
        total_call_seconds=total_call_seconds,
        total_calls_count=total_calls_count,
        total_users_count=total_users_count,
        total_workspaces_count=total_workspaces_count,
        users=users_list,
    )

