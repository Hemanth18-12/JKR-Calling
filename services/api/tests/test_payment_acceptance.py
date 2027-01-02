"""Disposable PostgreSQL. Actual auth/session + coin routers. No external messages."""
import asyncio
import base64
import os
import uuid
import zlib
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy.engine import make_url

from app.modules.coins import router, service as coins
from app.modules.coins.schemas import CoinTopupRequestCreate
from app.modules.identity import router as auth, service as identity
from jkr_db import session
from jkr_db.models.agents import Agent, AgentVersion
from jkr_db.models.calls import CallSession, CallTurn
from jkr_db.session import get_session, workspace_scoped_session

pytestmark = pytest.mark.skipif(
    make_url(os.getenv("JKR_TEST_DATABASE_URL", "sqlite://")).host != "127.0.0.1"
    or os.getenv("DATABASE_URL") != os.getenv("JKR_TEST_DATABASE_URL"),
    reason="Needs a disposable local PostgreSQL database",
)


@pytest.fixture(autouse=True)
async def isolated(monkeypatch, tmp_path):
    if session._engine:
        await session._engine.dispose()
        session._engine = session._session_factory = None
    monkeypatch.setattr(coins, "SCREENSHOTS_DIR", tmp_path)
    monkeypatch.setattr(coins, "send_whatsapp_admin_alert", AsyncMock())
    yield
    if session._engine:
        await session._engine.dispose()
        session._engine = session._session_factory = None


def synthetic_png():
    # Random solid pixel only. No receipt, banking data or real transaction.
    def chunk(kind, data):
        return len(data).to_bytes(4, "big") + kind + data + zlib.crc32(kind + data).to_bytes(4, "big")

    return b"".join((
        b"\x89PNG\r\n\x1a\n",
        chunk(b"IHDR", bytes.fromhex("00000001000000010802000000")),
        chunk(b"IDAT", zlib.compress(b"\0" + os.urandom(3))),
        chunk(b"IEND", b""),
    ))


async def owner(db, *, trial=False):
    user = await identity.create_user_with_hash(
        db, email=f"{uuid.uuid4()}@fixture.demo", full_name="Fixture", password_hash="fixture",
    )
    await identity.provision_initial_workspace(db, user, verified_new=trial)
    return user._default_workspace_id, user.id


async def test_manual_payment_authenticated_approval_history_and_rejection(monkeypatch):
    api = FastAPI()
    for r in (auth.router, router.router, router.admin_router):
        api.include_router(r)
    # Local-only rate counter and DNS isolation. Never contact a mail provider.
    from app import rate_limit
    from redis.asyncio import Redis

    url = os.getenv("JKR_TEST_REDIS_URL")
    redis = Redis.from_url(url) if url and make_url(url).host == "127.0.0.1" else None
    monkeypatch.setattr(rate_limit, "get_redis", lambda: redis or AsyncMock(incr=AsyncMock(return_value=1)))
    reviewer_email = f"{uuid.uuid4()}@fixture.demo"
    monkeypatch.setattr(auth, "ADMIN_EMAIL", reviewer_email)
    monkeypatch.setattr(coins, "ADMIN_EMAIL", reviewer_email)
    password = uuid.uuid4().hex
    email = f"{uuid.uuid4()}@fixture.demo"
    async with get_session() as db:
        user = await identity.create_user(db, email=email, full_name="Fixture", password=password)
        await identity.provision_initial_workspace(db, user, verified_new=True)
        admin = await identity.create_user(db, email=auth.ADMIN_EMAIL, full_name="Reviewer", password=password)
        foreign_ws, _ = await owner(db)
        from app.modules.tenancy.service import create_workspace_with_owner

        other = await create_workspace_with_owner(
            db, owner=user, name="Second team", slug=uuid.uuid4().hex, timezone="Asia/Kolkata", default_language="en-IN",
        )
        await coins.grant_welcome_trial(db, user_id=user.id, workspace_id=other.id)
        assert (await coins.get_wallet_balance(db, workspace_id=other.id)).available_seconds == 0

    transport = ASGITransport(app=api, client=(uuid.uuid4().hex, 1234))
    def client():
        return AsyncClient(transport=transport, base_url="https://fixture.demo")
    async with client() as customer, client() as reviewer:
        assert (await reviewer.get("/admin/coins/overview")).status_code == 401
        for _ in range(2):
            assert (await customer.post("/auth/login", json={"email": email, "password": password})).status_code == 200
            assert (await customer.get("/coins/wallet")).json()["trial_seconds_remaining"] == 120
        assert (await customer.get(f"/coins/wallet?workspace_id={foreign_ws}")).status_code == 403
        assert (await customer.get("/admin/coins/overview")).status_code == 403
        assert (await customer.post("/auth/admin-login", json={"email": email, "password": password})).status_code == 403
        assert (await reviewer.post("/auth/admin-login", json={"email": admin.email, "password": password})).status_code == 200
        tiers = (await customer.get("/coins/tiers")).json()
        assert [(t["price_inr"], t["total_coins"]) for t in tiers] == [(100, 300), (250, 850), (400, 1350)]
        path = "/coins/topup-requests"
        admin_path = "/admin" + path
        first = synthetic_png()
        req = {"tier_id": "tier_250", "utr_reference": uuid.uuid4().hex, "screenshot_base64": base64.b64encode(first).decode()}
        for manip in ({"price_inr": 1}, {"total_coins": 9000}, {"status": "approved"}):
            assert (await customer.post(path, json=req | manip)).status_code == 422
        assert (await customer.post(path, json=req | {"tier_id": "unknown"})).status_code == 400
        item = (await customer.post(path, json=req)).json()
        assert (item["status"], item["total_coins"], item["price_inr"]) == ("pending", 850, 250)
        key = item["id"]
        assert (await customer.post(path, json=req)).json()["id"] == key
        assert (await customer.get(path)).json()[0]["id"] == key
        assert key in {r["id"] for r in (await reviewer.get(admin_path + "?status=pending")).json()}
        assert (await reviewer.get("/coins/screenshots/" + key)).content == first
        approve = f"{admin_path}/{key}/approve"
        assert (await customer.post(approve, json={})).status_code == 403
        results = await asyncio.gather(*(reviewer.post(approve, json={}) for _ in range(4)))
        assert sorted(r.status_code for r in results) == [200, 400, 400, 400]
        assert (await reviewer.post(approve, json={})).status_code == 400
        assert (await customer.get("/coins/wallet")).json()["balance_coins"] == 850
        assert (await customer.post(path, json=req)).status_code == 409
        another = dict(req, utr_reference=uuid.uuid4().hex, screenshot_base64=base64.b64encode(synthetic_png()).decode())
        other = (await customer.post(path, json=another)).json()["id"]
        rejected = await reviewer.post(f"{admin_path}/{other}/reject", json={"notes": "Fixture amount mismatch"})
        assert rejected.json()["status"] == "rejected"
        assert (await reviewer.post(f"{admin_path}/{other}/approve", json={})).status_code == 400
        assert {r["status"] for r in (await customer.get(path)).json()} == {"approved", "rejected"}
        txs = (await customer.get("/coins/transactions")).json()
        assert sum(tx["amount_coins"] for tx in txs) == 850 == txs[0]["balance_after"]
        assert sum(tx["transaction_type"] == "topup" for tx in txs) == 1
        if redis:
            assert await redis.ping()
            await redis.aclose()


async def test_proof_reuse_race_and_cross_workspace_read():
    async with get_session() as db:
        ws, user = await owner(db)
        other_ws, other_user = await owner(db)
        with pytest.raises(HTTPException) as empty:
            await coins.reserve_call(db, workspace_id=ws, call_id=uuid.uuid4())
        assert empty.value.status_code == 402
    proof = base64.b64encode(synthetic_png()).decode()
    utr = uuid.uuid4().hex
    async def submit(workspace=ws, uid=user, ref=utr, screenshot=proof):
        async with workspace_scoped_session(workspace) as db:
            return await coins.create_topup_request(
                db, workspace_id=workspace, user_id=uid,
                payload=CoinTopupRequestCreate(tier_id="tier_100", utr_reference=ref, screenshot_base64=screenshot),
            )
    one, two = await asyncio.gather(submit(), submit(ref=utr.upper()))
    assert one.id == two.id
    with pytest.raises(HTTPException) as invalid:
        await submit(ref=utr[:8] + " " + utr[8:], screenshot=base64.b64encode(synthetic_png()).decode())
    assert invalid.value.status_code == 400
    with pytest.raises(HTTPException) as dup:
        await submit(other_ws, other_user, uuid.uuid4().hex)
    assert dup.value.status_code == 409
    with pytest.raises(HTTPException) as duplicate_utr:
        await submit(other_ws, other_user, utr, base64.b64encode(synthetic_png()).decode())
    assert duplicate_utr.value.status_code == 409
    async with get_session() as db:
        from jkr_db.models.identity import User
        with pytest.raises(HTTPException) as forbidden:
            await coins.get_screenshot_file_path(db, request_id=one.id, user=await db.get(User, other_user))
        assert forbidden.value.status_code == 403
    with pytest.raises(HTTPException) as truncated:
        await submit(ref=uuid.uuid4().hex, screenshot=base64.b64encode(synthetic_png()[:15]).decode())
    assert truncated.value.status_code == 400


@pytest.mark.parametrize("answered,spoken,expected", [(False, False, 0), (True, False, 0), (True, True, 17)])
async def test_stale_reservation_bills_only_recorded_exchange(answered, spoken, expected):
    async with get_session() as db:
        ws, _ = await owner(db, trial=True)
    async with workspace_scoped_session(ws) as db:
        a = Agent(workspace_id=ws, name="Fixture", business_identity="Fixture")
        db.add(a)
        await db.flush()
        v = AgentVersion(workspace_id=ws, agent_id=a.id, version_number=1, primary_objective="fixture",
                         ai_disclosure_text="AI", greeting_text="Hello", closing_text="Bye")
        db.add(v)
        await db.flush()
        start = datetime.now(UTC) - timedelta(minutes=25)
        cs = CallSession(workspace_id=ws, direction="outbound", agent_id=a.id, agent_version_id=v.id,
                         status="in_progress" if answered else "ringing", idempotency_key=str(uuid.uuid4()),
                         is_mock=False, started_at=start, answered_at=start if answered else None)
        db.add(cs)
        await db.flush()
        await coins.reserve_call(db, workspace_id=ws, call_id=cs.id)
        if answered:
            db.add(CallTurn(workspace_id=ws, call_session_id=cs.id, turn_ref="test", sequence_index=1,
                            speaker="customer" if spoken else "agent", text="Hello", started_at=start,
                            ended_at=start+timedelta(seconds=17)))
        await db.flush()
        assert len(await coins.reconcile_stuck_calls(db, workspace_id=ws)) == 1
        assert cs.duration_seconds == expected
        assert not await coins.reconcile_stuck_calls(db, workspace_id=ws)
        wallet = await coins.get_wallet_balance(db, workspace_id=ws)
        assert wallet.reserved_seconds == 0 and wallet.available_seconds == 120 - expected
        assert (await coins.list_transactions(db, workspace_id=ws))[0].balance_after == wallet.balance_coins
