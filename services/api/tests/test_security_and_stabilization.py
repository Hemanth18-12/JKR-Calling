from __future__ import annotations

import base64
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from pydantic import ValidationError


@pytest.mark.asyncio
async def test_otp_universal_123456_bypass_removed():
    from app.config import Settings
    from app.modules.identity import service as identity_service

    db = AsyncMock()
    empty_result = MagicMock()
    empty_result.scalar_one_or_none.return_value = None
    db.execute = AsyncMock(return_value=empty_result)

    with pytest.raises(HTTPException) as exc:
        await identity_service.verify_otp_code(
            db,
            email="admin@example.com",
            purpose="login",
            code="123456",
            settings=Settings(session_secret="test-secret"),
        )
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_otp_123456_does_not_bypass_active_mismatched_otp():
    from app.config import Settings
    from app.modules.identity import service as identity_service

    settings = Settings(session_secret="test-secret")
    active_record = SimpleNamespace(
        email="user@example.com",
        purpose="login",
        code_hash=identity_service._hash_otp_code("987654", email="user@example.com", secret=settings.session_secret),
        attempts=0,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
        consumed_at=None,
    )
    db = AsyncMock()
    res = MagicMock()
    res.scalar_one_or_none.return_value = active_record
    db.execute = AsyncMock(return_value=res)

    with pytest.raises(HTTPException) as exc:
        await identity_service.verify_otp_code(
            db,
            email="user@example.com",
            purpose="login",
            code="123456",
            settings=settings,
        )
    assert exc.value.status_code == 400
    assert active_record.attempts == 1
    assert active_record.consumed_at is None


def test_coin_screenshot_validation_and_path_containment():
    from app.modules.coins import service as coins_service

    assert coins_service.detect_image_type(b"\x89PNG\r\n\x1a\nxxxx") == (".png", "image/png")
    assert coins_service.detect_image_type(b"\xff\xd8\xff\xe0xxxx") == (".jpg", "image/jpeg")
    assert coins_service.detect_image_type(b"RIFF\x00\x00\x00\x00WEBPxxxx") == (".webp", "image/webp")
    assert coins_service.detect_image_type(b"<svg onload=alert(1)>") is None
    assert coins_service.detect_image_type(b"<html>bad</html>") is None

    with pytest.raises(HTTPException) as exc:
        coins_service.resolve_screenshot_path("../../etc/passwd")
    assert exc.value.status_code == 400

    valid = coins_service.resolve_screenshot_path(f"{uuid.uuid4()}.png")
    assert valid.is_relative_to(coins_service.SCREENSHOTS_DIR.resolve())


@pytest.mark.asyncio
async def test_create_topup_rejects_svg_and_oversized_payload():
    from app.modules.coins import service as coins_service
    from app.modules.coins.schemas import CoinTopupRequestCreate

    db = AsyncMock()
    dup_res = MagicMock()
    dup_res.first.return_value = None
    db.execute = AsyncMock(return_value=dup_res)

    svg_b64 = base64.b64encode(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>").decode("ascii")
    with pytest.raises(HTTPException) as exc:
        await coins_service.create_topup_request(
            db,
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            payload=CoinTopupRequestCreate(
                tier_id="tier_100",
                screenshot_base64=f"data:image/svg+xml;base64,{svg_b64}",
                utr_reference="428190182746",
            ),
        )
    assert exc.value.status_code == 400

    huge_b64 = "A" * (coins_service.MAX_SCREENSHOT_BASE64_CHARS + 100)
    with pytest.raises(HTTPException) as exc_size:
        await coins_service.create_topup_request(
            db,
            workspace_id=uuid.uuid4(),
            user_id=uuid.uuid4(),
            payload=CoinTopupRequestCreate(
                tier_id="tier_100",
                screenshot_base64=huge_b64,
                utr_reference="428190182746",
            ),
        )
    assert exc_size.value.status_code == 413


def test_reconcile_stuck_calls_includes_dialing_ringing_and_null_started_at():
    src = Path(__file__).resolve().parents[1] / "app" / "modules" / "coins" / "service.py"
    text = src.read_text()
    assert '"dialing"' in text and '"ringing"' in text
    assert "CallSession.started_at.is_(None)" in text


def test_assert_public_host_blocks_unspecified_ips():
    from app.security import SSRFBlockedError, assert_public_host

    with patch("app.security.socket.getaddrinfo", return_value=[(2, 1, 6, "", ("0.0.0.0", 0))]):
        with pytest.raises(SSRFBlockedError):
            assert_public_host("unspecified.example", "http://unspecified.example")

    with patch("app.security.socket.getaddrinfo", return_value=[(10, 1, 6, "", ("::", 0, 0, 0))]):
        with pytest.raises(SSRFBlockedError):
            assert_public_host("unspecified6.example", "http://unspecified6.example")


def test_main_cors_blocks_arbitrary_vercel_origins_and_hides_exception_details():
    import re

    src = (Path(__file__).resolve().parents[1] / "app" / "main.py").read_text()
    assert 'allow_origin_regex=r"https://.*\\.vercel\\.app' not in src
    assert '"detail": str(exc)' not in src

    pattern = re.compile(r"^https://jkr-calling(-[a-z0-9-]+)?\.vercel\.app$")
    assert pattern.match("https://jkr-calling.vercel.app")
    assert pattern.match("https://jkr-calling-git-fix-123.vercel.app")
    assert not pattern.match("https://evil.vercel.app")
    assert not pattern.match("https://jkr-calling.evil.vercel.app")


def test_supervisor_routes_do_not_allow_calls_view_only():
    from app.modules.calls.router import router as calls_router

    expected = {
        "/calls/{call_id}/whisper": "calls:transfer",
        "/calls/{call_id}/listen": "calls:transfer",
        "/calls/{call_id}/barge": "calls:takeover",
        "/calls/{call_id}/terminate": "calls:takeover",
    }
    seen = {}
    for route in calls_router.routes:
        if getattr(route, "path", None) in expected:
            src_repr = str([d.call for d in route.dependant.dependencies])
            # Inspect dependency closure variables for permission key
            perm = None
            for dep in route.dependant.dependencies:
                closure = getattr(dep.call, "__closure__", None) or ()
                for cell in closure:
                    if isinstance(cell.cell_contents, str) and cell.cell_contents.startswith("calls:"):
                        perm = cell.cell_contents
            seen[route.path] = perm
    assert seen == expected


def test_invitation_details_is_public_route():
    from app.db import platform_db
    from app.modules.tenancy.router import get_public_invitation_details
    import inspect

    sig = inspect.signature(get_public_invitation_details)
    assert sig.parameters["db"].default.dependency is platform_db


def test_widget_session_request_validates_phone():
    from app.modules.widget.router import StartWidgetSessionRequest

    ws_agent = uuid.uuid4()
    valid = StartWidgetSessionRequest(agent_id=ws_agent, visitor_phone="+919876543210")
    assert valid.visitor_phone == "+919876543210"

    empty = StartWidgetSessionRequest(agent_id=ws_agent, visitor_phone="   ")
    assert empty.visitor_phone is None

    with pytest.raises(ValidationError):
        StartWidgetSessionRequest(agent_id=ws_agent, visitor_phone="not-a-phone")


def test_firebase_auth_allows_small_clock_skew():
    src = (Path(__file__).resolve().parents[1] / "app" / "modules" / "identity" / "firebase_auth.py").read_text()
    assert "leeway=10" in src
    assert "auth_time > time.time() + 10" in src
