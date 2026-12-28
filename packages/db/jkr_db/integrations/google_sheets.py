"""Google Sheets Integration for JKR Calling platform.
Implements credential storage, token refresh, and appending call/appointment rows
to a Google Spreadsheet using the Google Sheets REST API.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_db.crypto import encrypt_secret
from jkr_db.integrations.google_calendar import valid_google_access_token
from jkr_db.enums import IntegrationStatus, IntegrationType
from jkr_db.models.integrations import Integration, IntegrationCredential

logger = logging.getLogger(__name__)

GOOGLE_SHEETS_API_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


async def save_google_sheets_connection(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    encryption_key: str,
    access_token: str,
    refresh_token: str | None,
    expires_in_seconds: int = 3600,
    email: str | None = None,
    spreadsheet_id: str | None = None,
    sheet_name: str = "Appointments & Leads",
) -> Integration:
    """Save or update Google Sheets integration and encrypted credentials."""
    if not access_token or access_token.startswith(("simulated_", "mock_", "dev_")):
        raise ValueError("A real Google access token is required")
    if not spreadsheet_id:
        raise ValueError("A destination spreadsheet ID is required")
    result = await db.execute(
        select(Integration).where(
            Integration.workspace_id == workspace_id,
            Integration.type == IntegrationType.GOOGLE_SHEETS,
        )
    )
    integration = result.scalar_one_or_none()
    display_title = f"Google Sheets ({email or 'Connected'})"
    cfg = {
        "email": email or "",
        "spreadsheet_id": spreadsheet_id or "",
        "sheet_name": sheet_name,
        "auto_sync": True,
    }

    if integration is None:
        integration = Integration(
            workspace_id=workspace_id,
            type=IntegrationType.GOOGLE_SHEETS,
            display_name=display_title,
            status=IntegrationStatus.CONNECTED,
            config=cfg,
            last_synced_at=datetime.now(UTC),
        )
        db.add(integration)
        await db.flush()
    else:
        integration.status = IntegrationStatus.CONNECTED
        integration.display_name = display_title
        integration.config = cfg
        integration.last_synced_at = datetime.now(UTC)
        integration.last_error = None
        await db.flush()

    payload = f"{access_token}:::{refresh_token or ''}"
    encrypted = encrypt_secret(payload, encryption_key)
    expires_at = datetime.now(UTC) + timedelta(seconds=expires_in_seconds)

    cred_result = await db.execute(
        select(IntegrationCredential).where(IntegrationCredential.integration_id == integration.id)
    )
    cred = cred_result.scalar_one_or_none()
    if cred is None:
        cred = IntegrationCredential(
            workspace_id=workspace_id,
            integration_id=integration.id,
            encrypted_secret=encrypted,
            expires_at=expires_at,
        )
        db.add(cred)
    else:
        cred.encrypted_secret = encrypted
        cred.expires_at = expires_at

    await db.flush()
    return integration


async def get_active_google_sheets_token(
    db: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    encryption_key: str,
    client_id: str = "",
    client_secret: str = "",
) -> tuple[str | None, dict]:
    """Retrieve valid access token and config for workspace Google Sheets."""
    result = await db.execute(
        select(Integration, IntegrationCredential)
        .join(IntegrationCredential, IntegrationCredential.integration_id == Integration.id)
        .where(
            Integration.workspace_id == workspace_id,
            Integration.type == IntegrationType.GOOGLE_SHEETS,
            Integration.status == IntegrationStatus.CONNECTED,
        )
    )
    row = result.first()
    if not row:
        return None, {}

    integration, cred = row
    cfg = integration.config or {}

    token = await valid_google_access_token(
        db, integration=integration, cred=cred, encryption_key=encryption_key,
        client_id=client_id, client_secret=client_secret,
    )
    return token, cfg


async def append_appointment_row(
    access_token: str,
    *,
    spreadsheet_id: str,
    sheet_name: str = "Sheet1",
    values: list[Any],
) -> dict[str, Any]:
    """Appends a row to a Google Spreadsheet via the Google Sheets v4 REST API."""
    if not spreadsheet_id:
        return {"status": "skipped", "reason": "No spreadsheet_id configured"}

    if not access_token or access_token.startswith(("mock_", "simulated_", "dev_")):
        raise ValueError("A real Google access token is required")

    a1_range = "'" + sheet_name.replace("'", "''") + "'!A1"
    url = f"{GOOGLE_SHEETS_API_BASE}/{quote(spreadsheet_id, safe='')}/values/{quote(a1_range, safe='')}:append"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    body = {
        "range": a1_range,
        "majorDimension": "ROWS",
        "values": [values],
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        res = await client.post(url, json=body, headers=headers, params={"valueInputOption": "RAW"})
        if res.status_code not in (200, 201):
            raise RuntimeError(f"Google Sheets row append failed ({res.status_code}): {res.text}")
        return res.json()
