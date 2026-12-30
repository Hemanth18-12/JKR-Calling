"""Disposable PostgreSQL only. No authentication or telephony provider calls."""
import asyncio
import os
import uuid

import pytest
from fastapi import HTTPException
from sqlalchemy.engine import make_url

from app.modules.coins import service as coins
from app.modules.identity import service as identity
from jkr_db.session import get_session, workspace_scoped_session


@pytest.fixture(autouse=True)
async def dispose_fixture_engine():
    from jkr_db import session

    if session._engine:
        await session._engine.dispose()
        session._engine = None
        session._session_factory = None
    yield
    if session._engine:
        await session._engine.dispose()
        session._engine = None
        session._session_factory = None


@pytest.mark.skipif(
    make_url(os.getenv("JKR_TEST_DATABASE_URL", "sqlite://")).host != "127.0.0.1"
    or os.getenv("DATABASE_URL") != os.getenv("JKR_TEST_DATABASE_URL"),
    reason="Requires a disposable local PostgreSQL fixture",
)
async def test_trial_once_and_concurrent_reservation():
    async with get_session() as db:
        user = await identity.create_user_with_hash(
            db, email=f"{uuid.uuid4()}@example.test", full_name="Fixture", password_hash="fixture",
        )
        await identity.provision_initial_workspace(db, user, verified_new=True)
        workspace = user._default_workspace_id
        with pytest.raises(HTTPException) as duplicate:
            await identity.create_user_with_hash(db, email=user.email, full_name="Duplicate", password_hash="fixture")
        assert duplicate.value.status_code == 409
        await coins.grant_welcome_trial(db, workspace_id=workspace, user_id=user.id)
        wallet = await coins.get_or_create_wallet(db, workspace_id=workspace)
        assert wallet.trial_seconds_remaining == 120
        wallet.balance_coins = 50

    async def reserve(call_id):
        async with workspace_scoped_session(workspace) as db:
            return await coins.reserve_call(db, workspace_id=workspace, call_id=call_id)

    ids = [uuid.uuid4(), uuid.uuid4()]
    results = await asyncio.gather(*(reserve(cid) for cid in ids), return_exceptions=True)
    assert results.count(170) == 1
    rejected = results[1 - results.index(170)]
    assert isinstance(rejected, HTTPException) and rejected.status_code == 409
    call = ids[results.index(170)]
    async with workspace_scoped_session(workspace) as db:
        for _ in range(2):
            await coins.deduct_call_coins(db, workspace_id=workspace, call_id=call, duration_seconds=135)
        wallet = await coins.get_wallet_balance(db, workspace_id=workspace)
        assert (wallet.trial_seconds_remaining, wallet.reserved_seconds, wallet.balance_coins) == (0, 0, 35)
    assert await reserve(ids[1 - results.index(170)]) == 35
    async with workspace_scoped_session(workspace) as db:
        await coins.deduct_call_coins(db, workspace_id=workspace, call_id=ids[1 - results.index(170)], duration_seconds=0)
        assert (await coins.get_wallet_balance(db, workspace_id=workspace)).available_seconds == 35


@pytest.mark.skipif(
    make_url(os.getenv("JKR_TEST_DATABASE_URL", "sqlite://")).host != "127.0.0.1"
    or os.getenv("DATABASE_URL") != os.getenv("JKR_TEST_DATABASE_URL"),
    reason="Requires a disposable local PostgreSQL fixture",
)
async def test_concurrent_approval_of_same_payment_across_workspaces():
    from jkr_db.models.coins import CoinTopupRequest

    payment = uuid.uuid4().hex
    requests = []
    async with get_session() as db:
        for ref in (payment.upper(), payment.lower()):
            user = await identity.create_user_with_hash(
                db, email=f"{uuid.uuid4()}@example.test", full_name="Fixture", password_hash="fixture",
            )
            await identity.provision_initial_workspace(db, user, verified_new=False)
            request = CoinTopupRequest(
                workspace_id=user._default_workspace_id, user_id=user.id, tier_id="starter",
                price_inr=100, base_coins=300, total_coins=300, screenshot_path="fixture",
                request_code=uuid.uuid4().hex, utr_reference=ref,
            )
            db.add(request)
            await db.flush()
            requests.append((request.id, user.id, request.workspace_id))

    async def approve(request_id, reviewer_id, workspace):
        async with get_session() as db:
            return await coins.admin_approve_topup(db, request_id=request_id, reviewer_id=reviewer_id)

    results = await asyncio.gather(*(approve(*args) for args in requests), return_exceptions=True)
    assert sum(isinstance(result, HTTPException) and result.status_code == 409 for result in results) == 1
    balances = []
    for _, _, workspace in requests:
        async with workspace_scoped_session(workspace) as db:
            wallet = await coins.get_wallet_balance(db, workspace_id=workspace)
            balances.append(wallet.balance_coins)
            assert wallet.trial_seconds_remaining == 0
    assert sorted(balances) == [0, 300]
