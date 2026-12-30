from __future__ import annotations

import base64
import hashlib
import hmac
import time
import uuid
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from fastapi import status
from fastapi.testclient import TestClient
from jkr_db.models.coins import CoinTopupRequest, CoinTransaction, CoinWallet
from jkr_db.models.identity import User
from jkr_db.models.tenancy import Organization, Workspace, WorkspaceMember
from jkr_db.session import get_engine, get_session, workspace_scoped_session
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.main import app
from app.modules.coins.whatsapp_service import (
    format_ist_timestamp,
    generate_short_request_code,
    generate_signed_screenshot_token,
    is_admin_sender,
    normalize_phone_number,
    process_inbound_whatsapp_webhook,
    send_whatsapp_admin_alert,
    verify_meta_signature,
    verify_signed_screenshot_token,
    verify_twilio_signature,
)


import json
import sqlite3
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

# SQLite JSONB and ARRAY compatibility for test environment
sqlite3.register_adapter(list, json.dumps)


@compiles(JSONB, "sqlite")
def compile_jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(ARRAY, "sqlite")
def compile_array_sqlite(type_, compiler, **kw):
    return "JSON"


@pytest.fixture
async def memory_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            Workspace.metadata.create_all,
            tables=[
                Organization.__table__,
                Workspace.__table__,
                User.__table__,
                CoinWallet.__table__,
                CoinTransaction.__table__,
                CoinTopupRequest.__table__,
            ],
        )
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


def test_health_lightweight_does_not_touch_db(client: TestClient):
    """Test 1: GET /health must be lightweight and return 200 OK without requiring active DB query."""
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "email_provider" in data


def test_health_db_monitoring_endpoint(client: TestClient):
    """Test 2: GET /health/db dedicated database health check returns status, latency, and pool stats."""
    resp = client.get("/health/db")
    assert resp.status_code in (200, 503)
    data = resp.json()
    assert "database" in data
    assert "pool" in data
    assert "latency_ms" in data["database"]
    assert not {"host", "name"}.intersection(data["database"])


def test_health_uses_effective_modes_and_omits_sender(client: TestClient, monkeypatch):
    monkeypatch.setenv("BREVO_SENDER_EMAIL", "private@example.test")
    data = client.get("/health").json()
    assert data["voice_pipeline_revision"] == "business-v3"
    assert data["effective_stt_mode"] in {"batch", "streaming"}
    assert "brevo_sender" not in data


def test_signed_screenshot_token_roundtrip_and_security():
    """Test 3: Signed screenshot URL tokens are verifiable, tamper-evident, and respect expiry."""
    req_id = uuid.uuid4()

    # Valid token
    token = generate_signed_screenshot_token(req_id, expires_in_seconds=300)
    valid, extracted_id, err = verify_signed_screenshot_token(token)
    assert valid is True
    assert extracted_id == req_id
    assert err == ""

    # Expired token
    expired_token = generate_signed_screenshot_token(req_id, expires_in_seconds=-10)
    valid, extracted_id, err = verify_signed_screenshot_token(expired_token)
    assert valid is False
    assert "expired" in err.lower()

    # Tampered token
    tampered_token = token[:-4] + "ABCD"
    valid, extracted_id, err = verify_signed_screenshot_token(tampered_token)
    assert valid is False


def test_phone_number_normalization_and_admin_gate():
    """Test 4: Phone numbers normalize correctly and enforce strict ADMIN_NOTIFY_WHATSAPP matching."""
    settings = get_settings()
    settings.admin_notify_whatsapp = "+918019101606"

    assert normalize_phone_number("whatsapp:+918019101606") == "918019101606"
    assert normalize_phone_number("+91 8019 101606") == "918019101606"
    assert normalize_phone_number("8019101606") == "8019101606"

    # Authorized admin sender
    assert is_admin_sender("+918019101606", settings) is True
    assert is_admin_sender("whatsapp:+918019101606", settings) is True

    # Unauthorized senders
    assert is_admin_sender("+919999999999", settings) is False
    assert is_admin_sender("whatsapp:+14155238886", settings) is False


def test_twilio_signature_verification():
    """Test 5: Twilio HMAC-SHA1 signature verification passes for authentic payloads and rejects tampering."""
    url = "https://jkr-api.onrender.com/webhooks/whatsapp"
    auth_token = "test_auth_token_12345"
    post_data = {"From": "whatsapp:+918019101606", "Body": "APPROVE TP-4821"}

    # Construct genuine signature
    data_to_sign = url
    for key in sorted(post_data.keys()):
        data_to_sign += f"{key}{post_data[key]}"
    computed = hmac.new(auth_token.encode("utf-8"), data_to_sign.encode("utf-8"), hashlib.sha1).digest()
    valid_sig = base64.b64encode(computed).decode("utf-8")

    assert verify_twilio_signature(url, post_data, valid_sig, auth_token) is True
    assert verify_twilio_signature(url, post_data, "fake_signature_abc", auth_token) is False
    assert verify_twilio_signature(url, {"From": "whatsapp:+919999999999"}, valid_sig, auth_token) is False


def test_meta_signature_verification():
    """Test 6: Meta HMAC-SHA256 signature verification passes for valid payloads and rejects tampering."""
    app_secret = "test_meta_app_secret_abc123"
    raw_body = b'{"entry":[{"changes":[{"value":{"messages":[{"from":"918019101606","text":{"body":"APPROVE"}}]}}]}]}'

    computed = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    valid_header = f"sha256={computed}"

    assert verify_meta_signature(raw_body, valid_header, app_secret) is True
    assert verify_meta_signature(raw_body, "sha256=invalidhash", app_secret) is False


@pytest.mark.asyncio
async def test_inbound_webhook_security_gate_ignores_unauthorized_number(memory_db: AsyncSession):
    """Test 7: Inbound WhatsApp messages from non-admin numbers are rejected by security gate."""
    settings = get_settings()
    settings.admin_notify_whatsapp = "+918019101606"

    code, msg = await process_inbound_whatsapp_webhook(
        memory_db,
        from_phone="+919876543210",  # Attacker / random user phone
        message_text="APPROVE TP-1234",
        settings=settings,
    )
    assert code == 200
    assert "not authorized" in msg.lower()


@pytest.mark.asyncio
async def test_idempotent_approval_and_ledger_credit(memory_db: AsyncSession):
    """Test 8: Approving a topup credits coins once; approving again returns idempotent message without double credit."""
    settings = get_settings()
    settings.admin_notify_whatsapp = "+918019101606"

    db = memory_db
    db.add(User(id=uuid.uuid4(), email="jkrcalling4@gmail.com", full_name="Admin", is_active=True,
                is_platform_super_admin=True))
    # Create test workspace and user
    org_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    user_id = uuid.uuid4()
    req_id = uuid.uuid4()
    req_code = generate_short_request_code(req_id)

    org = Organization(id=org_id, name="Test Organization")
    db.add(org)
    ws = Workspace(id=ws_id, organization_id=org_id, name="Test Yoga Studio", slug=f"test-yoga-{req_code.lower()}")
    db.add(ws)
    user = User(
        id=user_id,
        email=f"yoga-{req_code.lower()}@example.com",
        full_name="Yoga Owner",
        is_active=True,
        is_platform_super_admin=False,
    )
    db.add(user)

    # Create wallet with initial 100 coins
    wallet = CoinWallet(
        workspace_id=ws_id,
        balance_coins=100,
        total_recharged_coins=100,
        total_spent_coins=0,
    )
    db.add(wallet)

    # Create pending topup request for 850 coins (₹250 tier)
    topup = CoinTopupRequest(
        id=req_id,
        workspace_id=ws_id,
        user_id=user_id,
        tier_id="tier_250",
        price_inr=250,
        base_coins=800,
        bonus_coins=50,
        total_coins=850,
        screenshot_path="dummy.png",
        status="pending",
        request_code=req_code,
        utr_reference="UTRTEST888999",
        notification_status="pending",
    )
    db.add(topup)
    await db.flush()

    from app.modules.coins import service
    from fastapi import HTTPException
    for ambiguous in ("YES", "APPROVE", f"Do not approve {req_code}"):
        await process_inbound_whatsapp_webhook(
            db, from_phone=settings.admin_notify_whatsapp, message_text=ambiguous, settings=settings,
        )
        assert topup.status == "pending"

    # 1. Execute first approval via WhatsApp from +918019101606
    code1, reply1 = await process_inbound_whatsapp_webhook(
        db,
        from_phone="+918019101606",
        message_text=f"APPROVE {req_code}",
        settings=settings,
    )
    assert code1 == 200
    assert "Approved" in reply1
    assert "850 coins" in reply1

    # Verify wallet balance was credited exactly once
    await db.refresh(wallet)
    assert wallet.balance_coins == 100 + 850  # 950 coins

    # Verify CoinTransaction was recorded
    tx_res = await db.execute(
        select(CoinTransaction).where(
            CoinTransaction.workspace_id == ws_id,
            CoinTransaction.reference_id == str(req_id),
        )
    )
    txs = tx_res.scalars().all()
    assert len(txs) == 1
    assert txs[0].amount_coins == 850
    assert txs[0].transaction_type == "topup"

    # 2. Replay test: Send identical approval message a second time
    code2, reply2 = await process_inbound_whatsapp_webhook(
        db,
        from_phone="+918019101606",
        message_text=f"APPROVE {req_code}",
        settings=settings,
    )
    assert code2 == 200
    assert "already approved" in reply2.lower()

    # Verify balance did NOT increase again (remains 950)
    await db.refresh(wallet)
    assert wallet.balance_coins == 950

    # Verify no duplicate transactions were inserted
    tx_res2 = await db.execute(
        select(CoinTransaction).where(
            CoinTransaction.workspace_id == ws_id,
            CoinTransaction.reference_id == str(req_id),
        )
    )
    assert len(tx_res2.scalars().all()) == 1
    duplicate = CoinTopupRequest(
        workspace_id=ws_id, user_id=user_id, tier_id="tier_250", price_inr=250,
        base_coins=800, bonus_coins=50, total_coins=850, screenshot_path="dummy.png",
        request_code="TP-000000", utr_reference="  utrtest888999  ", status="pending",
    )
    db.add(duplicate)
    await db.flush()
    with pytest.raises(HTTPException) as failure:
        await service.admin_approve_topup(db, request_id=duplicate.id, reviewer_id=topup.reviewed_by)
    assert failure.value.status_code == 409
    assert wallet.balance_coins == 950
    assert duplicate.status == "pending"


@pytest.mark.asyncio
async def test_rejection_flow_from_whatsapp(memory_db: AsyncSession):
    """Test 9: Admin can reject a request with reason via WhatsApp."""
    settings = get_settings()
    settings.admin_notify_whatsapp = "+918019101606"

    db = memory_db
    db.add(User(id=uuid.uuid4(), email="jkrcalling4@gmail.com", full_name="Admin", is_active=True,
                is_platform_super_admin=True))
    org_id = uuid.uuid4()
    ws_id = uuid.uuid4()
    user_id = uuid.uuid4()
    req_id = uuid.uuid4()
    req_code = generate_short_request_code(req_id)

    org = Organization(id=org_id, name="Test Auto Org")
    db.add(org)
    ws = Workspace(id=ws_id, organization_id=org_id, name="Test Auto Garage", slug=f"test-garage-{req_code.lower()}")
    db.add(ws)
    user = User(
        id=user_id,
        email=f"garage-{req_code.lower()}@example.com",
        full_name="Garage Admin",
        is_active=True,
    )
    db.add(user)

    topup = CoinTopupRequest(
        id=req_id,
        workspace_id=ws_id,
        user_id=user_id,
        tier_id="tier_100",
        price_inr=100,
        base_coins=300,
        bonus_coins=0,
        total_coins=300,
        screenshot_path="dummy.png",
        status="pending",
        request_code=req_code,
        utr_reference="UTRFAKE123",
        notification_status="pending",
    )
    db.add(topup)
    await db.flush()

    code, reply = await process_inbound_whatsapp_webhook(
        db,
        from_phone="+918019101606",
        message_text=f"REJECT {req_code} Invalid UTR number",
        settings=settings,
    )
    assert code == 200
    assert "Rejected" in reply

    await db.refresh(topup)
    assert topup.status == "rejected"
    assert topup.approved_via == "whatsapp"
    assert "Invalid UTR" in (topup.admin_notes or "")


@pytest.mark.parametrize("content_type", ["application/json", "application/x-www-form-urlencoded"])
async def test_unsigned_approval_is_rejected(content_type, monkeypatch):
    from app.modules.coins.router import whatsapp_webhook
    from fastapi import HTTPException
    from types import SimpleNamespace

    settings = get_settings()
    monkeypatch.setattr(settings, "twilio_auth_token", "fixture")
    monkeypatch.setattr(settings, "whatsapp_webhook_secret", "fixture")
    request = SimpleNamespace(headers={"content-type": content_type}, body=AsyncMock(return_value=b"{}"))
    with pytest.raises(HTTPException) as failure:
        await whatsapp_webhook(request, db=None)
    assert failure.value.status_code == 403


async def test_signed_twilio_approval_reaches_handler(monkeypatch):
    from app.modules.coins.router import whatsapp_webhook
    from types import SimpleNamespace

    settings = get_settings()
    monkeypatch.setattr(settings, "twilio_auth_token", "fixture")
    monkeypatch.setattr(settings, "public_webhook_base_url", "https://example.test")
    path = "/webhooks/whatsapp"
    data = "https://example.test" + path + "BodyAPPROVE TP-1234Fromwhatsapp:+12025550123"
    signature = base64.b64encode(hmac.new(b"fixture", data.encode(), hashlib.sha1).digest()).decode()
    request = SimpleNamespace(
        headers={"content-type": "application/x-www-form-urlencoded", "x-twilio-signature": signature},
        body=AsyncMock(return_value=b"Body=APPROVE+TP-1234&From=whatsapp%3A%2B12025550123"),
        url=SimpleNamespace(path=path, query=""),
    )
    handler = AsyncMock(return_value=(200, "OK"))
    monkeypatch.setattr("app.modules.coins.whatsapp_service.process_inbound_whatsapp_webhook", handler)
    response = await whatsapp_webhook(request, db=None)
    assert response.status_code == 200
    handler.assert_awaited_once()
