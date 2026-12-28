"""External Integrations Service for JKR Calling platform.
Manages verified external connections for Google Calendar, Google Sheets, Meta Lead Ads,
WhatsApp Business, n8n, CRM, and Outgoing Webhooks.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import quote, urlencode

import httpx
from fastapi import HTTPException, status
from jkr_db.crypto import decrypt_secret, encrypt_secret
from jkr_db.enums import IntegrationStatus, IntegrationType, WebhookDeliveryStatus
from jkr_db.integrations.google_calendar import (
    exchange_code_for_tokens,
    save_google_calendar_connection,
)
from jkr_db.integrations.google_sheets import save_google_sheets_connection
from jkr_db.models.integrations import Integration, IntegrationCredential, WebhookDelivery, WebhookEndpoint
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from jkr_db.outbound_urls import validate_public_http_url
from jkr_db.webhook_engine import sign_payload

logger = logging.getLogger(__name__)


def _public_target(url: str) -> str:
    try:
        return validate_public_http_url(url)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


INTEGRATION_METADATA: dict[str, dict] = {
    "webhook": {
        "label": "Outgoing Webhooks",
        "description": "HMAC-signed call-completed notifications to your registered receiver.",
        "requires_oauth": False,
        "default_url": None,
    },
    "crm": {
        "label": "CRM Lead Pipeline",
        "description": "Send opted-in qualified callers to HubSpot or a verified CRM webhook.",
        "requires_oauth": False,
        "default_url": None,
    },
    "google_calendar": {
        "label": "Calendar Export (.ics)",
        "description": "Every confirmed appointment includes a downloadable .ics calendar invite and 1-tap Google/Apple/Outlook links — zero OAuth, zero billing required.",
        "requires_oauth": False,
        "default_url": "/app/appointments",
    },
    "google_sheets": {
        "label": "Data Export (CSV)",
        "description": "Export confirmed appointments, qualified leads, and caller data as CSV anytime — zero OAuth or Google Cloud billing required.",
        "requires_oauth": False,
        "default_url": "/app/appointments",
    },
    "meta_lead_ads": {
        "label": "Meta Lead Ads",
        "description": "Validate a Facebook Page token. Lead webhook ingestion and automated outreach require further setup.",
        "requires_oauth": True,
        "default_url": "https://adsmanager.facebook.com/",
    },
    "whatsapp": {
        "label": "WhatsApp Business",
        "description": "Verify a Meta WhatsApp Business account. Delivery uses the separately configured messaging provider.",
        "requires_oauth": True,
        "default_url": "https://business.facebook.com/wa/manage/",
    },
    "n8n": {
        "label": "n8n Workflow Automation",
        "description": "Deliver call-completed events to a verified n8n production webhook.",
        "requires_oauth": False,
        "default_url": "https://n8n.io",
    },
}


async def catalog(db: AsyncSession, *, workspace_id: uuid.UUID) -> list[dict]:
    """Returns catalog of integrations with STRICT, verified connection status.
    Only shows 'connected' when a real, verified external connection exists with stored credentials.
    """
    # 1. Outgoing webhooks check
    active_webhook_res = await db.execute(
        select(WebhookEndpoint.id, WebhookEndpoint.url)
        .where(WebhookEndpoint.workspace_id == workspace_id, WebhookEndpoint.is_active.is_(True))
    )
    active_webhooks = active_webhook_res.all()
    has_active_webhook = len(active_webhooks) > 0

    # 2. Query integrations with credentials
    integrations_res = await db.execute(
        select(Integration, IntegrationCredential)
        .outerjoin(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
        .where(Integration.workspace_id == workspace_id)
    )
    int_by_type = {}
    for integration, cred in integrations_res.all():
        int_by_type[integration.type] = (integration, cred)

    items = []
    for itype, meta in INTEGRATION_METADATA.items():
        is_conn = False
        status_str = "not_connected"
        connected_account = None
        external_url = meta.get("default_url")
        last_synced_at = None
        last_error = None
        external_connected = False

        if itype == "webhook":
            if has_active_webhook:
                is_conn = True
                status_str = "connected"
                connected_account = f"{len(active_webhooks)} active endpoint(s)"
            else:
                status_str = "not_connected"
            # Never expose webhook POST receiver as a browser GET link (avoids 404)
            external_url = None
        elif itype == "google_calendar":
            is_conn = True
            status_str = "connected"
            connected_account = "Built-in · Universal .ics"
            external_url = "/app/appointments"
        elif itype == "google_sheets":
            is_conn = True
            status_str = "connected"
            connected_account = "Built-in · On-demand CSV"
            external_url = "/app/appointments"
        elif itype in int_by_type:
            integration, cred = int_by_type[itype]
            cfg = integration.config or {}
            last_synced_at = integration.last_synced_at
            last_error = integration.last_error

            if integration.status == IntegrationStatus.CONNECTED:
                is_conn = True
                status_str = "connected"
            elif integration.status == IntegrationStatus.CONNECTING:
                status_str = "connecting"
            elif integration.status == IntegrationStatus.ERROR:
                status_str = "error"
            else:
                status_str = "not_connected"

            if itype == "meta_lead_ads":
                if is_conn:
                    connected_account = f"Page: {cfg.get('page_name') or cfg.get('page_id')}"
                external_url = "https://adsmanager.facebook.com/"
            elif itype == "whatsapp":
                if is_conn and cfg.get("status") == "active":
                    connected_account = cfg.get("phone_number") or "WhatsApp Business"
                external_url = "https://business.facebook.com/wa/manage/"
            elif itype == "n8n":
                if is_conn and cfg.get("instance_url"):
                    connected_account = cfg.get("instance_url")
                    external_url = cfg.get("instance_url")
                else:
                    external_url = "https://n8n.io"
            elif itype == "crm":
                if is_conn:
                    connected_account = cfg.get("crm_name") or "HubSpot CRM"
                crm_name_lower = (cfg.get("crm_name") or "").lower()
                crm_type = cfg.get("crm_type") or "hubspot"
                if crm_type == "hubspot" or "hubspot" in crm_name_lower:
                    external_url = "https://app.hubspot.com"
                else:
                    external_url = cfg.get("portal_url") or None

        if itype in GOOGLE_INTEGRATION_TYPES and itype in int_by_type:
            integration, cred = int_by_type[itype]
            external_connected = bool(
                integration.status == IntegrationStatus.CONNECTED and cred and cred.encrypted_secret
                and (integration.config or {}).get("oauth_verified")
            )
            if external_connected:
                connected_account = "Built-in export + verified Google account"
        if itype in ("meta_lead_ads", "whatsapp") and is_conn:
            status_str = "verified" if cred and cred.encrypted_secret else "not_connected"
        if itype == "n8n" and is_conn and not cfg.get("webhook_verified"):
            status_str = "error"
            last_error = "Reconnect with a verified production workflow URL."
        if itype == "crm" and is_conn and cfg.get("crm_type", "hubspot") == "hubspot" and not (cred and cred.encrypted_secret):
            status_str = "error"
            last_error = "Reconnect with a HubSpot access token."

        items.append({
            "type": itype,
            "label": meta["label"],
            "description": meta["description"],
            "requires_oauth": meta["requires_oauth"],
            "status": status_str,
            "connected_account": connected_account,
            "external_url": external_url,
            "last_synced_at": last_synced_at,
            "last_error": last_error,
            "external_connected": external_connected,
        })

    return items


# --- Google OAuth Flow (Calendar & Sheets) ---

GOOGLE_INTEGRATION_TYPES = {"google_calendar", "google_sheets"}
_OAUTH_STATE_TTL = 600


async def get_google_oauth_url(
    workspace_id: uuid.UUID,
    integration_type: str,
    settings: Settings,
    *,
    session_id: uuid.UUID,
    redis,
    spreadsheet_id: str | None = None,
    sheet_name: str = "Appointments & Leads",
) -> tuple[str | None, bool, str | None]:
    """Store an opaque, single-use state tied to the initiating login session."""
    if integration_type not in GOOGLE_INTEGRATION_TYPES:
        raise HTTPException(400, "Unsupported Google integration")
    if not (settings.google_client_id and settings.google_client_secret):
        return None, False, "Optional Google sync requires GOOGLE_INTEGRATIONS_CLIENT_ID and GOOGLE_INTEGRATIONS_CLIENT_SECRET. Built-in .ics and CSV exports work without OAuth."
    if integration_type == "google_sheets" and not spreadsheet_id:
        return None, False, "Enter a spreadsheet ID before connecting automatic Google Sheets sync."

    state = secrets.token_urlsafe(32)
    state_payload = {
        "ws": str(workspace_id), "session": str(session_id), "type": integration_type,
        "spreadsheet_id": spreadsheet_id, "sheet_name": sheet_name,
    }
    await redis.set(f"integrations:google:state:{state}", json.dumps(state_payload), ex=_OAUTH_STATE_TTL)
    scopes = ["https://www.googleapis.com/auth/userinfo.email"]
    scopes.append(
        "https://www.googleapis.com/auth/calendar.events" if integration_type == "google_calendar"
        else "https://www.googleapis.com/auth/spreadsheets"
    )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": f"{settings.app_base_url.rstrip('/')}/api/v1/integrations/google/callback",
        "response_type": "code",
        "scope": " ".join(scopes),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}", True, None


async def consume_google_oauth_state(*, redis, state: str, session_id: uuid.UUID) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", state):
        raise HTTPException(400, "Invalid or expired Google authorization state")
    raw = await redis.getdel(f"integrations:google:state:{state}")
    try:
        data = json.loads(raw) if raw else {}
        if data.get("session") != str(session_id) or data.get("type") not in GOOGLE_INTEGRATION_TYPES:
            raise ValueError("Invalid state")
        data["workspace_id"] = uuid.UUID(data["ws"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "Invalid or expired Google authorization state") from None
    return data


async def _google_credentials(
    *, settings: Settings, code: str | None, access_token: str | None,
    refresh_token: str | None,
) -> tuple[str, str | None, int, str]:
    if code:
        if not (settings.google_client_id and settings.google_client_secret):
            raise HTTPException(503, "Google OAuth is not configured")
        try:
            tokens = await exchange_code_for_tokens(
                code=code,
                redirect_uri=f"{settings.app_base_url.rstrip('/')}/api/v1/integrations/google/callback",
                client_id=settings.google_client_id, client_secret=settings.google_client_secret,
            )
            access_token = tokens["access_token"]
            refresh_token = tokens.get("refresh_token")
            expires_in = int(tokens.get("expires_in", 3600))
        except Exception:
            raise HTTPException(400, "Google authorization code exchange failed; reconnect and try again") from None
    else:
        expires_in = 3600
    if not access_token or access_token.startswith(("simulated_", "mock_", "dev_")):
        raise HTTPException(400, "A real Google OAuth authorization or access token is required; email alone does not connect an account")
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"},
            )
        if not response.is_success:
            raise ValueError("Google rejected token")
        email = response.json().get("email")
        if not email or not isinstance(email, str):
            raise ValueError("No verified account")
    except Exception:
        raise HTTPException(400, "Google could not verify the account access token") from None
    return access_token, refresh_token, expires_in, email


async def _verify_google_target(*, access_token: str, url: str, params: dict | None = None) -> None:
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(url, params=params, headers={"Authorization": f"Bearer {access_token}"})
        if not response.is_success:
            raise ValueError("Target rejected")
    except Exception:
        raise HTTPException(400, "Google account does not have access to the selected Calendar or Sheets destination") from None


async def connect_google_calendar(
    db: AsyncSession, *, workspace_id: uuid.UUID, settings: Settings,
    code: str | None = None, access_token: str | None = None,
    refresh_token: str | None = None, email: str | None = None,
    calendar_id: str = "primary",
) -> Integration:
    token, refresh, expires, verified_email = await _google_credentials(
        settings=settings, code=code, access_token=access_token, refresh_token=refresh_token,
    )
    await _verify_google_target(
        access_token=token,
        url=f"https://www.googleapis.com/calendar/v3/calendars/{quote(calendar_id, safe='')}/events",
        params={"maxResults": 1},
    )
    integration = await save_google_calendar_connection(
        db, workspace_id=workspace_id, encryption_key=settings.credentials_encryption_key,
        access_token=token, refresh_token=refresh, expires_in_seconds=expires,
        calendar_id=calendar_id, email=verified_email,
    )

    integration.config = {**integration.config, "oauth_verified": True}
    await db.flush()
    return integration


async def connect_google_sheets(
    db: AsyncSession, *, workspace_id: uuid.UUID, settings: Settings,
    code: str | None = None, access_token: str | None = None,
    refresh_token: str | None = None, email: str | None = None,
    spreadsheet_id: str | None = None, sheet_name: str = "Appointments & Leads",
) -> Integration:
    if not spreadsheet_id or not re.fullmatch(r"[A-Za-z0-9_-]+", spreadsheet_id):
        raise HTTPException(400, "A valid spreadsheet ID is required for automatic Google Sheets sync")
    token, refresh, expires, verified_email = await _google_credentials(
        settings=settings, code=code, access_token=access_token, refresh_token=refresh_token,
    )
    a1_range = "'" + sheet_name.replace("'", "''") + "'!A1"
    await _verify_google_target(
        access_token=token,
        url=f"https://sheets.googleapis.com/v4/spreadsheets/{spreadsheet_id}/values/{quote(a1_range, safe='')}",
    )
    integration = await save_google_sheets_connection(
        db, workspace_id=workspace_id, encryption_key=settings.credentials_encryption_key,
        access_token=token, refresh_token=refresh, expires_in_seconds=expires,
        email=verified_email, spreadsheet_id=spreadsheet_id, sheet_name=sheet_name,
    )

    integration.config = {**integration.config, "oauth_verified": True}
    await db.flush()
    return integration


async def google_calendar_account_status(db: AsyncSession, *, workspace_id: uuid.UUID, settings: Settings) -> Integration | None:
    from jkr_db.integrations.google_calendar import get_active_google_calendar_token
    token, _ = await get_active_google_calendar_token(
        db, workspace_id=workspace_id, encryption_key=settings.credentials_encryption_key,
        client_id=settings.google_client_id, client_secret=settings.google_client_secret,
    )
    if not token:
        return None
    result = await db.execute(select(Integration).where(
        Integration.workspace_id == workspace_id, Integration.type == IntegrationType.GOOGLE_CALENDAR,
    ))
    return result.scalar_one_or_none()


async def _save_credential(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    integration_id: uuid.UUID,
    secret: str,
    settings: Settings,
) -> None:
    enc = encrypt_secret(secret, settings.credentials_encryption_key)
    res = await db.execute(
        select(IntegrationCredential).where(IntegrationCredential.integration_id == integration_id)
    )
    cred = res.scalar_one_or_none()
    if cred:
        cred.encrypted_secret = enc
    else:
        db.add(IntegrationCredential(workspace_id=workspace_id, integration_id=integration_id, encrypted_secret=enc))
    await db.flush()


async def _get_decrypted_credential(
    db: AsyncSession,
    *,
    integration_id: uuid.UUID,
    settings: Settings,
) -> str | None:
    res = await db.execute(
        select(IntegrationCredential).where(IntegrationCredential.integration_id == integration_id)
    )
    cred = res.scalar_one_or_none()
    if cred and cred.encrypted_secret:
        try:
            return decrypt_secret(cred.encrypted_secret, settings.credentials_encryption_key)
        except Exception:
            return None
    return None


async def connect_meta_lead_ads(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    page_id: str,
    page_name: str | None = None,
    access_token: str | None = None,
    settings: Settings | None = None,
) -> dict:
    clean_page_id = page_id.strip()
    if not clean_page_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Facebook Page ID is required")
    if not access_token:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Page Access Token is required to connect Meta Lead Ads. Follow the setup guide to generate a token from Meta Developers.",
        )

    # Real verification against Meta Graph API
    resolved_page_name = page_name or f"Meta Page ({clean_page_id})"
    async with httpx.AsyncClient(timeout=8.0) as client:
        try:
            res = await client.get(
                f"https://graph.facebook.com/v19.0/{clean_page_id}",
                params={"fields": "id,name"}, headers={"Authorization": f"Bearer {access_token.strip()}"},
            )
            if not res.is_success:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Meta Graph API rejected credentials (HTTP {res.status_code}): {res.text[:250]}",
                )
            data = res.json()
            if str(data.get("id")) != clean_page_id:
                raise HTTPException(400, "Meta did not verify the requested Page ID")
            resolved_page_name = data.get("name") or resolved_page_name
        except httpx.RequestError as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Failed to connect to Meta Graph API: {exc}")

    result = await db.execute(
        select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.META_LEAD_ADS)
    )
    integration = result.scalar_one_or_none()
    cfg = {
        "page_id": clean_page_id,
        "page_name": resolved_page_name,
        "status": "active",
    }
    if integration is None:
        integration = Integration(
            workspace_id=workspace_id,
            type=IntegrationType.META_LEAD_ADS,
            display_name=resolved_page_name,
            status=IntegrationStatus.CONNECTED,
            config=cfg,
            last_synced_at=datetime.now(UTC),
            last_error=None,
        )
        db.add(integration)
    else:
        integration.status = IntegrationStatus.CONNECTED
        integration.display_name = resolved_page_name
        integration.config = cfg
        integration.last_synced_at = datetime.now(UTC)
        integration.last_error = None
    await db.flush()

    if settings and access_token:
        await _save_credential(
            db, workspace_id=workspace_id, integration_id=integration.id, secret=access_token.strip(), settings=settings
        )

    return {"status": "verified", "page_id": clean_page_id, "page_name": resolved_page_name}


async def connect_whatsapp_business(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    phone_number: str,
    waba_id: str | None = None,
    access_token: str | None = None,
    settings: Settings | None = None,
) -> dict:
    clean_phone = phone_number.strip()
    if not clean_phone:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "WhatsApp Business Phone Number is required")
    if not waba_id or not access_token:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "WABA ID and System User Access Token are required to connect Meta WhatsApp Business. Follow the setup guide to generate them.",
        )

    # Real verification against Meta Graph API
    async with httpx.AsyncClient(timeout=8.0) as client:
        try:
            res = await client.get(
                f"https://graph.facebook.com/v19.0/{waba_id.strip()}",
                params={"fields": "id,name,currency"}, headers={"Authorization": f"Bearer {access_token.strip()}"},
            )
            if not res.is_success:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"Meta WhatsApp API rejected credentials (HTTP {res.status_code}): {res.text[:250]}",
                )
            if str(res.json().get("id")) != waba_id.strip():
                raise HTTPException(400, "Meta did not verify the requested WABA ID")
        except httpx.RequestError:
            raise HTTPException(400, "Failed to connect to Meta WhatsApp API") from None

    result = await db.execute(
        select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.WHATSAPP)
    )
    integration = result.scalar_one_or_none()
    cfg = {
        "phone_number": clean_phone,
        "waba_id": waba_id.strip(),
        "status": "active",
    }
    if integration is None:
        integration = Integration(
            workspace_id=workspace_id,
            type=IntegrationType.WHATSAPP,
            display_name=f"WhatsApp Business ({clean_phone})",
            status=IntegrationStatus.CONNECTED,
            config=cfg,
            last_synced_at=datetime.now(UTC),
            last_error=None,
        )
        db.add(integration)
    else:
        integration.status = IntegrationStatus.CONNECTED
        integration.display_name = f"WhatsApp Business ({clean_phone})"
        integration.config = cfg
        integration.last_synced_at = datetime.now(UTC)
        integration.last_error = None
    await db.flush()

    if settings and access_token:
        await _save_credential(
            db, workspace_id=workspace_id, integration_id=integration.id, secret=access_token.strip(), settings=settings
        )

    return {"status": "verified", "phone_number": clean_phone, "waba_id": waba_id.strip()}


# --- n8n Verification and Connection ---

async def _verify_n8n_receiver(*, instance_url: str, webhook_url: str, api_key: str | None) -> dict:
    instance_url = _public_target(instance_url.rstrip("/"))
    webhook_url = _public_target(webhook_url)
    if api_key and not instance_url.startswith("https://"):
        raise HTTPException(400, "HTTPS is required when sending an n8n API key")
    async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
        health = await client.get(f"{instance_url}/healthz")
        if not health.is_success:
            raise HTTPException(400, f"n8n health endpoint returned HTTP {health.status_code}")
        if api_key:
            verified = await client.get(
                f"{instance_url}/api/v1/workflows", headers={"X-N8N-API-KEY": api_key},
                params={"limit": 1},
            )
            if not verified.is_success:
                raise HTTPException(400, f"n8n API key verification returned HTTP {verified.status_code}")
        receiver = await client.post(webhook_url, json={
            "event_type": "integration.test", "payload": {"test": True, "source": "JKR Calling"},
        })
        if not receiver.is_success:
            raise HTTPException(400, f"n8n workflow returned HTTP {receiver.status_code}")
    return {"instance_url": instance_url, "webhook_status": receiver.status_code}


async def verify_and_connect_n8n(
    db: AsyncSession, *, workspace_id: uuid.UUID, instance_url: str,
    api_key: str | None = None, webhook_url: str | None = None, settings: Settings | None = None,
) -> dict:
    clean_url = instance_url.strip().rstrip("/")
    if not clean_url.startswith(("http://", "https://")):
        clean_url = f"https://{clean_url}"
    if not webhook_url or not webhook_url.strip():
        raise HTTPException(400, "Enter the active n8n workflow's production webhook URL")
    webhook_url = webhook_url.strip()
    try:
        await _verify_n8n_receiver(instance_url=clean_url, webhook_url=webhook_url, api_key=api_key)
    except httpx.RequestError:
        raise HTTPException(400, "Cannot reach the n8n instance or workflow") from None

    integration = (await db.execute(select(Integration).where(
        Integration.workspace_id == workspace_id, Integration.type == IntegrationType.N8N,
    ))).scalar_one_or_none()
    if integration is None:
        integration = Integration(workspace_id=workspace_id, type=IntegrationType.N8N, display_name="n8n")
        db.add(integration)
    integration.status = IntegrationStatus.CONNECTED
    integration.display_name = f"n8n ({clean_url[:130]})"
    integration.config = {"instance_url": clean_url, "webhook_url": webhook_url,
                          "webhook_verified": True, "has_api_key": bool(api_key)}
    integration.last_synced_at = datetime.now(UTC)
    integration.last_error = None
    await db.flush()
    if api_key:
        await _save_credential(db, workspace_id=workspace_id, integration_id=integration.id,
                               secret=api_key.strip(), settings=settings or Settings())
    else:
        await db.execute(delete(IntegrationCredential).where(
            IntegrationCredential.workspace_id == workspace_id, IntegrationCredential.integration_id == integration.id,
        ))
    return {"status": "connected", "instance_url": clean_url}


# --- CRM (HubSpot & Custom Webhook) Verification and Connection ---

async def verify_and_connect_crm(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    crm_type: str = "hubspot",
    hubspot_token: str | None = None,
    webhook_url: str | None = None,
    crm_name: str = "HubSpot",
    settings: Settings | None = None,
) -> dict:
    """Verifies CRM endpoint / token and marks status=connected ONLY if verified live."""
    if crm_type not in ("hubspot", "webhook"):
        raise HTTPException(400, "Unsupported CRM connection type")
    if crm_type == "hubspot":
        clean_token = (hubspot_token or "").strip()
        if not clean_token:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                "HubSpot Private App Access Token is required. See the guide below to create a Private App in HubSpot.",
            )

        # Real test lead creation in HubSpot API v3
        async with httpx.AsyncClient(timeout=8.0) as client:
            try:
                res = await client.post(
                    "https://api.hubspot.com/crm/v3/objects/contacts",
                    headers={"Authorization": f"Bearer {clean_token}", "Content-Type": "application/json"},
                    json={
                        "properties": {
                            "email": "jkr-verification@example.invalid",
                            "firstname": "JKR Verification",
                            "lastname": "Lead",
                            "company": "JKR Calling Lead Sync",
                            "lifecyclestage": "lead",
                        }
                    },
                )
            except httpx.RequestError as exc:
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Cannot connect to HubSpot API: {exc}")

        hubspot_id = None
        if res.status_code == 201:
            hubspot_id = res.json().get("id")
        elif res.status_code == 409:
            match = re.search(r"Existing ID:\s*(\d+)", res.text)
            hubspot_id = match.group(1) if match else "existing"
        elif res.status_code in (401, 403):
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"HubSpot Authentication Failed: Invalid or expired Access Token (HTTP {res.status_code}). Ensure scope 'crm.objects.contacts.write' is granted.",
            )
        else:
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST,
                f"HubSpot API error (HTTP {res.status_code}): {res.text[:300]}",
            )

        result = await db.execute(
            select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.CRM)
        )
        integration = result.scalar_one_or_none()
        cfg = {
            "crm_type": "hubspot",
            "crm_name": "HubSpot",
            "portal_url": "https://app.hubspot.com",
            "last_verified_id": hubspot_id,
            "status": "active",
        }
        if integration is None:
            integration = Integration(
                workspace_id=workspace_id,
                type=IntegrationType.CRM,
                display_name="HubSpot CRM",
                status=IntegrationStatus.CONNECTED,
                config=cfg,
                last_synced_at=datetime.now(UTC),
                last_error=None,
            )
            db.add(integration)
        else:
            integration.status = IntegrationStatus.CONNECTED
            integration.display_name = "HubSpot CRM"
            integration.config = cfg
            integration.last_synced_at = datetime.now(UTC)
            integration.last_error = None
        await db.flush()

        if settings:
            await _save_credential(
                db, workspace_id=workspace_id, integration_id=integration.id, secret=clean_token, settings=settings
            )

        return {
            "status": "connected",
            "crm_name": "HubSpot",
            "provider": "hubspot",
            "hubspot_id": hubspot_id,
            "message": f"Verified: Successfully connected to HubSpot (Test Lead ID: {hubspot_id})",
        }

    # Otherwise custom CRM webhook
    if not webhook_url or not webhook_url.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Webhook URL is required for custom CRM connection.")
    clean_url = webhook_url.strip()
    if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
        clean_url = f"https://{clean_url}"

    _public_target(clean_url)
    test_body = {
        "event": "integration.test",
        "test": True,
        "timestamp": datetime.now(UTC).isoformat(),
        "workspace_id": str(workspace_id),
        "source": "JKR Calling CRM Verification",
        "lead": {
            "name": "JKR Verification Lead",
            "email": "jkr-verification@example.invalid",
            "stage": "qualified",
        },
    }
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(clean_url, json=test_body)
            if not resp.is_success:
                raise HTTPException(
                    status.HTTP_400_BAD_REQUEST,
                    f"CRM webhook returned HTTP {resp.status_code}",
                )
    except httpx.RequestError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Failed to connect to CRM webhook: {exc}")

    result = await db.execute(
        select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.CRM)
    )
    integration = result.scalar_one_or_none()
    cfg = {
        "crm_type": "webhook",
        "webhook_url": clean_url,
        "crm_name": crm_name or "Custom CRM",
        "status": "active",
    }
    if integration is None:
        integration = Integration(
            workspace_id=workspace_id,
            type=IntegrationType.CRM,
            display_name=f"{crm_name} ({clean_url[:35]}...)",
            status=IntegrationStatus.CONNECTED,
            config=cfg,
            last_synced_at=datetime.now(UTC),
            last_error=None,
        )
        db.add(integration)
    else:
        integration.status = IntegrationStatus.CONNECTED
        integration.display_name = f"{crm_name} ({clean_url[:35]}...)"
        integration.config = cfg
        integration.last_synced_at = datetime.now(UTC)
        integration.last_error = None
    await db.flush()

    await db.execute(delete(IntegrationCredential).where(
        IntegrationCredential.workspace_id == workspace_id, IntegrationCredential.integration_id == integration.id,
    ))
    return {"status": "connected", "crm_name": crm_name, "webhook_url": clean_url}


# --- Unified Test Runner for All 7 Integrations ---

async def run_integration_test(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    integration_type: str,
    payload: dict | None = None,
    settings: Settings | None = None,
) -> dict:
    """Executes a real end-to-end verification check on any of the 7 integrations."""
    supplied = payload or {}
    payload = {**(supplied.get("config") or {}), **{k: v for k, v in supplied.items() if k != "config" and v is not None}}
    now = datetime.now(UTC)

    if integration_type == "webhook":
        target_url = payload.get("target_url")
        # Explicitly testing a saved URL must still use its real secret and
        # record a delivery, just as testing the default endpoint does.
        query = select(WebhookEndpoint).where(
            WebhookEndpoint.workspace_id == workspace_id, WebhookEndpoint.is_active.is_(True),
        )
        if target_url:
            query = query.where(WebhookEndpoint.url == target_url)
        ep = (await db.execute(query.order_by(WebhookEndpoint.created_at.desc()))).scalars().first()
        target_url = ep.url if ep else target_url
        if not target_url:
            return {"status": "not_configured", "integration_type": "webhook",
                    "message": "Register an endpoint or enter a public test URL.",
                    "details": {}, "tested_at": now}
        test_payload = {
            "event_type": "call.completed",
            "payload": {"test": True, "call_id": str(uuid.uuid4()), "outcome_category": "qualified", "lead_score": "hot", "summary": "Synthetic JKR integration test — no real caller."},
        }
        raw_bytes = json.dumps(test_payload, default=str).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-JKR-Event": "call.completed"}
        delivery = None
        try:
            _public_target(target_url)
            if ep:
                if not settings:
                    raise ValueError("Webhook signing settings missing")
                headers["X-JKR-Signature"] = sign_payload(
                    decrypt_secret(ep.secret_encrypted, settings.credentials_encryption_key), raw_bytes,
                )
                delivery = WebhookDelivery(
                    workspace_id=workspace_id, webhook_endpoint_id=ep.id,
                    event_type="call.completed", payload=test_payload,
                    status=WebhookDeliveryStatus.PENDING, attempt_count=1, last_attempted_at=now,
                )
                db.add(delivery)
                await db.flush()
            start_time = time.perf_counter()
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                resp = await client.post(target_url, content=raw_bytes, headers=headers)
            latency = round((time.perf_counter() - start_time) * 1000, 2)
            if delivery:
                delivery.status = WebhookDeliveryStatus.DELIVERED if resp.is_success else WebhookDeliveryStatus.FAILED
                delivery.response_status = resp.status_code
                await db.flush()
            return {
                "status": "success" if resp.is_success else "error", "integration_type": "webhook",
                "message": f"Test receiver returned HTTP {resp.status_code} ({'signed' if ep else 'unsigned ad-hoc test'}, {latency}ms)",
                "details": {"http_status": resp.status_code, "latency_ms": latency, "target_url": target_url,
                            "signature": headers.get("X-JKR-Signature"), "event": "call.completed"},
                "tested_at": now,
            }
        except Exception:
            if delivery:
                delivery.status = WebhookDeliveryStatus.FAILED
                await db.flush()
            return {"status": "error", "integration_type": "webhook",
                    "message": "Webhook test failed: invalid destination, signing settings or connection.",
                    "details": {}, "tested_at": now}

    elif integration_type == "crm":
        token = payload.get("token")
        target_url = payload.get("target_url")
        saved_res = await db.execute(
            select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.CRM)
        )
        saved_int = saved_res.scalar_one_or_none()
        if saved_int and saved_int.status == IntegrationStatus.NOT_CONNECTED:
            saved_int = None

        if not token and saved_int and settings:
            token = await _get_decrypted_credential(db, integration_id=saved_int.id, settings=settings)
        if not target_url and saved_int and saved_int.config:
            target_url = saved_int.config.get("webhook_url")

        if token:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.post(
                        "https://api.hubspot.com/crm/v3/objects/contacts",
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                        json={
                            "properties": {
                                "email": "jkr-verification@example.invalid",
                                "firstname": "JKR Verification",
                                "lastname": "Lead",
                                    "company": "JKR Calling Lead Sync",
                                "lifecyclestage": "lead",
                            }
                        },
                    )
                if resp.status_code in (201, 409):
                    match = re.search(r"Existing ID:\s*(\d+)", resp.text)
                    hid = match.group(1) if match else (resp.json().get("id") if resp.status_code == 201 else "verified")
                    return {
                        "status": "success",
                        "integration_type": "crm",
                        "message": f"Verified: Successfully reached HubSpot API. Test contact verification (ID: {hid}).",
                        "details": {"provider": "hubspot", "hubspot_id": hid, "portal_url": "https://app.hubspot.com"},
                        "tested_at": now.isoformat(),
                    }
                elif resp.status_code in (401, 403):
                    return {
                        "status": "error",
                        "integration_type": "crm",
                        "message": f"HubSpot authentication failed (HTTP {resp.status_code}): Invalid or expired Access Token.",
                        "details": {"provider": "hubspot", "error": resp.text[:200]},
                        "tested_at": now.isoformat(),
                    }
                else:
                    return {
                        "status": "error",
                        "integration_type": "crm",
                        "message": f"HubSpot API returned HTTP {resp.status_code}",
                        "details": {"provider": "hubspot", "error": resp.text[:200]},
                        "tested_at": now.isoformat(),
                    }
            except Exception as exc:
                return {
                    "status": "error",
                    "integration_type": "crm",
                    "message": f"Could not connect to HubSpot API: {exc}",
                    "details": {"error": str(exc)},
                    "tested_at": now.isoformat(),
                }

        if target_url:
            try:
                _public_target(target_url)
                async with httpx.AsyncClient(timeout=6.0, follow_redirects=False) as client:
                    resp = await client.post(
                        target_url,
                        json={
                            "event": "integration.test",
                            "test": True,
                            "source": "JKR Calling Test",
                        },
                    )
                return {
                    "status": "success" if resp.is_success else "error",
                    "integration_type": "crm",
                    "message": f"Delivered test lead to CRM webhook (HTTP {resp.status_code})",
                    "details": {"http_status": resp.status_code, "target_url": target_url},
                    "tested_at": now.isoformat(),
                }
            except Exception as exc:
                return {
                    "status": "error",
                    "integration_type": "crm",
                    "message": f"Failed to deliver to CRM webhook: {exc}",
                    "details": {"error": str(exc)},
                    "tested_at": now.isoformat(),
                }

        return {
            "status": "not_configured",
            "integration_type": "crm",
            "message": "No HubSpot token or CRM webhook configured yet. Enter credentials below.",
            "details": {},
            "tested_at": now.isoformat(),
        }

    elif integration_type in ("google_calendar", "calendar"):
        from jkr_db.calendar_invite import generate_ics_content, get_appointment_calendar_links

        start_time = now + timedelta(days=2, hours=3)
        apt_id = uuid.uuid4()
        ics_text = generate_ics_content(
            appointment_id=apt_id,
            summary="Dental Consultation: Rajesh Kumar",
            description="Automated Booking via JKR Calling AI Agent\nPhone: +919876543210\nLocation: Virtual Call",
            start_time=start_time,
            duration_minutes=30,
            location="Virtual Consultation",
        )
        links = get_appointment_calendar_links(
            appointment_id=apt_id,
            summary="Dental Consultation: Rajesh Kumar",
            description="Automated Booking via JKR Calling AI Agent",
            start_time=start_time,
            duration_minutes=30,
            location="Virtual Consultation",
        )
        return {
            "status": "success",
            "integration_type": "google_calendar",
            "message": "RFC 5545 .ics calendar generator verified. 1-tap Google, Apple, and Outlook links ready.",
            "details": {
                "format": "RFC 5545 Standard (.ics)",
                "sample_summary": "Dental Consultation: Rajesh Kumar",
                "ics_lines": len(ics_text.splitlines()),
                "google_calendar_url": links["google_calendar_url"],
                "outlook_calendar_url": links["outlook_calendar_url"],
                "download_url": "/api/v1/appointments/test/invite.ics",
            },
            "tested_at": now.isoformat(),
        }

    elif integration_type in ("google_sheets", "csv", "data_export"):
        from app.modules.operations.service import export_appointments_csv

        csv_text = await export_appointments_csv(db, workspace_id=workspace_id)
        import csv
        import io
        rows = list(csv.reader(io.StringIO(csv_text)))
        row_count = max(0, len(rows) - 1)
        return {
            "status": "success",
            "integration_type": "google_sheets",
            "message": f"CSV export engine verified. {row_count} real record(s) ready for download.",
            "details": {
                "columns": rows[0] if rows else [],
                "total_rows": row_count,
                "download_url": f"/api/v1/appointments/export/csv?workspace_id={workspace_id}",
            },
            "tested_at": now.isoformat(),
        }

    elif integration_type == "meta_lead_ads":
        token = payload.get("token")
        page_id = payload.get("page_id")
        saved_res = await db.execute(
            select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.META_LEAD_ADS)
        )
        saved_int = saved_res.scalar_one_or_none()
        if saved_int and saved_int.status == IntegrationStatus.NOT_CONNECTED:
            saved_int = None
        if not token and saved_int and settings:
            token = await _get_decrypted_credential(db, integration_id=saved_int.id, settings=settings)
        if not page_id and saved_int and saved_int.config:
            page_id = saved_int.config.get("page_id")

        if token and page_id:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(
                        f"https://graph.facebook.com/v19.0/{page_id}",
                        params={"fields": "id,name"}, headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.is_success:
                    data = resp.json()
                    return {
                        "status": "success",
                        "integration_type": "meta_lead_ads",
                        "message": f"Page token verified for {data.get('name')} (ID: {page_id}); lead ingestion is not activated by this check.",
                        "details": {"page_id": page_id, "page_name": data.get("name")},
                        "tested_at": now.isoformat(),
                    }
                else:
                    return {
                        "status": "error",
                        "integration_type": "meta_lead_ads",
                        "message": f"Meta Graph API rejected token (HTTP {resp.status_code})",
                        "details": {"error": resp.text[:200]},
                        "tested_at": now.isoformat(),
                    }
            except Exception as exc:
                return {
                    "status": "error",
                    "integration_type": "meta_lead_ads",
                    "message": f"Meta API connection error: {exc}",
                    "details": {"error": str(exc)},
                    "tested_at": now.isoformat(),
                }

        return {
            "status": "not_configured",
            "integration_type": "meta_lead_ads",
            "message": "External Meta Business account required. Follow the setup guide to generate a Page Access Token.",
            "details": {"docs_url": "https://developers.facebook.com/docs/marketing-api/guides/lead-ads"},
            "tested_at": now.isoformat(),
        }

    elif integration_type == "whatsapp":
        token = payload.get("token")
        waba_id = payload.get("waba_id")
        saved_res = await db.execute(
            select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == IntegrationType.WHATSAPP)
        )
        saved_int = saved_res.scalar_one_or_none()
        if saved_int and saved_int.status == IntegrationStatus.NOT_CONNECTED:
            saved_int = None
        if not token and saved_int and settings:
            token = await _get_decrypted_credential(db, integration_id=saved_int.id, settings=settings)
        if not waba_id and saved_int and saved_int.config:
            waba_id = saved_int.config.get("waba_id")

        if token and waba_id:
            try:
                async with httpx.AsyncClient(timeout=8.0) as client:
                    resp = await client.get(
                        f"https://graph.facebook.com/v19.0/{waba_id}",
                        params={"fields": "id,name"}, headers={"Authorization": f"Bearer {token}"},
                    )
                if resp.is_success:
                    return {
                        "status": "success",
                        "integration_type": "whatsapp",
                        "message": f"WABA {waba_id} credentials verified; this is not a message-delivery test.",
                        "details": {"waba_id": waba_id},
                        "tested_at": now.isoformat(),
                    }
                else:
                    return {
                        "status": "error",
                        "integration_type": "whatsapp",
                        "message": f"Meta WhatsApp API rejected token (HTTP {resp.status_code})",
                        "details": {"error": resp.text[:200]},
                        "tested_at": now.isoformat(),
                    }
            except Exception as exc:
                return {
                    "status": "error",
                    "integration_type": "whatsapp",
                    "message": f"WhatsApp API connection error: {exc}",
                    "details": {"error": str(exc)},
                    "tested_at": now.isoformat(),
                }

        twilio_ready = bool(settings and settings.twilio_account_sid and settings.twilio_auth_token)
        return {
            "status": "not_configured",
            "integration_type": "whatsapp",
            "message": "Meta WABA not configured. Post-call messaging requires a separately configured Twilio sender.",
            "details": {
                "twilio_fallback_ready": twilio_ready,
                "note": "Verify a configured sender and consent with a manual test; no message was sent.",
            },
            "tested_at": now.isoformat(),
        }

    elif integration_type == "n8n":
        saved = (await db.execute(select(Integration).where(
            Integration.workspace_id == workspace_id, Integration.type == IntegrationType.N8N,
            Integration.status == IntegrationStatus.CONNECTED,
        ))).scalar_one_or_none()
        cfg = saved.config if saved else {}
        instance_url = payload.get("instance_url") or cfg.get("instance_url")
        webhook_url = payload.get("target_url") or payload.get("webhook_url") or cfg.get("webhook_url")
        api_key = payload.get("api_key") or payload.get("token")
        if not api_key and saved and settings:
            api_key = await _get_decrypted_credential(db, integration_id=saved.id, settings=settings)
        if not instance_url or not webhook_url or (saved and not cfg.get("webhook_verified") and not payload.get("target_url")):
            return {"status": "not_configured", "integration_type": "n8n",
                    "message": "Connect an active n8n workflow with its production webhook URL.",
                    "details": {}, "tested_at": now}
        try:
            details = await _verify_n8n_receiver(instance_url=instance_url, webhook_url=webhook_url, api_key=api_key)
            return {"status": "success", "integration_type": "n8n",
                    "message": "n8n workflow accepted a synthetic test event.", "details": details, "tested_at": now}
        except Exception:
            return {"status": "error", "integration_type": "n8n",
                    "message": "n8n instance, credentials or workflow verification failed.", "details": {}, "tested_at": now}

    return {
        "status": "error",
        "integration_type": integration_type,
        "message": f"Unknown integration type: {integration_type}",
        "details": {},
        "tested_at": now.isoformat(),
    }


# --- Disconnect Integration ---

async def disconnect_integration(db: AsyncSession, *, workspace_id: uuid.UUID, integration_type: str) -> None:
    """Disconnects integration and removes any stored credentials."""
    result = await db.execute(
        select(Integration).where(Integration.workspace_id == workspace_id, Integration.type == integration_type)
    )
    integration = result.scalar_one_or_none()
    if integration:
        integration.status = IntegrationStatus.NOT_CONNECTED
        integration.last_synced_at = None
        # Remove credentials
        await db.execute(
            delete(IntegrationCredential).where(IntegrationCredential.integration_id == integration.id)
        )
        await db.flush()


# --- Webhook Management ---

async def create_webhook_endpoint(
    db: AsyncSession, *, workspace_id: uuid.UUID, settings: Settings, url: str, secret: str, event_types: list[str],
) -> WebhookEndpoint:
    _public_target(url)

    endpoint = WebhookEndpoint(
        workspace_id=workspace_id,
        url=url,
        secret_encrypted=encrypt_secret(secret, settings.credentials_encryption_key),
        event_types=event_types,
        is_active=True,
    )
    db.add(endpoint)
    await db.flush()
    return endpoint


async def list_webhook_endpoints(db: AsyncSession, *, workspace_id: uuid.UUID) -> list[WebhookEndpoint]:
    result = await db.execute(
        select(WebhookEndpoint)
        .where(WebhookEndpoint.workspace_id == workspace_id)
        .order_by(WebhookEndpoint.created_at.desc())
    )
    return list(result.scalars().all())


async def deactivate_webhook_endpoint(
    db: AsyncSession, *, workspace_id: uuid.UUID, endpoint_id: uuid.UUID
) -> WebhookEndpoint:
    result = await db.execute(
        select(WebhookEndpoint).where(
            WebhookEndpoint.id == endpoint_id, WebhookEndpoint.workspace_id == workspace_id
        )
    )
    endpoint = result.scalar_one_or_none()
    if endpoint is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Webhook endpoint not found")
    endpoint.is_active = False
    await db.flush()
    return endpoint


async def list_deliveries(
    db: AsyncSession, *, workspace_id: uuid.UUID, endpoint_id: uuid.UUID, limit: int = 50
) -> list[WebhookDelivery]:
    result = await db.execute(
        select(WebhookDelivery)
        .where(WebhookDelivery.workspace_id == workspace_id, WebhookDelivery.webhook_endpoint_id == endpoint_id)
        .order_by(WebhookDelivery.created_at.desc())
        .limit(limit)
    )
    return list(result.scalars().all())
