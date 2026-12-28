"""Best-effort post-call delivery to explicitly connected integrations.

No calls or messages are initiated here. n8n gets a minimal completion event;
CRM only receives qualified contacts with recorded opt-in. A stable event ID
lets custom receivers deduplicate retries. HubSpot searches before creating.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from jkr_db.crypto import decrypt_secret
from jkr_db.enums import IntegrationStatus, IntegrationType
from jkr_db.models.contacts import Contact
from jkr_db.models.integrations import Integration, IntegrationCredential
from jkr_db.outbound_urls import validate_public_http_url

HUBSPOT_CONTACTS_URL = "https://api.hubspot.com/crm/v3/objects/contacts"


async def _post_event(client: httpx.AsyncClient, url: str, event: dict) -> None:
    validate_public_http_url(url)
    response = await client.post(url, json=event, headers={"X-JKR-Event-ID": event["event_id"]})
    if not response.is_success:
        raise RuntimeError(f"Receiver returned HTTP {response.status_code}")


async def _sync_hubspot(client: httpx.AsyncClient, token: str, contact: Contact) -> str:
    headers = {"Authorization": f"Bearer {token}"}
    property_name = "email" if contact.email else "phone"
    property_value = contact.email or contact.phone_e164
    # The lookup property must be checked against the returned result before
    # updating it. Never overwrite someone else when search is ambiguous.
    response = await client.post(
        f"{HUBSPOT_CONTACTS_URL}/search", headers=headers,
        json={"filterGroups": [{"filters": [{"propertyName": property_name, "operator": "EQ", "value": property_value}]}],
              "properties": [property_name], "limit": 2},
    )
    if not response.is_success:
        raise RuntimeError(f"HubSpot lookup returned HTTP {response.status_code}")
    matches = response.json().get("results")
    if not isinstance(matches, list):
        raise RuntimeError("Invalid HubSpot search response")
    if len(matches) > 1:
        raise RuntimeError("Multiple HubSpot contacts match; manual review required")
    properties = {"phone": contact.phone_e164}
    if contact.email:
        properties["email"] = contact.email
    names = (contact.full_name or "").strip().split(maxsplit=1)
    if names:
        properties["firstname"] = names[0]
        if len(names) > 1:
            properties["lastname"] = names[1]

    if matches:
        match = matches[0]
        actual = str((match.get("properties") or {}).get(property_name, ""))
        if actual.casefold() != property_value.casefold():
            raise RuntimeError("HubSpot contact lookup did not match exactly")
        hubspot_id = str(match["id"])
        response = await client.patch(
            f"{HUBSPOT_CONTACTS_URL}/{quote(hubspot_id, safe='')}",
            headers=headers, json={"properties": properties},
        )
    else:
        properties["lifecyclestage"] = "lead"
        response = await client.post(HUBSPOT_CONTACTS_URL, headers=headers, json={"properties": properties})
    if not response.is_success:
        raise RuntimeError(f"HubSpot sync returned HTTP {response.status_code}")
    result_id = response.json().get("id")
    if not result_id:
        raise RuntimeError("HubSpot did not return a contact ID")
    return str(result_id)


async def dispatch_post_call_integrations(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_id: uuid.UUID,
    contact_id: uuid.UUID | None, category: str, lead_score: str, encryption_key: str,
) -> None:
    rows = (await db.execute(select(Integration, IntegrationCredential).outerjoin(
        IntegrationCredential,
        (IntegrationCredential.integration_id == Integration.id) & (IntegrationCredential.workspace_id == workspace_id),
    ).where(
        Integration.workspace_id == workspace_id,
        Integration.type.in_([IntegrationType.CRM, IntegrationType.N8N]),
        Integration.status == IntegrationStatus.CONNECTED,
    ))).all()

    for integration, credential in rows:
        cfg = integration.config or {}
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                if integration.type == IntegrationType.N8N:
                    if not cfg.get("webhook_verified") or not cfg.get("webhook_url"):
                        continue
                    await _post_event(client, cfg["webhook_url"], {
                        "event_type": "call.completed", "event_id": f"call.completed:{call_id}",
                        "payload": {"call_id": str(call_id), "outcome_category": category, "lead_score": lead_score},
                    })
                elif integration.type == IntegrationType.CRM:
                    if category not in {"qualified", "interested", "appointment_booked"} or not contact_id:
                        continue
                    contact = (await db.execute(select(Contact).where(
                        Contact.id == contact_id, Contact.workspace_id == workspace_id,
                    ))).scalar_one_or_none()
                    if not contact or contact.is_suppressed or contact.consent_status not in {"granted", "opted_in"}:
                        continue
                    if cfg.get("crm_type") == "webhook":
                        await _post_event(client, cfg["webhook_url"], {
                            "event": "crm.lead.created", "event_id": f"crm.lead.created:{call_id}",
                            "workspace_id": str(workspace_id), "call_id": str(call_id),
                            "lead": {"name": contact.full_name, "phone": contact.phone_e164,
                                     "email": contact.email, "stage": category, "score": lead_score},
                        })
                    else:
                        if credential is None:
                            raise RuntimeError("HubSpot credential missing")
                        token = decrypt_secret(credential.encrypted_secret, encryption_key)
                        contact.crm_id = await _sync_hubspot(client, token, contact)
                integration.last_synced_at = datetime.now(UTC)
                integration.last_error = None
        except Exception as exc:
            # Avoid exposing customer information, credentials or destination query strings.
            integration.last_error = f"Delivery failed ({type(exc).__name__}). Verify the integration and retry from its receiver."
        await db.flush()
