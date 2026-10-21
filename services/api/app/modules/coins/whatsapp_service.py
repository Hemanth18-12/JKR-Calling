from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl

import httpx
from jkr_db.models.coins import CoinTopupRequest
from jkr_db.models.identity import User
from jkr_db.models.tenancy import Workspace
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings

logger = logging.getLogger("jkr.coins.whatsapp")


def _get_signing_key(settings: Settings) -> bytes:
    key_str = settings.whatsapp_webhook_secret or settings.credentials_encryption_key or settings.session_secret or "jkr_fallback_signing_secret"
    return key_str.encode("utf-8")


def generate_signed_screenshot_token(request_id: uuid.UUID, expires_in_seconds: int = 900) -> str:
    """Generates a tamper-proof short-lived (default 15 mins) token for screenshot access."""
    settings = get_settings()
    expires_at = int(time.time()) + expires_in_seconds
    raw_payload = f"{request_id}:{expires_at}"
    sig = hmac.new(_get_signing_key(settings), raw_payload.encode("utf-8"), hashlib.sha256).hexdigest()
    packed = f"{raw_payload}:{sig}"
    return base64.urlsafe_b64encode(packed.encode("utf-8")).decode("utf-8")


def verify_signed_screenshot_token(token: str) -> tuple[bool, uuid.UUID | None, str]:
    """Verifies HMAC signature and expiration on a signed screenshot token."""
    settings = get_settings()
    try:
        decoded = base64.urlsafe_b64decode(token.encode("utf-8")).decode("utf-8")
        parts = decoded.split(":")
        if len(parts) != 3:
            return False, None, "Malformed token"
        req_id_str, expires_at_str, sig = parts
        expires_at = int(expires_at_str)
        if time.time() > expires_at:
            return False, None, "Token expired"
        raw_payload = f"{req_id_str}:{expires_at_str}"
        expected_sig = hmac.new(_get_signing_key(settings), raw_payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return False, None, "Invalid token signature"
        return True, uuid.UUID(req_id_str), ""
    except Exception as exc:
        return False, None, f"Token validation error: {exc}"


def normalize_phone_number(phone: str) -> str:
    """Normalizes a phone number to standard digits without whatsapp: or + prefix."""
    clean = re.sub(r"[^\d]", "", phone.replace("whatsapp:", "").strip())
    return clean


def is_admin_sender(sender_phone: str, settings: Settings) -> bool:
    """Checks whether the incoming phone number matches the configured ADMIN_NOTIFY_WHATSAPP."""
    admin_clean = normalize_phone_number(settings.admin_notify_whatsapp)
    sender_clean = normalize_phone_number(sender_phone)
    return bool(admin_clean and sender_clean and admin_clean == sender_clean)


def verify_twilio_signature(url: str, post_data: dict[str, str], signature: str, auth_token: str) -> bool:
    """Validates the X-Twilio-Signature header on inbound webhooks."""
    if not auth_token or not signature:
        return False
    # Twilio signature format: URL concatenated with sorted key+value pairs
    data_to_sign = url
    for key in sorted(post_data.keys()):
        data_to_sign += f"{key}{post_data[key]}"
    computed = hmac.new(auth_token.encode("utf-8"), data_to_sign.encode("utf-8"), hashlib.sha1).digest()
    expected_sig = base64.b64encode(computed).decode("utf-8")
    return hmac.compare_digest(signature.strip(), expected_sig.strip())


def verify_meta_signature(raw_body: bytes, signature_header: str, app_secret: str) -> bool:
    """Validates the X-Hub-Signature-256 header on inbound Meta WhatsApp Cloud API webhooks."""
    if not app_secret or not signature_header:
        return False
    clean_sig = signature_header.replace("sha256=", "").strip()
    computed = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(clean_sig, computed)


def format_ist_timestamp(dt: datetime | None) -> str:
    """Formats a datetime to human-readable Indian Standard Time (IST)."""
    if dt is None:
        dt = datetime.now(UTC)
    # Convert UTC to IST (+5:30)
    from datetime import timedelta
    ist_time = dt + timedelta(hours=5, minutes=30)
    return ist_time.strftime("%d %b %Y, %I:%M %p IST")


def generate_short_request_code(req_id: uuid.UUID) -> str:
    """Deterministic, human-friendly 6-character hex request code e.g. TP-4821AF."""
    hex_chars = req_id.hex.upper()[:6]
    return f"TP-{hex_chars}"


async def send_whatsapp_admin_alert(
    *,
    db: AsyncSession,
    topup_id: uuid.UUID,
    settings: Settings,
) -> bool:
    """Asynchronously sends a WhatsApp alert (with image) and Brevo backup email for a new topup request."""
    # Fetch topup record
    res = await db.execute(
        select(CoinTopupRequest, Workspace.name, User.email, User.full_name)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
        .where(CoinTopupRequest.id == topup_id)
    )
    row = res.first()
    if row is None:
        logger.error("Cannot dispatch WhatsApp alert: topup %s not found in DB", topup_id)
        return False

    topup, ws_name, user_email, full_name = row
    user_display = full_name or user_email
    time_str = format_ist_timestamp(topup.created_at)
    utr_str = topup.utr_reference or "Not provided"

    # Generate short-lived signed screenshot URL (15 minutes expiry)
    token = generate_signed_screenshot_token(topup.id, expires_in_seconds=900)
    base_url = settings.effective_public_webhook_base_url.rstrip("/")
    signed_img_url = f"{base_url}/api/v1/coins/screenshots/signed/{token}"

    message_body = (
        f"🔔 *New Coin Top-Up Request*\n\n"
        f"• Request Code: *{topup.request_code}*\n"
        f"• Workspace: *{ws_name}*\n"
        f"• User: {user_display} ({user_email})\n"
        f"• Plan / Tier: *{topup.tier_id}*\n"
        f"• Amount Asked: *₹{topup.price_inr}*\n"
        f"• Coins to Credit: *{topup.total_coins} coins*\n"
        f"• UTR / Reference: *{utr_str}*\n"
        f"• Submitted: {time_str}\n\n"
        f"👉 *To Approve:* Reply `APPROVE {topup.request_code}` (or `YES` / `1`)\n"
        f"👉 *To Reject:* Reply `REJECT {topup.request_code} <reason>` (or `NO <reason>` / `2`)"
    )

    whatsapp_sent = False
    whatsapp_error = None
    message_sid = None

    admin_whatsapp = settings.admin_notify_whatsapp.strip()
    if not admin_whatsapp.startswith("+"):
        admin_whatsapp = f"+{admin_whatsapp}"

    provider = settings.whatsapp_provider.lower().strip()

    # 1. Dispatch via Twilio WhatsApp
    if provider == "twilio" and settings.twilio_account_sid and settings.twilio_auth_token:
        twilio_from = settings.twilio_whatsapp_from or "whatsapp:+14155238886"
        if not twilio_from.startswith("whatsapp:"):
            twilio_from = f"whatsapp:{twilio_from}"
        twilio_to = f"whatsapp:{admin_whatsapp}"

        twilio_url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
        data = {
            "From": twilio_from,
            "To": twilio_to,
            "Body": message_body,
            "MediaUrl": signed_img_url,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    twilio_url,
                    data=data,
                    auth=(settings.twilio_account_sid, settings.twilio_auth_token),
                )
                if resp.status_code in (200, 201):
                    res_json = resp.json()
                    message_sid = res_json.get("sid")
                    whatsapp_sent = True
                    logger.info("WhatsApp topup alert sent via Twilio SID: %s to %s", message_sid, admin_whatsapp)
                else:
                    whatsapp_error = f"Twilio HTTP {resp.status_code}: {resp.text[:200]}"
                    logger.warning("Twilio WhatsApp alert failed: %s", whatsapp_error)
        except Exception as exc:
            whatsapp_error = f"Twilio dispatch exception: {exc}"
            logger.error("Twilio WhatsApp error: %s", exc)

    # 2. Dispatch via Meta WhatsApp Cloud API
    elif provider == "meta" and settings.meta_whatsapp_phone_number_id and settings.meta_whatsapp_access_token:
        meta_url = f"https://graph.facebook.com/v20.0/{settings.meta_whatsapp_phone_number_id}/messages"
        clean_recipient = normalize_phone_number(admin_whatsapp)
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": clean_recipient,
            "type": "image",
            "image": {
                "link": signed_img_url,
                "caption": message_body,
            },
        }
        headers = {
            "Authorization": f"Bearer {settings.meta_whatsapp_access_token}",
            "Content-Type": "application/json",
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(meta_url, json=payload, headers=headers)
                if resp.status_code in (200, 201):
                    res_json = resp.json()
                    message_sid = (res_json.get("messages") or [{}])[0].get("id")
                    whatsapp_sent = True
                    logger.info("WhatsApp topup alert sent via Meta WABA ID: %s", message_sid)
                else:
                    whatsapp_error = f"Meta HTTP {resp.status_code}: {resp.text[:200]}"
                    logger.warning("Meta WhatsApp alert failed: %s", whatsapp_error)
        except Exception as exc:
            whatsapp_error = f"Meta dispatch exception: {exc}"
            logger.error("Meta WhatsApp error: %s", exc)

    # 3. Mock / Local / Test Mode
    else:
        whatsapp_sent = True
        message_sid = f"mock-wa-{uuid.uuid4().hex[:12]}"
        logger.info(
            "[MOCK WHATSAPP ALERT] Sent to %s: Code=%s, Amount=Rs.%s, Media=%s",
            admin_whatsapp,
            topup.request_code,
            topup.price_inr,
            signed_img_url,
        )

    # 4. Email Backup Alert via Brevo / Resend to platform admin
    email_sent = await _send_email_admin_backup(
        topup=topup,
        ws_name=ws_name,
        user_email=user_email,
        user_display=user_display,
        signed_img_url=signed_img_url,
        time_str=time_str,
    )

    # Update database record status
    topup.notification_status = "sent" if whatsapp_sent else ("fallback_email_sent" if email_sent else "failed")
    topup.notify_error = whatsapp_error
    topup.whatsapp_message_sid = message_sid
    await db.flush()

    return whatsapp_sent or email_sent


async def _send_email_admin_backup(
    *,
    topup: CoinTopupRequest,
    ws_name: str,
    user_email: str,
    user_display: str,
    signed_img_url: str,
    time_str: str,
) -> bool:
    """Dispatches a backup HTML notification email to jkrcalling4@gmail.com."""
    import os
    brevo_key = os.getenv("BREVO_API_KEY")
    sender_email = os.getenv("BREVO_SENDER_EMAIL", "jkrcalling4@gmail.com")
    sender_name = os.getenv("BREVO_SENDER_NAME", "JKR AI Calling")
    admin_dest = "jkrcalling4@gmail.com"

    if not brevo_key:
        logger.info("[MOCK EMAIL ALERT] Brevo key not set; simulated email alert to %s", admin_dest)
        return True

    html_content = f"""
    <div style="font-family: Arial, sans-serif; max-width: 600px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 8px;">
        <h2 style="color: #4f46e5; margin-top: 0;">🪙 New Coin Top-Up Request</h2>
        <p>A new coin wallet recharge was submitted on JKR Calling Platform.</p>
        <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px;">
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Request Code:</strong></td><td style="padding: 8px 0; font-size: 16px; font-weight: bold; color: #0f172a;">{topup.request_code}</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Workspace:</strong></td><td style="padding: 8px 0; color: #0f172a;">{ws_name}</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>User:</strong></td><td style="padding: 8px 0; color: #0f172a;">{user_display} ({user_email})</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Tier:</strong></td><td style="padding: 8px 0; color: #0f172a;">{topup.tier_id}</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Amount:</strong></td><td style="padding: 8px 0; font-size: 16px; font-weight: bold; color: #16a34a;">₹{topup.price_inr}</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Coins to Credit:</strong></td><td style="padding: 8px 0; font-weight: bold; color: #4f46e5;">{topup.total_coins} coins</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>UTR Reference:</strong></td><td style="padding: 8px 0; color: #0f172a;">{topup.utr_reference or 'None'}</td></tr>
            <tr><td style="padding: 8px 0; color: #64748b;"><strong>Submitted:</strong></td><td style="padding: 8px 0; color: #0f172a;">{time_str}</td></tr>
        </table>
        <div style="margin: 20px 0; text-align: center;">
            <p><strong>Payment Screenshot Proof:</strong></p>
            <img src="{signed_img_url}" alt="Payment Proof" style="max-width: 100%; max-height: 400px; border-radius: 6px; border: 1px solid #cbd5e1;" />
        </div>
        <p style="font-size: 13px; color: #64748b;">You can approve directly via WhatsApp by replying <code>APPROVE {topup.request_code}</code> or in the Admin Dashboard.</p>
    </div>
    """

    url = "https://api.brevo.com/v3/smtp/email"
    headers = {
        "api-key": brevo_key,
        "content-type": "application/json",
        "accept": "application/json",
    }
    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": admin_dest, "name": "Platform Admin"}],
        "subject": f"🪙 Action Required: Coin Top-up {topup.request_code} (₹{topup.price_inr}) - {ws_name}",
        "htmlContent": html_content,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            return resp.status_code in (200, 201)
    except Exception as exc:
        logger.warning("Brevo admin notification email error: %s", exc)
        return False


async def process_inbound_whatsapp_webhook(
    db: AsyncSession,
    *,
    from_phone: str,
    message_text: str,
    settings: Settings,
    button_payload: str | None = None,
) -> tuple[int, str]:
    """Processes incoming WhatsApp replies from the admin, executing approvals or rejections idempotently."""
    clean_sender = normalize_phone_number(from_phone)
    admin_phone = normalize_phone_number(settings.admin_notify_whatsapp)

    # 1. Enforce strict admin-only security gate
    if clean_sender != admin_phone:
        logger.warning(
            "[SECURITY GATE] Blocked unauthorized WhatsApp inbound from %s (Expected admin: %s). Message: %s",
            clean_sender,
            admin_phone,
            message_text[:100],
        )
        return 200, "Sender not authorized for platform administration."

    text = (button_payload or message_text).strip()
    logger.info("Processing authorized admin WhatsApp command from %s: '%s'", clean_sender, text)

    # 2. Parse command and request code
    # Patterns:
    # "APPROVE TP-4821", "APPROVE TP4821", "YES", "1", "APPROVE"
    # "REJECT TP-4821 Invalid UTR", "NO reason", "2 reason"
    parts = text.split()
    if not parts:
        return 200, "Empty message received."

    first_word = parts[0].upper()
    action = None
    target_code = None
    reason = None

    if first_word in ("APPROVE", "YES", "1", "CONFIRM", "OK"):
        action = "approve"
        if len(parts) > 1 and parts[1].upper().startswith("TP"):
            target_code = parts[1].upper()
    elif first_word in ("REJECT", "NO", "2", "DENY", "CANCEL"):
        action = "reject"
        if len(parts) > 1 and parts[1].upper().startswith("TP"):
            target_code = parts[1].upper()
            reason = " ".join(parts[2:]) if len(parts) > 2 else "Rejected by admin via WhatsApp"
        else:
            reason = " ".join(parts[1:]) if len(parts) > 1 else "Rejected by admin via WhatsApp"
    else:
        # Check if message contains TP-XXXX anywhere
        match = re.search(r"TP-[0-9A-F]{4,8}", text, re.IGNORECASE)
        if match:
            target_code = match.group(0).upper()
            if "APPROVE" in text.upper():
                action = "approve"
            elif "REJECT" in text.upper():
                action = "reject"

    if not action:
        help_msg = (
            "ℹ️ Unrecognized command. Reply:\n"
            "• `APPROVE TP-XXXX` (or `YES`)\n"
            "• `REJECT TP-XXXX <reason>` (or `NO <reason>`)"
        )
        return 200, help_msg

    # 3. Find topup request
    query = (
        select(CoinTopupRequest, Workspace.name, User.email)
        .join(Workspace, Workspace.id == CoinTopupRequest.workspace_id)
        .join(User, User.id == CoinTopupRequest.user_id)
    )

    if target_code:
        query = query.where(CoinTopupRequest.request_code == target_code)
    else:
        # If code not specified, pick the latest pending request
        query = query.where(CoinTopupRequest.status == "pending").order_by(desc(CoinTopupRequest.created_at)).limit(1)

    res = await db.execute(query)
    row = res.first()
    if row is None:
        err_msg = f"❌ Request {target_code or ''} not found or no pending top-up requests."
        logger.warning(err_msg)
        return 200, err_msg

    topup, ws_name, user_email = row

    # 4. Find super admin user ID for audit assignment
    admin_user_res = await db.execute(
        select(User.id).where(User.email == "jkrcalling4@gmail.com")
    )
    admin_user_id = admin_user_res.scalar_one_or_none() or topup.user_id

    # 5. Execute Action
    from app.modules.coins import service as coin_service

    if action == "approve":
        # Idempotency check: Already approved?
        if topup.status == "approved":
            time_str = format_ist_timestamp(topup.reviewed_at)
            return 200, f"ℹ️ Request {topup.request_code} was already approved on {time_str}. No double credit applied."
        if topup.status == "rejected":
            return 200, f"⚠️ Request {topup.request_code} was previously marked rejected. Cannot approve a rejected request."

        # Approve and credit coins idempotently
        approved_out = await coin_service.admin_approve_topup(
            db,
            request_id=topup.id,
            reviewer_id=admin_user_id,
            notes=f"Approved via WhatsApp by {clean_sender}",
        )
        topup.approved_via = "whatsapp"
        await db.flush()

        # Query updated wallet balance
        wallet_out = await coin_service.get_wallet_balance(db, workspace_id=topup.workspace_id)

        # Notify user via email
        await _notify_user_resolution(
            user_email=user_email,
            workspace_name=ws_name,
            total_coins=topup.total_coins,
            price_inr=topup.price_inr,
            is_approved=True,
            reason=None,
        )

        reply = (
            f"✅ *Approved {topup.request_code}*\n"
            f"🪙 *{topup.total_coins} coins* credited to *{ws_name}* (₹{topup.price_inr}).\n"
            f"💰 New Wallet Balance: *{wallet_out.balance_coins} coins*.\n"
            f"User ({user_email}) has been notified."
        )
        logger.info("Successfully approved topup %s via WhatsApp", topup.request_code)
        return 200, reply

    elif action == "reject":
        if topup.status != "pending":
            return 200, f"⚠️ Request {topup.request_code} already has status '{topup.status}'."

        await coin_service.admin_reject_topup(
            db,
            request_id=topup.id,
            reviewer_id=admin_user_id,
            notes=f"Rejected via WhatsApp: {reason or 'Invalid payment proof'}",
        )
        topup.approved_via = "whatsapp"
        await db.flush()

        # Notify user via email
        await _notify_user_resolution(
            user_email=user_email,
            workspace_name=ws_name,
            total_coins=topup.total_coins,
            price_inr=topup.price_inr,
            is_approved=False,
            reason=reason or "Payment verification could not be confirmed.",
        )

        reply = (
            f"❌ *Rejected {topup.request_code}*\n"
            f"Workspace: *{ws_name}*\n"
            f"Reason: {reason or 'Payment verification failed'}.\n"
            f"User ({user_email}) has been notified."
        )
        logger.info("Successfully rejected topup %s via WhatsApp", topup.request_code)
        return 200, reply

    return 200, "OK"


async def _notify_user_resolution(
    *,
    user_email: str,
    workspace_name: str,
    total_coins: int,
    price_inr: int,
    is_approved: bool,
    reason: str | None,
) -> None:
    """Sends resolution notification email to the customer who submitted the top-up."""
    import os
    brevo_key = os.getenv("BREVO_API_KEY")
    sender_email = os.getenv("BREVO_SENDER_EMAIL", "jkrcalling4@gmail.com")
    sender_name = os.getenv("BREVO_SENDER_NAME", "JKR AI Calling")

    if not brevo_key or not user_email:
        return

    subject = (
        f"🪙 Coins Credited: Your top-up for {workspace_name} is approved!"
        if is_approved
        else f"⚠️ Top-up Update for {workspace_name}"
    )

    if is_approved:
        content = (
            f"<p>Great news! Your payment of <strong>₹{price_inr}</strong> has been verified.</p>"
            f"<p><strong>{total_coins} coins</strong> have been added to your <strong>{workspace_name}</strong> wallet.</p>"
            f"<p>You can now continue making AI calls without interruption.</p>"
        )
    else:
        content = (
            f"<p>Your recent top-up request for <strong>{workspace_name}</strong> was reviewed.</p>"
            f"<p>Unfortunately, it could not be approved for the following reason:</p>"
            f"<blockquote style='background:#f8fafc; padding:10px; border-left:4px solid #ef4444;'>{reason}</blockquote>"
            f"<p>Please verify your UTR reference or submit a fresh receipt in the dashboard.</p>"
        )

    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 550px; margin: 0 auto; padding: 20px; border: 1px solid #e2e8f0; border-radius: 8px;">
        <h2 style="color: {'#16a34a' if is_approved else '#dc2626'}; margin-top: 0;">{'Top-up Approved' if is_approved else 'Top-up Not Approved'}</h2>
        {content}
        <p style="margin-top: 25px; font-size: 13px; color: #64748b;">JKR AI Calling Platform &bull; Customer Care</p>
    </div>
    """

    url = "https://api.brevo.com/v3/smtp/email"
    headers = {"api-key": brevo_key, "content-type": "application/json"}
    payload = {
        "sender": {"name": sender_name, "email": sender_email},
        "to": [{"email": user_email}],
        "subject": subject,
        "htmlContent": html,
    }
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            await client.post(url, json=payload, headers=headers)
    except Exception as exc:
        logger.warning("Failed to send user resolution email: %s", exc)
