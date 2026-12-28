from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import get_settings
from app.modules.tools import internal_router
from app.modules.calls.service import start_test_call

TOKEN = "secure-test-token-with-at-least-32-chars"
WS, CALL, CONTACT, VERSION = (uuid4() for _ in range(4))


def result(row):
    return SimpleNamespace(scalar_one_or_none=lambda: row)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(internal_router.router)
    app.include_router(internal_router.router, prefix="/api/v1")
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        app_env="production", internal_service_token=TOKEN
    )
    return TestClient(app)


def payload(**overrides):
    return {
        "workspace_id": str(WS), "call_session_id": str(CALL),
        "preferred_date": "tomorrow", "preferred_time": "11:00 AM", **overrides,
    }


def scoped(monkeypatch, rows):
    db = SimpleNamespace(execute=AsyncMock(side_effect=[result(row) for row in rows]))

    @asynccontextmanager
    async def fake_scoped(workspace_id):
        assert workspace_id == WS
        yield db

    monkeypatch.setattr(internal_router, "workspace_scoped_session", fake_scoped)
    execute = AsyncMock(return_value=SimpleNamespace(
        status="succeeded", id=uuid4(), output={"appointment_id": str(uuid4()), "scheduled_for": "future"}, error=None,
    ))
    monkeypatch.setattr(internal_router, "execute_tool", execute)
    return db, execute


def call(is_mock=False):
    return SimpleNamespace(
        id=CALL, workspace_id=WS, contact_id=CONTACT, agent_version_id=VERSION, is_mock=is_mock,
    )


@pytest.mark.parametrize("prefix", ["", "/api/v1"])
@pytest.mark.parametrize("route", ["book_appointment", "send_whatsapp", "call_transfer"])
def test_all_mounts_reject_no_or_wrong_auth(client, monkeypatch, prefix, route):
    db, execute = scoped(monkeypatch, [])
    url = f"{prefix}/internal/tools/{route}"
    assert client.post(url, json=payload()).status_code == 401
    assert client.post(url, json=payload(), headers={"X-Internal-Token": "wrong"}).status_code == 401
    db.execute.assert_not_awaited()
    execute.assert_not_awaited()


def test_known_dev_secret_rejected_in_production(client, monkeypatch):
    client.app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        app_env="production", internal_service_token="change_me_dev_only_service_to_service_token"
    )
    db, execute = scoped(monkeypatch, [])
    response = client.post("/internal/tools/book_appointment", json=payload(), headers={
        "X-Internal-Token": "change_me_dev_only_service_to_service_token",
    })
    assert response.status_code == 401
    db.execute.assert_not_awaited()
    execute.assert_not_awaited()


def test_required_call_and_workspace_fields(client, monkeypatch):
    db, execute = scoped(monkeypatch, [])
    response = client.post("/internal/tools/book_appointment", json={
        "preferred_date": "tomorrow", "preferred_time": "11:00 AM",
    }, headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 422
    db.execute.assert_not_awaited()
    execute.assert_not_awaited()


@pytest.mark.parametrize("route", ["book_appointment", "send_whatsapp", "call_transfer"])
def test_unknown_wrong_tenant_or_inactive_call_fails_closed(client, monkeypatch, route):
    db, execute = scoped(monkeypatch, [None])
    response = client.post("/internal/tools/" + route, json=payload(), headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 404
    statement = db.execute.await_args.args[0]
    assert "call_sessions.id" in str(statement) and "call_sessions.workspace_id" in str(statement)
    assert "call_sessions.status" in str(statement)
    params = statement.compile().params.values()
    assert CALL in params and WS in params and "in_progress" in params
    execute.assert_not_awaited()


def test_book_uses_only_call_contact_and_agent_version(client, monkeypatch):
    contact = SimpleNamespace(id=CONTACT, phone_e164="+12025550101")
    db, execute = scoped(monkeypatch, [call(), contact])
    response = client.post("/internal/tools/book_appointment", json=payload(
        phone_number=contact.phone_e164, contact_name="untrusted name",
    ), headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 200
    assert response.json()["success"] is True
    kwargs = execute.await_args.kwargs
    assert kwargs["workspace_id"] == WS
    assert kwargs["contact_id"] == CONTACT
    assert kwargs["agent_version_id"] == VERSION
    assert kwargs["call_session_id"] == CALL
    assert kwargs["tool_input"]["require_exact_slot"] is True
    assert "contact_name" not in kwargs["tool_input"]
    assert "phone_number" not in kwargs["tool_input"]
    assert kwargs["idempotency_key"] == internal_router._key(CALL, "book", kwargs["tool_input"])


def test_arbitrary_recipient_refused(client, monkeypatch):
    db, execute = scoped(monkeypatch, [call(), SimpleNamespace(id=CONTACT, phone_e164="+12025550101")])
    response = client.post("/internal/tools/book_appointment", json=payload(
        phone_number="+12025550102",
    ), headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 422
    execute.assert_not_awaited()


@pytest.mark.parametrize("route", ["book_appointment", "send_whatsapp", "call_transfer"])
def test_mock_callbacks_never_execute_real_tools(client, monkeypatch, route):
    db, execute = scoped(monkeypatch, [call(is_mock=True)])
    response = client.post("/internal/tools/" + route, json=payload(), headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 200
    assert response.json()["status"] == "simulated"
    execute.assert_not_awaited()
    assert db.execute.await_count == 1


def test_whatsapp_defers_confirmation_until_post_call(client, monkeypatch):
    db, execute = scoped(monkeypatch, [
        call(), SimpleNamespace(id=CONTACT, phone_e164="+12025550101"), SimpleNamespace(id=uuid4()),
    ])
    response = client.post("/internal/tools/send_whatsapp", json=payload(
        phone_number="+12025550101", message_text="arbitrary text ignored",
    ), headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 200 and response.json()["status"] == "pending"
    execute.assert_not_awaited()


def test_transfer_rejects_arbitrary_target(client, monkeypatch):
    db, execute = scoped(monkeypatch, [call()])
    response = client.post("/internal/tools/call_transfer", json=payload(target="sip:other@example.test"),
                           headers={"X-Internal-Token": TOKEN})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_test_call_no_phone_does_not_lookup_or_create_contact(monkeypatch):
    from app.modules.coins import service as coins
    from app.modules.calls import service
    db = SimpleNamespace(execute=AsyncMock(return_value=result(object())), add=Mock(), flush=AsyncMock())
    monkeypatch.setattr(coins, "check_call_allowed", AsyncMock(return_value=(True, 100, "")))
    post = AsyncMock(return_value={"status": "in_progress"})
    monkeypatch.setattr(service, "_post_to_voice_worker", post)
    assert await start_test_call(db, settings=object(), workspace_id=WS, agent_id=uuid4(),
                                 contact_name="Simulated User") == {"status": "in_progress"}
    assert db.execute.await_count == 1
    db.add.assert_not_called()
    assert post.await_args.args[2]["contact_id"] is None
    assert post.await_args.args[2]["phone_e164"] is None


@pytest.mark.asyncio
async def test_unknown_explicit_phone_does_not_create_contact(monkeypatch):
    from app.modules.coins import service as coins
    from app.modules.calls import service
    db = SimpleNamespace(execute=AsyncMock(side_effect=[result(object()), result(None)]), add=Mock(), flush=AsyncMock())
    monkeypatch.setattr(coins, "check_call_allowed", AsyncMock(return_value=(True, 100, "")))
    post = AsyncMock(return_value={"status": "in_progress"})
    monkeypatch.setattr(service, "_post_to_voice_worker", post)
    await start_test_call(db, settings=object(), workspace_id=WS, agent_id=uuid4(),
                          contact_name="Simulated User", phone_e164="+12025550101")
    db.add.assert_not_called()
    assert post.await_args.args[2]["contact_id"] is None
    assert post.await_args.args[2]["phone_e164"] == "+12025550101"
