from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

from app.deps import get_auth_context
from app.modules.identity.router import DeletionRequest, request_account_deletion
from jkr_db.models.identity import User


async def test_account_deletion_requires_authentication_and_explicit_confirmation():
    with pytest.raises(HTTPException) as missing:
        await get_auth_context(None)
    assert missing.value.status_code == 401
    with pytest.raises(HTTPException) as invalid:
        await request_account_deletion(DeletionRequest(confirmation="yes"), None, None)
    assert invalid.value.status_code == 422


async def test_deletion_request_is_idempotent_and_user_scoped():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as connection:
            await connection.run_sync(User.__table__.create)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory.begin() as db:
            owner = User(email="owner@example.test", full_name="Owner")
            other = User(email="other@example.test", full_name="Other")
            db.add_all([owner, other])
            await db.flush()
            payload = DeletionRequest(confirmation="DELETE")
            first = await request_account_deletion(payload, SimpleNamespace(user=owner), db)
            second = await request_account_deletion(payload, SimpleNamespace(user=owner), db)
            assert first == second and first["status"] == "requested"
            assert first["requested_at"] is not None
            await db.refresh(other)
            assert other.deletion_requested_at is None
    finally:
        await engine.dispose()
