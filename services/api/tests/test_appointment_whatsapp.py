"""Offline signature, replay and delivery-state checks."""
import base64
import hashlib
import hmac
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.modules.operations import router, whatsapp


async def test_delivery_webhook_requires_signature_bound_to_task(monkeypatch):
    settings = Settings(twilio_auth_token="fixture", public_webhook_base_url="https://example.test")
    workspace, task = uuid4(), uuid4()
    form = {"MessageSid": "SMfixture", "MessageStatus": "delivered"}
    url = whatsapp.status_url(settings, workspace, task)
    payload = url + "".join(key + form[key] for key in sorted(form))
    signature = base64.b64encode(hmac.new(b"fixture", payload.encode(), hashlib.sha1).digest()).decode()
    request = SimpleNamespace(form=AsyncMock(return_value=form), headers={"X-Twilio-Signature": signature})
    apply = AsyncMock()
    monkeypatch.setattr(whatsapp, "update_delivery", apply)
    with pytest.raises(HTTPException) as exc:
        await router.whatsapp_delivery_status(workspace, uuid4(), request, settings)
    assert exc.value.status_code == 403
    apply.assert_not_called()
    response = await router.whatsapp_delivery_status(workspace, task, request, settings)
    assert response.status_code == 204
    apply.assert_awaited_once_with(workspace, task, "SMfixture", "delivered")


@pytest.mark.parametrize("provider_status,expected", [("delivered", "delivered"), ("undelivered", "failed")])
async def test_terminal_delivery_cannot_regress(monkeypatch, provider_status, expected):
    task = SimpleNamespace(payload={"delivery_status": "submitted", "provider_message_id": "SMfixture"}, contact_id=uuid4())
    message = SimpleNamespace(status="submitted", sent_at=None)
    db = SimpleNamespace(scalar=AsyncMock(side_effect=[task, message, task, task]))

    @asynccontextmanager
    async def scoped(workspace_id):
        yield db

    monkeypatch.setattr(whatsapp, "workspace_scoped_session", scoped)
    ids = (uuid4(), uuid4(), "SMfixture")
    await whatsapp.update_delivery(*ids, provider_status)
    await whatsapp.update_delivery(*ids, provider_status)
    await whatsapp.update_delivery(*ids, "sent")
    assert task.payload["delivery_status"] == message.status == expected
    assert task.status == ("sent" if expected == "delivered" else "failed")
    assert db.scalar.await_count == 4


async def test_signed_status_for_different_provider_message_is_ignored(monkeypatch):
    task = SimpleNamespace(payload={"delivery_status": "submitted", "provider_message_id": "SMexpected"})
    db = SimpleNamespace(scalar=AsyncMock(return_value=task))

    @asynccontextmanager
    async def scoped(workspace_id):
        yield db

    monkeypatch.setattr(whatsapp, "workspace_scoped_session", scoped)
    await whatsapp.update_delivery(uuid4(), uuid4(), "SMdifferent", "delivered")
    assert task.payload["delivery_status"] == "submitted"
    assert db.scalar.await_count == 1
