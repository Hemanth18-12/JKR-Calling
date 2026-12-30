"""Offline Test Lab authorization with real PostgreSQL RLS, Redis and a fake SMS sink."""
import asyncio
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI, HTTPException
from redis.asyncio import Redis
from sqlalchemy import delete, select, update
from sqlalchemy.engine import make_url

from app.config import Settings, get_settings
from app.deps import with_workspace
from app.modules.live_call import destinations as lab
from app.modules.live_call.router import router
from jkr_db import session
from jkr_db.models.audit import AuditLog
from jkr_db.models.identity import User
from jkr_db.models.lab_destinations import LabDestination
from jkr_db.models.tenancy import Organization, Workspace

PHONE = "+12025550123"
FORMATTED = "+1 (202) 555-0123"
REQUEST = {"phone": FORMATTED, "consent": True}
URL = "/live-call/destinations"


def test_environment_precedence_and_exact_matching(monkeypatch, tmp_path):
    env = tmp_path / "env"
    env.write_text("AUTHORIZED_TEST_NUMBERS=+12025550199")
    monkeypatch.setenv("AUTHORIZED_TEST_NUMBERS", "  +12025550123 , +919876543210 , , ")
    settings = Settings(_env_file=env)
    assert settings.is_authorized_test_number(lab.phone_number(FORMATTED))
    assert settings.is_authorized_test_number("+919876543210")
    for other in ("+12025550199", "+1202555012", "+120255501230", "*"):
        assert not settings.is_authorized_test_number(other)
    for value in ("2025550123", "+123", "+1FOOBAR", "+12025550123 ext 9"):
        with pytest.raises(HTTPException):
            lab.phone_number(value)


async def test_reported_rejection_and_admin_compatibility():
    settings = Settings(_env_file=None, authorized_test_numbers=PHONE + ",bad")
    with pytest.raises(HTTPException) as caught:
        await lab.authorize(None, settings, uuid4(), FORMATTED, None)
    assert caught.value.status_code == 403
    assert PHONE not in caught.value.detail
    settings.authorized_test_numbers = f'"{PHONE}, +919876543210, "'
    assert await lab.authorize(None, settings, uuid4(), FORMATTED, None) == PHONE
    settings.authorized_test_numbers = PHONE + ", "
    assert await lab.authorize(None, settings, uuid4(), FORMATTED, None) == PHONE


@pytest_asyncio.fixture
async def lab_api(monkeypatch):
    url = os.getenv("JKR_TEST_DATABASE_URL")
    redis_url = os.getenv("REDIS_URL")
    if not url or not redis_url or any(make_url(x).host not in {"127.0.0.1", "localhost", "::1"} for x in (url, redis_url)):
        pytest.skip("Requires disposable local PostgreSQL and Redis")
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(session, "_engine", None)
    monkeypatch.setattr(session, "_session_factory", None)
    redis = Redis.from_url(redis_url)
    monkeypatch.setattr(lab, "get_redis", lambda: redis)
    sms = AsyncMock()
    monkeypatch.setattr(lab, "send_sms", sms)
    settings = Settings(_env_file=None, enable_live_calls=True, authorized_test_numbers="",
                        testlab_verified_numbers_enabled=True, testlab_otp_secret=uuid4().hex,
                        testlab_sms_regions="US,IN", testlab_sms_service_sid="MG" + "a"*32,
                        twilio_account_sid="AC" + "a"*32, twilio_auth_token="mock")
    uid, oid, ws, other = (uuid4() for _ in range(4))
    async with session.get_session() as db:
        db.add(User(id=uid, full_name="Lab", email=f"{uid}@example.test"))
        db.add(Organization(id=oid, name="Lab"))
        await db.flush()
        for wid in (ws, other):
            db.add(Workspace(id=wid, organization_id=oid, name="Lab", slug=str(wid)))
    auth = SimpleNamespace(workspace_id=ws, user=SimpleNamespace(id=uid, is_platform_super_admin=False),
                           permissions={"calls:test"})
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[with_workspace] = lambda: auth
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            yield client, sms, auth, settings, other
    finally:
        async with session.workspace_scoped_session(ws) as db:
            await db.execute(delete(AuditLog).where(AuditLog.workspace_id == ws))
        async with session.get_session() as db:
            await db.execute(delete(Workspace).where(Workspace.organization_id == oid))
            await db.execute(delete(Organization).where(Organization.id == oid))
            await db.execute(delete(User).where(User.id == uid))
        await redis.aclose()
        await session._engine.dispose()


async def test_authorization_lifecycle_and_tenant_boundaries(lab_api):
    client, sms, auth, settings, other = lab_api
    ws = auth.workspace_id
    call = {"agent_id": str(uuid4()), "to_number": PHONE}
    assert (await client.post("/live-call", json=call)).status_code == 403
    auth.permissions.clear()
    assert (await client.post(URL, json=REQUEST)).status_code == 403
    auth.permissions.add("calls:test")
    assert (await client.post(URL, json={**REQUEST, "consent": False})).status_code == 422
    replies = await asyncio.gather(*(client.post(URL, json=REQUEST) for _ in range(2)))
    assert sorted(r.status_code for r in replies) == [200, 429]
    sms.assert_awaited_once()
    code = sms.await_args.args[2]
    saved = next(r.json() for r in replies if r.status_code == 200)
    assert saved["state"] == "pending" and PHONE not in str(saved)
    assert (await client.post("/live-call", json=call)).status_code == 403
    path = URL + "/" + saved["id"]
    verify = path + "/verify"
    selection = {"agent_id": call["agent_id"], "destination_id": saved["id"]}
    assert (await client.post(verify, json={"code": code})).json()["state"] == "verified"
    assert (await client.post(verify, json={"code": code})).status_code == 409
    assert (await client.post(URL, json=REQUEST)).status_code == 409
    assert (await client.get(URL)).json()["items"][0]["state"] == "verified"
    # A nonexistent agent safely stops dispatch after the authorization gate.
    for data in (selection, call):
        assert (await client.post("/live-call", json=data)).status_code == 404
    settings.enable_live_calls = False
    assert (await client.post("/live-call", json=selection)).status_code == 403
    settings.enable_live_calls = True
    settings.testlab_verified_numbers_enabled = False
    assert (await client.post("/live-call", json=selection)).status_code == 403
    settings.testlab_verified_numbers_enabled = True
    auth.workspace_id = other
    assert (await client.get(URL)).json()["items"] == []
    assert (await client.delete(path)).status_code == 404
    assert (await client.post("/live-call", json=selection)).status_code == 403
    async with session.workspace_scoped_session(other) as db:
        assert await db.get(LabDestination, UUID(saved["id"])) is None
    auth.workspace_id = ws
    assert (await client.delete(path)).status_code == 200
    assert (await client.post("/live-call", json=call)).status_code == 403
    async with session.workspace_scoped_session(ws) as db:
        actions = set(await db.scalars(select(AuditLog.action)))
        assert {"testlab.verified", "testlab.removed"} <= actions


@pytest.mark.parametrize("expired", [True, False])
async def test_expiry_and_persistent_attempt_budget(lab_api, expired):
    client, sms, auth, _, _ = lab_api
    row = (await client.post(URL, json=REQUEST)).json()
    path = URL + "/" + row["id"] + "/verify"
    code = sms.await_args.args[2]
    if expired:
        async with session.workspace_scoped_session(auth.workspace_id) as db:
            await db.execute(update(LabDestination).where(LabDestination.id == UUID(row["id"])).values(
                expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        assert (await client.post(path, json={"code": code})).status_code == 410
    else:
        wrong = "000001" if code == "000000" else "000000"
        for _ in range(5):
            assert (await client.post(path, json={"code": wrong})).status_code == 400
    assert (await client.post(path, json={"code": code})).status_code == 409
    assert (await client.get(URL)).json()["items"][0]["state"] == "failed"


async def test_dispatch_failure_and_cooldown(lab_api):
    client, sms, *_ = lab_api
    sms.side_effect = httpx.ReadTimeout("provider timeout")
    assert (await client.post(URL, json=REQUEST)).status_code == 502
    assert (await client.post(URL, json=REQUEST)).status_code == 429
    assert (await client.get(URL)).json()["items"][0]["state"] == "failed"
    sms.assert_awaited_once()


async def test_resend_replaces_code_and_caps_requests(lab_api, monkeypatch):
    client, sms, auth, settings, _ = lab_api
    codes = iter([123456, 234567, 345678])
    monkeypatch.setattr(lab.secrets, "randbelow", lambda _: next(codes))
    row = (await client.post(URL, json=REQUEST)).json()
    verify = URL + "/" + row["id"] + "/verify"
    resend = {"destination_id": row["id"], "consent": True}
    redis = lab.get_redis()
    cooldown = "testlab:" + lab._mac(settings.testlab_otp_secret, "cooldown:" + PHONE)
    for _ in range(2):
        await redis.delete(cooldown)  # advance only this fixture's cooldown
        response = await client.post(URL, json=resend)
        assert response.json()["id"] == row["id"]
    await redis.delete(cooldown)
    assert (await client.post(URL, json=resend)).status_code == 429
    assert sms.await_count == 3
    assert (await client.post(verify, json={"code": "123456"})).status_code == 400
    assert (await client.post(verify, json={"code": "345678"})).status_code == 200


async def test_disabled_sender_region_and_opt_out(lab_api):
    from jkr_db.models.contacts import Contact

    client, sms, auth, settings, _ = lab_api
    settings.testlab_verified_numbers_enabled = False
    assert (await client.post(URL, json=REQUEST)).status_code == 503
    settings.testlab_verified_numbers_enabled = True
    settings.testlab_sms_regions = "IN"
    assert (await client.post(URL, json=REQUEST)).status_code == 403
    settings.testlab_sms_regions = "US"
    async with session.workspace_scoped_session(auth.workspace_id) as db:
        db.add(Contact(workspace_id=auth.workspace_id, full_name="Test", phone_e164=PHONE, consent_status="opted_out"))
    assert (await client.post(URL, json=REQUEST)).status_code == 403
    sms.assert_not_awaited()


async def test_duplicate_dial_gate_and_redis_failure(lab_api):
    from redis.exceptions import ConnectionError

    _, _, _, settings, _ = lab_api
    rules = [("dial-cooldown:" + PHONE, 1, 30)]
    await lab.limit(lab.get_redis(), settings.testlab_otp_secret, rules)
    with pytest.raises(HTTPException) as duplicate:
        await lab.limit(lab.get_redis(), settings.testlab_otp_secret, rules)
    assert duplicate.value.status_code == 429
    redis = AsyncMock()
    redis.eval.side_effect = ConnectionError()
    with pytest.raises(HTTPException) as offline:
        await lab.limit(redis, settings.testlab_otp_secret, rules)
    assert offline.value.status_code == 503


async def test_verified_number_cannot_bypass_wallet(lab_api, monkeypatch):
    from app.modules.live_call import router as routes, service
    from jkr_db.models.agents import Agent, AgentVersion

    client, sms, auth, settings, _ = lab_api
    settings.twilio_from_number = "+12025550124"
    settings.public_webhook_base_url = "https://example.test"
    settings.sarvam_api_key = "fixture"
    settings.session_secret = uuid4().hex
    dial = AsyncMock(side_effect=AssertionError("No dial expected"))
    monkeypatch.setattr(service, "TwilioClient", lambda **kw: SimpleNamespace(create_call=dial))
    monkeypatch.setattr(routes, "get_redis", lab.get_redis)
    saved = (await client.post(URL, json=REQUEST)).json()
    response = await client.post(URL + "/" + saved["id"] + "/verify", json={"code": sms.await_args.args[2]})
    assert response.status_code == 200
    ws = auth.workspace_id
    agent_id = uuid4()
    async with session.workspace_scoped_session(ws) as db:
        agent = Agent(id=agent_id, workspace_id=ws, name="Lab", business_identity="Example",
                      primary_language="en-IN", status="active")
        db.add(agent)
        await db.flush()
        version = AgentVersion(workspace_id=ws, agent_id=agent.id, version_number=1, status="published",
                               primary_objective="book_appointment", ai_disclosure_text="AI",
                               greeting_text="Hello", closing_text="Bye", supported_languages=["en-IN"])
        db.add(version)
        await db.flush()
        agent.published_version_id = version.id
    call = {"agent_id": str(agent_id), "destination_id": saved["id"]}
    response = await client.post("/live-call", json=call)
    assert response.status_code == 402, response.text
    assert (await client.post("/live-call", json=call)).status_code == 429
    dial.assert_not_awaited()


async def test_sms_adapter_uses_messaging_service_with_mock_transport(monkeypatch):
    from urllib.parse import parse_qs

    settings = Settings(_env_file=None, twilio_account_sid="AC" + "a" * 32, twilio_auth_token="fake",
                        testlab_sms_service_sid="MG" + "b" * 32)
    calls = []

    def dispatch(request):
        calls.append(request)
        assert request.method == "POST"
        assert request.url.path.endswith("/Messages.json")
        fields = parse_qs(request.content.decode())
        assert fields["To"] == [PHONE]
        assert fields["MessagingServiceSid"] == [settings.testlab_sms_service_sid]
        assert "012345" in fields["Body"][0]
        return httpx.Response(201, json={"sid": "SMfixture"})

    client = httpx.AsyncClient
    monkeypatch.setattr(lab.httpx, "AsyncClient", lambda **kwargs: client(
        transport=httpx.MockTransport(dispatch), **kwargs))
    await lab.send_sms(settings, PHONE, "012345", uuid4())
    assert len(calls) == 1
