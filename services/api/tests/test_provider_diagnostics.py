"""Tests for secret-safe provider diagnostics and Sarvam WS 402 classification."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import Settings
from app.live_providers.provider_diagnostics import run_provider_diagnostics
from app.live_providers.sarvam_streaming_tts import _classify_error
from app.live_providers.streaming_tts import TTSFailureClass


def _settings() -> Settings:
    return Settings(
        app_env="production",
        enable_live_calls=True,
        tts_provider="sarvam",
        authorized_test_numbers="+918019101606",
        public_webhook_base_url="https://jkr-api.onrender.com",
        twilio_account_sid="ACsecretaccountsid0000000000001234",
        twilio_auth_token="super-secret-twilio-token",
        twilio_from_number="+15005550006",
        twilio_whatsapp_from="whatsapp:+14155238886",
        whatsapp_webhook_secret="super-secret-wa-hook",
        sarvam_api_key="sk_sarvam_super_secret",
        sarvam_tts_api_key="sk_sarvam_tts_super_secret",
        cartesia_api_key="sk_car_super_secret",
        inworld_api_key="Basic_inworld_super_secret_base64==",
        openai_api_key="sk_openai_super_secret",
        groq_api_key="gsk_groq_super_secret",
        appointment_whatsapp_enabled=True,
    )


def test_sarvam_streaming_tts_classifies_402_as_payment_required():
    assert _classify_error("402: insufficient credits", status_code=402) is TTSFailureClass.PAYMENT_REQUIRED
    assert _classify_error("402: quota exhausted", status_code="402") is TTSFailureClass.PAYMENT_REQUIRED
    assert _classify_error("401: invalid key", status_code=401) is TTSFailureClass.AUTH_ERROR
    assert _classify_error("429: rate limit", status_code=429) is TTSFailureClass.RATE_LIMIT


@pytest.mark.asyncio
async def test_provider_diagnostics_never_leaks_secrets_and_defaults_non_billable(monkeypatch):
    monkeypatch.setenv("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN", "HX" + "a" * 30 + "f9")
    settings = _settings()

    async def fake_get(self, url, headers=None, params=None):
        req = httpx.Request("GET", url)
        if url.endswith("/Balance.json"):
            return httpx.Response(200, json={"balance": "12.50", "currency": "USD"}, request=req)
        if url.endswith("/Calls.json"):
            return httpx.Response(200, json={"calls": [{"sid": "CA" + "1" * 32, "status": "completed", "duration": "12", "direction": "outbound-api", "to": "+918019101606", "start_time": "2026-12-31"}]}, request=req)
        if url.endswith("/Notifications.json"):
            return httpx.Response(200, json={"notifications": [{"error_code": "11200", "log": "0", "call_sid": "CA" + "1" * 32, "date_created": "2026-12-31"}]}, request=req)
        if url.endswith("/Messages.json"):
            return httpx.Response(200, json={"messages": [{"sid": "SM" + "2" * 32, "from": "whatsapp:+14155238886", "to": "whatsapp:+918019101606", "direction": "outbound-api", "status": "failed", "error_code": 63015, "date_sent": "2026-12-31"}]}, request=req)
        if "content.twilio.com" in url:
            return httpx.Response(200, json={"contents": [{"sid": "HX" + "a" * 30 + "f9", "friendly_name": "appt_en", "language": "en", "types": {"twilio/text": {}}}]}, request=req)
        if url.endswith(".json"):
            return httpx.Response(200, json={"sid": settings.twilio_account_sid, "status": "active", "type": "Full"}, request=req)
        if "api.cartesia.ai/voices" in url:
            return httpx.Response(200, json=[{"id": "v1"}], request=req)
        if "api.inworld.ai/tts/v1/voices" in url:
            assert headers and headers["Authorization"].startswith("Basic ")
            assert "Bearer " not in headers["Authorization"]
            return httpx.Response(200, json={"voices": [{"voiceId": "Riya"}]}, request=req)
        if "api.inworld.ai/v1/models" in url:
            return httpx.Response(200, json={"data": [{"id": "inworld/models/gemma-4-26b-a4b-it"}]}, request=req)
        if "api.openai.com/v1/models" in url:
            return httpx.Response(403, request=req)
        if "api.groq.com/openai/v1/models" in url:
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-oss-20b"}, {"id": "whisper-large-v3-turbo"}]}, request=req)
        return httpx.Response(404, request=req)

    sarvam_post = AsyncMock()
    with (
        patch.object(httpx.AsyncClient, "get", fake_get),
        patch.object(httpx.AsyncClient, "post", sarvam_post),
        patch("app.live_providers.provider_diagnostics._probe_db_and_redis", AsyncMock(return_value={"database": {"ok": True}, "redis": {"ok": True}})),
    ):
        report = await run_provider_diagnostics(settings, probe=True, probe_sarvam_tts=False)

    # Zero billable POST calls when probe_sarvam_tts=False
    sarvam_post.assert_not_awaited()

    serialized = json.dumps(report)
    for forbidden in (
        "ACsecretaccountsid0000000000001234",
        "super-secret-twilio-token",
        "super-secret-wa-hook",
        "sk_sarvam_super_secret",
        "sk_sarvam_tts_super_secret",
        "sk_car_super_secret",
        "Basic_inworld_super_secret_base64==",
        "sk_openai_super_secret",
        "gsk_groq_super_secret",
        "+918019101606",
        "HX" + "a" * 30 + "f9",
    ):
        assert forbidden not in serialized, f"Secret leaked in diagnostic output: {forbidden}"

    assert report["whatsapp"]["is_twilio_sandbox"] is True
    assert report["whatsapp"]["appointment_templates"]["en"]["valid_hx_format"] is True
    assert report["probes"]["twilio"]["balance"]["balance"] == "12.50"
    assert report["probes"]["twilio"]["recent_messages"][0]["error_code"] == 63015
    assert report["probes"]["openai_models"]["category"] == "auth_failed"
    assert report["probes"]["openai_models"]["http_status"] == 403
    assert report["probes"]["groq_models"]["model_count"] == 2
    assert set(report["probes"]["groq_models"]["available_target_models"]) == {"openai/gpt-oss-20b", "whisper-large-v3-turbo"}
    assert report["probes"]["cartesia_voices"]["voice_count"] == 1
    assert report["probes"]["inworld_voices"]["voice_count"] == 1
    assert report["probes"]["sarvam_balance_api"]["available"] is False
    assert report["credentials_present"]["inworld_api_key"] is True
    assert report["routing"]["tts_order"][0] == "sarvam"
    assert "inworld_tts" in report["providers"]
    assert "groq_llm" in report["providers"]
    assert report["providers"]["openai"]["status"] == "auth_failed"
    assert "403" in (report["providers"]["openai"]["remediation"] or "")


def test_admin_provider_diagnostics_route_requires_super_admin():
    import inspect
    from app.modules.coins.router import require_super_admin
    from app.modules.live_call.router import admin_provider_diagnostics

    sig = inspect.signature(admin_provider_diagnostics)
    assert sig.parameters["_auth"].default.dependency is require_super_admin


@pytest.mark.asyncio
async def test_admin_provider_diagnostics_endpoint_auth_matrix():
    """Verify unauthenticated -> 401, normal user -> 403, wrong super-admin email -> 403, allowed super-admin -> 200."""
    import types
    import uuid
    import httpx
    from fastapi import FastAPI
    from app.config import get_settings
    from app.deps import AuthContext, get_auth_context
    from app.modules.live_call.router import router as live_call_router

    app = FastAPI()
    app.include_router(live_call_router, prefix="/api/v1")
    app.dependency_overrides[get_settings] = _settings

    fake_diag = AsyncMock(return_value={"env": "production", "probe_executed": True, "ok": True})

    def _ctx(email: str, is_super: bool) -> AuthContext:
        user = types.SimpleNamespace(id=uuid.uuid4(), email=email, is_platform_super_admin=is_super)
        session = types.SimpleNamespace(id=uuid.uuid4())
        return AuthContext(user=user, session=session)

    with patch("app.live_providers.provider_diagnostics.run_provider_diagnostics", fake_diag):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            # 1. Unauthenticated request (real get_auth_context runs without cookie)
            resp_unauth = await client.get("/api/v1/live-call/admin/provider-diagnostics?probe=true")
            assert resp_unauth.status_code == 401
            fake_diag.assert_not_awaited()

            # 2. Normal authenticated customer
            app.dependency_overrides[get_auth_context] = lambda: _ctx("customer@example.com", False)
            resp_user = await client.get("/api/v1/live-call/admin/provider-diagnostics?probe=true")
            assert resp_user.status_code == 403
            fake_diag.assert_not_awaited()

            # 3. Wrong email even if flag were set
            app.dependency_overrides[get_auth_context] = lambda: _ctx("other@example.com", True)
            resp_wrong_email = await client.get("/api/v1/live-call/admin/provider-diagnostics?probe=true")
            assert resp_wrong_email.status_code == 403
            fake_diag.assert_not_awaited()

            # 4. Authorized platform super-admin
            app.dependency_overrides[get_auth_context] = lambda: _ctx("jkrcalling4@gmail.com", True)
            resp_ok = await client.get("/api/v1/live-call/admin/provider-diagnostics?probe=true")
            assert resp_ok.status_code == 200
            assert resp_ok.json()["probe_executed"] is True
            fake_diag.assert_awaited_once()
            _, kwargs = fake_diag.call_args
            assert kwargs["probe"] is True
            assert kwargs["probe_sarvam_tts"] is False


def test_whatsapp_sandbox_diagnostics_require_current_enrollment(monkeypatch):
    from datetime import UTC, datetime, timedelta
    from app.live_providers.provider_diagnostics import _whatsapp_config

    settings = _settings()
    monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_RECIPIENT", "+919876543210")
    monkeypatch.delenv("TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID", raising=False)
    for hours, ready in [(1, True), (25, False), (73, False)]:
        joined = datetime.now(UTC) - timedelta(hours=hours)
        monkeypatch.setenv("TWILIO_WHATSAPP_SANDBOX_JOINED_AT", joined.isoformat())
        report = _whatsapp_config(settings)
        assert report["ready"] is ready
        assert "+919876543210" not in json.dumps(report)
