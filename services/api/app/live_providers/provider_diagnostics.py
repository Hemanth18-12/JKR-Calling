"""Secret-safe provider-readiness diagnostic for Render Shell and super-admin API.

Never prints or returns API keys, tokens, passwords, full phone numbers,
raw HTTP response bodies, or credentialed URLs.

Usage on Render Shell (zero paid calls by default):
    uv run --no-sync python -m app.live_providers.provider_diagnostics --probe
Optional single short Sarvam TTS check (consumes ~2 chars of Sarvam credit):
    uv run --no-sync python -m app.live_providers.provider_diagnostics --probe --probe-sarvam-tts
"""
from __future__ import annotations

import argparse
import base64
import asyncio
import json
import os
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import Settings, get_settings
from app.live_providers._speech_common import (
    basic_auth_header,
    require_wav,
    ordered_llm_providers,
    ordered_stt_providers,
    ordered_tts_providers,
    select_tts_provider,
)
from app.live_providers.readiness import assess_voice_readiness
from app.live_providers.tts_recovery import tts_circuit_status

_HX_RE = re.compile(r"^HX[0-9a-fA-F]{32}$")
_GROQ_TARGET_MODELS = ("openai/gpt-oss-20b", "openai/gpt-oss-120b", "whisper-large-v3-turbo")


def _mask_tail(value: str | None, keep: int = 4) -> str | None:
    if not value:
        return None
    s = value.strip()
    if len(s) <= keep:
        return "*" * len(s)
    return f"****{s[-keep:]}"


def _mask_sid(value: str | None) -> str | None:
    if not value:
        return None
    s = value.strip()
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:2]}****{s[-4:]}"


def _safe_url_summary(url: str | None) -> dict[str, Any]:
    if not url:
        return {"configured": False}
    parsed = urlsplit(url.strip())
    return {
        "configured": True,
        "scheme": parsed.scheme or None,
        "host": parsed.hostname or None,
        "has_trailing_slash": url.endswith("/"),
    }


def _env_var(name: str) -> str:
    return (os.getenv(name) or "").strip()


def _iso_ts(value: object) -> str | None:
    if isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value, tz=UTC).isoformat()
    if isinstance(value, str) and value:
        return value
    return None


def _template_status(env_name: str) -> dict[str, Any]:
    val = _env_var(env_name)
    return {
        "configured": bool(val),
        "valid_hx_format": bool(_HX_RE.match(val)) if val else False,
        "masked_sid": _mask_sid(val) if val else None,
    }


def _whatsapp_config(settings: Settings) -> dict[str, Any]:
    wa_from = (settings.twilio_whatsapp_from or "").strip()
    clean_from = wa_from.removeprefix("whatsapp:").strip()
    from jkr_db.appointment_notifications import SANDBOX, sandbox_age
    from jkr_db.phone import normalize_e164

    is_sandbox = clean_from == SANDBOX
    appt_templates = {
        "en": _template_status("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN"),
        "te": _template_status("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE"),
        "hi": _template_status("TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_HI"),
    }
    loc_templates = {
        "en": _template_status("TWILIO_WHATSAPP_LOCATION_CONTENT_SID_EN"),
        "te": _template_status("TWILIO_WHATSAPP_LOCATION_CONTENT_SID_TE"),
        "hi": _template_status("TWILIO_WHATSAPP_LOCATION_CONTENT_SID_HI"),
    }
    callback_info = _safe_url_summary(settings.effective_public_webhook_base_url)
    blockers: list[str] = []
    if not settings.appointment_whatsapp_enabled:
        blockers.append("APPOINTMENT_WHATSAPP_ENABLED is false")
    if settings.whatsapp_provider != "twilio":
        blockers.append("Appointment messaging requires WHATSAPP_PROVIDER=twilio")
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        blockers.append("Missing Twilio credentials")
    try:
        if normalize_e164(clean_from) != clean_from:
            raise ValueError
    except ValueError:
        blockers.append("TWILIO_WHATSAPP_FROM must be an E.164 WhatsApp sender")
    if is_sandbox:
        recipient = _env_var("TWILIO_WHATSAPP_SANDBOX_RECIPIENT")
        age = sandbox_age(recipient, datetime.now(UTC))
        if age is None:
            blockers.append("Missing or expired Sandbox enrollment")
        elif age >= timedelta(hours=24) and not _template_status(
            "TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID"
        )["valid_hx_format"]:
            blockers.append("Sandbox session closed and no pre-approved reminder configured")
    elif not any(t["valid_hx_format"] for t in appt_templates.values()):
        blockers.append("No valid TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_{EN,TE,HI} configured")
    if callback_info.get("scheme") != "https":
        blockers.append("PUBLIC_WEBHOOK_BASE_URL must be HTTPS for signed status callbacks")
    return {
        "enabled": settings.appointment_whatsapp_enabled,
        "provider": settings.whatsapp_provider,
        "sender_configured": bool(wa_from),
        "sender_masked": _mask_tail(clean_from) if clean_from else None,
        "is_twilio_sandbox": is_sandbox,
        "webhook_secret_set": bool(settings.whatsapp_webhook_secret),
        "callback_url": callback_info,
        "appointment_templates": appt_templates,
        "location_templates": loc_templates,
        "ready": not blockers,
        "blockers": blockers,
    }


async def _probe_http_get(
    url: str,
    headers: dict[str, str],
    *,
    timeout: float = 6.0,
    target_models: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.get(url, headers=headers)
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        entry: dict[str, Any] = {
            "http_status": resp.status_code,
            "ok": resp.is_success,
            "elapsed_ms": elapsed_ms,
        }
        if resp.status_code == 200 and "models" in url:
            try:
                body = resp.json()
                data = body.get("data") or body.get("models") or []
                entry["model_count"] = len(data)
                if target_models:
                    ids = {
                        str(item.get("id") or "")
                        for item in data
                        if isinstance(item, dict)
                    }
                    entry["available_target_models"] = [m for m in target_models if m in ids]
            except Exception:
                pass
        elif resp.status_code == 200 and "voices" in url:
            try:
                data = resp.json()
                if isinstance(data, list):
                    entry["voice_count"] = len(data)
                elif isinstance(data, dict):
                    items = data.get("data") or data.get("voices") or []
                    entry["voice_count"] = len(items)
            except Exception:
                pass
        elif resp.status_code in (401, 403):
            entry["category"] = "auth_failed"
            if resp.status_code == 403:
                entry["note"] = "HTTP 403: key may lack required scope/project permission (e.g. models.read), or org/region access is restricted."
        elif resp.status_code == 402:
            entry["category"] = "payment_required"
        elif resp.status_code == 429:
            entry["category"] = "rate_limited"
            entry["retry_after"] = resp.headers.get("retry-after")
        return entry
    except Exception as exc:
        return {
            "ok": False,
            "error_type": type(exc).__name__,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }


async def _probe_twilio(settings: Settings) -> dict[str, Any]:
    sid = (settings.twilio_account_sid or "").strip()
    token = (settings.twilio_auth_token or "").strip()
    if not (sid and token):
        return {"ok": False, "reason": "missing_credentials"}
    auth = (sid, token)
    base = f"https://api.twilio.com/2010-04-01/Accounts/{sid}"
    out: dict[str, Any] = {"ok": True}
    try:
        async with httpx.AsyncClient(timeout=8.0, auth=auth) as client:
            acct_r, bal_r, calls_r, notif_r, msgs_r, tpl_r = await asyncio.gather(
                client.get(f"{base}.json"),
                client.get(f"{base}/Balance.json"),
                client.get(f"{base}/Calls.json", params={"PageSize": 5}),
                client.get(f"{base}/Notifications.json", params={"PageSize": 10}),
                client.get(f"{base}/Messages.json", params={"PageSize": 10}),
                client.get("https://content.twilio.com/v1/Content", params={"PageSize": 20}),
                return_exceptions=True,
            )

        if not isinstance(acct_r, Exception) and acct_r.is_success:
            acct = acct_r.json()
            out["account"] = {
                "status": acct.get("status"),
                "type": acct.get("type"),
                "sid_masked": _mask_sid(acct.get("sid")),
            }
        else:
            out["account"] = {"ok": False, "http_status": getattr(acct_r, "status_code", None)}
            out["ok"] = False

        if not isinstance(bal_r, Exception) and bal_r.is_success:
            bal = bal_r.json()
            out["balance"] = {"balance": bal.get("balance"), "currency": bal.get("currency")}
        else:
            out["balance"] = {"ok": False, "http_status": getattr(bal_r, "status_code", None)}

        if not isinstance(calls_r, Exception) and calls_r.is_success:
            calls = calls_r.json().get("calls") or []
            out["recent_calls"] = [
                {
                    "sid_masked": _mask_sid(c.get("sid")),
                    "direction": c.get("direction"),
                    "status": c.get("status"),
                    "duration_s": c.get("duration"),
                    "to_masked": _mask_tail(c.get("to")),
                    "start_time": c.get("start_time"),
                }
                for c in calls
            ]

        if not isinstance(notif_r, Exception) and notif_r.is_success:
            notifs = notif_r.json().get("notifications") or []
            out["recent_error_notifications"] = [
                {
                    "error_code": n.get("error_code"),
                    "log_level": n.get("log"),
                    "call_sid_masked": _mask_sid(n.get("call_sid")),
                    "date_created": n.get("date_created"),
                }
                for n in notifs
            ]

        if not isinstance(msgs_r, Exception) and msgs_r.is_success:
            msgs = msgs_r.json().get("messages") or []
            out["recent_messages"] = [
                {
                    "sid_masked": _mask_sid(m.get("sid")),
                    "channel": "whatsapp" if str(m.get("from", "")).startswith("whatsapp:") or str(m.get("to", "")).startswith("whatsapp:") else "sms",
                    "direction": m.get("direction"),
                    "status": m.get("status"),
                    "error_code": m.get("error_code"),
                    "to_masked": _mask_tail(str(m.get("to", "")).removeprefix("whatsapp:")),
                    "date_sent": m.get("date_sent"),
                }
                for m in msgs
            ]

        if not isinstance(tpl_r, Exception) and tpl_r.is_success:
            contents = tpl_r.json().get("contents") or []
            out["content_templates"] = [
                {
                    "sid_masked": _mask_sid(t.get("sid")),
                    "friendly_name": t.get("friendly_name"),
                    "language": t.get("language"),
                    "types": sorted((t.get("types") or {}).keys()),
                }
                for t in contents
            ]
        else:
            out["content_templates"] = {"ok": False, "http_status": getattr(tpl_r, "status_code", None)}
    except Exception as exc:
        out = {"ok": False, "error_type": type(exc).__name__}
    return out


async def _probe_sarvam_tts_minimal(settings: Settings) -> dict[str, Any]:
    key = (settings.sarvam_tts_api_key or settings.sarvam_api_key or "").strip()
    if not key:
        return {"ok": False, "reason": "missing_key"}
    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.post(
                "https://api.sarvam.ai/text-to-speech",
                headers={"api-subscription-key": key, "Content-Type": "application/json"},
                json={
                    "text": "Hi",
                    "language_code": "en-IN",
                    "speaker": "kavitha",
                    "model": getattr(settings, "sarvam_tts_model", "bulbul:v3"),
                    "output_audio_codec": "wav",
                },
            )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        entry: dict[str, Any] = {"http_status": resp.status_code, "ok": resp.is_success, "elapsed_ms": elapsed_ms}
        if resp.is_success:
            require_wav(base64.b64decode(resp.json()["audios"][0], validate=True))
        if resp.status_code == 402:
            entry["category"] = "payment_required"
            entry["note"] = "Organization prepaid credit pool exhausted (Settings -> Billing -> Credits Left)."
        elif resp.status_code in (401, 403):
            entry["category"] = "auth_failed"
        elif resp.status_code == 429:
            entry["category"] = "rate_limited"
        return entry
    except Exception as exc:
        return {"ok": False, "error_type": type(exc).__name__, "elapsed_ms": int((time.perf_counter() - t0) * 1000)}


async def _probe_db_and_redis(settings: Settings) -> dict[str, Any]:
    result: dict[str, Any] = {}
    t0 = time.perf_counter()
    try:
        from jkr_db.session import get_database_pool_stats, get_engine
        from sqlalchemy import text

        engine = get_engine()
        async with asyncio.timeout(3.0):
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        result["database"] = {
            "ok": True,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "pool": get_database_pool_stats(),
        }
    except Exception as exc:
        result["database"] = {"ok": False, "error_type": type(exc).__name__}

    t1 = time.perf_counter()
    try:
        from jkr_messaging import get_redis

        pong = await asyncio.wait_for(get_redis().ping(), timeout=2.0)
        result["redis"] = {"ok": bool(pong), "latency_ms": round((time.perf_counter() - t1) * 1000, 2)}
    except Exception as exc:
        result["redis"] = {"ok": False, "error_type": type(exc).__name__}
    return result


def _status_from_probe_and_circuit(
    *,
    configured: bool,
    probe_result: dict[str, Any] | None = None,
    circuit: dict[str, Any] | None = None,
    unsupported_language: bool = False,
) -> str:
    if not configured:
        return "unavailable"
    if probe_result is not None:
        code = probe_result.get("http_status")
        if code == 402:
            return "quota_exhausted"
        if code in (401, 403):
            return "auth_failed"
        if code == 429:
            return "rate_limited"
        if probe_result.get("ok"):
            if unsupported_language:
                return "unsupported_language"
            if circuit and not circuit.get("available", True):
                last_code = circuit.get("last_http_status")
                if last_code == 402:
                    return "quota_exhausted"
                if last_code in (401, 403):
                    return "auth_failed"
                if last_code == 429:
                    return "rate_limited"
            return "healthy"
        if code and code >= 500:
            return "unavailable"
        if probe_result.get("error_type"):
            return "unavailable"
    if circuit and not circuit.get("available", True):
        last_code = circuit.get("last_http_status")
        if last_code == 402:
            return "quota_exhausted"
        if last_code in (401, 403):
            return "auth_failed"
        if last_code == 429:
            return "rate_limited"
        return "unavailable"
    if unsupported_language:
        return "unsupported_language"
    return "not_tested" if configured else "unavailable"


def _build_provider_cards(
    settings: Settings,
    *,
    circuits: dict[str, dict[str, Any]],
    whatsapp: dict[str, Any],
    infra: dict[str, Any] | None,
    probes: dict[str, Any] | None,
    event_loop_lag_ms: float,
    event_loop_max_lag_ms: float,
) -> dict[str, dict[str, Any]]:
    probes = probes or {}
    sarvam_stt_key = bool(settings.sarvam_api_key)
    sarvam_tts_key = bool(settings.sarvam_tts_api_key or settings.sarvam_api_key)
    groq_key = bool(settings.groq_api_key)
    cartesia_key = bool(settings.cartesia_api_key)
    inworld_key = bool(getattr(settings, "inworld_api_key", ""))
    openai_key = bool(settings.openai_api_key)
    twilio_cfg = bool(settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number)

    sarvam_tts_probe = probes.get("sarvam_tts_minimal")
    cartesia_probe = probes.get("cartesia_voices")
    inworld_voices_probe = probes.get("inworld_voices")
    inworld_models_probe = probes.get("inworld_models")
    openai_probe = probes.get("openai_models")
    groq_probe = probes.get("groq_models")
    twilio_probe = probes.get("twilio")


    def _card(
        *,
        name: str,
        category: str,
        configured: bool,
        status: str,
        verified: bool,
        active_model: str | None = None,
        supported_languages: list[str] | None = None,
        auth_status: str | None = None,
        quota_status: str | None = None,
        circuit: dict[str, Any] | None = None,
        last_http_status: int | None = None,
        detail: str | None = None,
        remediation: str | None = None,
    ) -> dict[str, Any]:
        # Catalog/API access is not evidence of inference, playback or quota.
        if status == "healthy" and not verified:
            status = "configured"
        return {
            "name": name,
            "category": category,
            "status": status,
            "configured": configured,
            "verified": verified,
            "active_model": active_model,
            "supported_languages": supported_languages or [],
            "auth_status": auth_status,
            "quota_status": quota_status,
            "circuit_state": (circuit or {}).get("state", "closed"),
            "cooldown_seconds": (circuit or {}).get("cooldown_seconds", 0),
            "last_success_at": _iso_ts((circuit or {}).get("last_success_at")),
            "last_failure_at": _iso_ts((circuit or {}).get("last_failure_at")),
            "last_http_status": last_http_status if last_http_status is not None else (circuit or {}).get("last_http_status"),
            "detail": detail,
            "remediation": remediation,
        }

    sarvam_tts_status = _status_from_probe_and_circuit(
        configured=sarvam_tts_key,
        probe_result=sarvam_tts_probe,
        circuit=circuits.get("sarvam_tts"),
    )
    cartesia_status = _status_from_probe_and_circuit(
        configured=cartesia_key,
        probe_result=cartesia_probe,
        circuit=circuits.get("cartesia_tts"),
    )
    inworld_tts_status = _status_from_probe_and_circuit(
        configured=inworld_key,
        probe_result=inworld_voices_probe,
        circuit=circuits.get("inworld_tts"),
    )
    inworld_stt_cfg = inworld_key and bool(getattr(settings, "inworld_stt_enabled", False))
    inworld_llm_cfg = inworld_key and bool(getattr(settings, "inworld_llm_enabled", False))
    openai_status = _status_from_probe_and_circuit(
        configured=openai_key,
        probe_result=openai_probe,
        circuit=circuits.get("openai_tts"),
    )
    groq_stt_cfg = groq_key and bool(settings.groq_stt_fallback_enabled)
    groq_llm_cfg = groq_key and bool(getattr(settings, "groq_streaming_llm_enabled", False))

    twilio_status = "unavailable" if not twilio_cfg else (
        "not_tested" if not twilio_probe else ("healthy" if twilio_probe.get("ok") else "auth_failed")
    )
    wa_messages = [
        m for m in ((twilio_probe or {}).get("recent_messages") or []) if m.get("channel") == "whatsapp"
    ]
    wa_has_63007 = any(str(m.get("error_code")) == "63007" for m in wa_messages)
    wa_status = "configured" if whatsapp["ready"] else "unavailable"
    wa_remediation = None
    if wa_has_63007 or not whatsapp["ready"]:
        wa_remediation = (
            "Error 63007 means the From number is not registered as a WhatsApp sender. "
            "Configure TWILIO_WHATSAPP_FROM (sandbox whatsapp:+14155238886 or approved sender), "
            "create & approve Content Templates in Twilio (currently empty if []), set HX SIDs on Render, "
            "and enable APPOINTMENT_WHATSAPP_ENABLED=true."
        )

    db_info = (infra or {}).get("database")
    redis_info = (infra or {}).get("redis")

    openai_remediation = None
    if openai_probe and openai_probe.get("http_status") == 403:
        openai_remediation = (
            "OpenAI returned HTTP 403 (different from invalid key 401): this project API key is restricted "
            "(missing models.read scope or blocked org/region/project policy). Update key permissions in "
            "OpenAI Platform or route LLM through Groq/Inworld."
        )
    elif openai_probe and openai_probe.get("http_status") == 429:
        openai_remediation = "OpenAI quota or rate limit reached (HTTP 429). Check billing/tier limits."

    return {
        "sarvam_stt": _card(
            name="Sarvam STT (Primary)",
            category="stt",
            configured=sarvam_stt_key,
            status="not_tested" if sarvam_stt_key else "unavailable",
            verified=False,
            active_model=getattr(settings, "sarvam_stt_model", "saaras:v4"),
            supported_languages=["te-IN", "hi-IN", "en-IN", "te-en", "hi-en"],
            auth_status="key_present" if sarvam_stt_key else "missing",
            quota_status="no_public_balance_api",
            detail="Primary streaming & batch Indian-language STT (codemix).",
            remediation="Verify balance under Sarvam Dashboard -> Settings -> Billing." if sarvam_stt_key else "Set SARVAM_API_KEY in Render.",
        ),
        "sarvam_tts": _card(
            name="Sarvam TTS (Primary)",
            category="tts",
            configured=sarvam_tts_key,
            status=sarvam_tts_status,
            verified=bool(sarvam_tts_probe and sarvam_tts_probe.get("ok")),
            active_model=getattr(settings, "sarvam_tts_model", "bulbul:v3"),
            supported_languages=["te-IN", "hi-IN", "en-IN", "te-en", "hi-en"],
            auth_status="valid" if (sarvam_tts_probe and sarvam_tts_probe.get("ok")) else ("failed" if sarvam_tts_status == "auth_failed" else ("key_present" if sarvam_tts_key else "missing")),
            quota_status="exhausted" if sarvam_tts_status == "quota_exhausted" else "no_public_balance_api",
            circuit=circuits.get("sarvam_tts"),
            last_http_status=(sarvam_tts_probe or {}).get("http_status"),
            detail="Primary voice synthesis route. Use opt-in 2-char check to confirm live credit status.",
            remediation="Top up Sarvam credits under Settings -> Billing -> Credits Left." if sarvam_tts_status == "quota_exhausted" else None,
        ),
        "groq_stt": _card(
            name="Groq Whisper STT",
            category="stt",
            configured=groq_stt_cfg,
            status=_status_from_probe_and_circuit(configured=groq_stt_cfg, probe_result=groq_probe),
            verified=False,
            active_model=settings.groq_stt_model,
            supported_languages=["te-IN", "hi-IN", "en-IN"],
            auth_status="valid" if (groq_probe and groq_probe.get("ok")) else ("key_present" if groq_key else "missing"),
            quota_status="unknown",
            last_http_status=(groq_probe or {}).get("http_status"),
            detail="Transcription-only fallback STT (99+ languages including Telugu & Hindi).",
            remediation="Add GROQ_API_KEY and set GROQ_STT_FALLBACK_ENABLED=true on Render." if not groq_stt_cfg else None,
        ),
        "groq_llm": _card(
            name="Groq LLM",
            category="llm",
            configured=groq_llm_cfg,
            status=_status_from_probe_and_circuit(configured=groq_llm_cfg, probe_result=groq_probe),
            verified=False,
            active_model=getattr(settings, "groq_llm_model", "openai/gpt-oss-20b"),
            supported_languages=["te-IN", "hi-IN", "en-IN", "te-en", "hi-en"],
            auth_status="valid" if (groq_probe and groq_probe.get("ok")) else ("key_present" if groq_key else "missing"),
            quota_status="unknown",
            last_http_status=(groq_probe or {}).get("http_status"),
            detail=f"Primary low-latency LLM candidate (fallback: {getattr(settings, 'groq_fallback_llm_model', 'openai/gpt-oss-120b')}); reasoning suppressed.",
            remediation="Add GROQ_API_KEY and set GROQ_STREAMING_LLM_ENABLED=true on Render." if not groq_llm_cfg else None,
        ),
        "cartesia_tts": _card(
            name="Cartesia TTS",
            category="tts",
            configured=cartesia_key,
            status=cartesia_status,
            verified=False,
            active_model=getattr(settings, "cartesia_model", "sonic-3.6"),
            supported_languages=["te-IN", "hi-IN", "en-IN"],
            auth_status="valid" if (cartesia_probe and cartesia_probe.get("ok")) else ("key_present" if cartesia_key else "missing"),
            quota_status="exhausted" if cartesia_status == "quota_exhausted" else "admin_key_required_for_balance",
            circuit=circuits.get("cartesia_tts"),
            last_http_status=(cartesia_probe or {}).get("http_status"),
            detail="Secondary streaming TTS (native 8 kHz mu-law). GET /voices verifies auth only, not TTS credits.",
            remediation="Check Cartesia billing credits if synthesis returns HTTP 402." if cartesia_status == "quota_exhausted" else None,
        ),
        "inworld_stt": _card(
            name="Inworld STT",
            category="stt",
            configured=inworld_stt_cfg,
            status="unsupported_language" if inworld_stt_cfg else "unavailable",
            verified=False,
            active_model=getattr(settings, "inworld_stt_model", "inworld/inworld-stt-1.5"),
            supported_languages=["hi-IN", "en-IN"],
            auth_status="key_present" if inworld_key else "missing",
            quota_status="unknown",
            detail="Telugu (te-IN) is NOT confirmed in Inworld's 30-language STT matrix and is blocked in routing.",
            remediation="Use Sarvam or Groq Whisper for Telugu. Set INWORLD_API_KEY + INWORLD_STT_ENABLED=true only for Hindi/English fallback." if not inworld_stt_cfg else "Telugu calls automatically skip Inworld STT.",
        ),
        "inworld_llm": _card(
            name="Inworld LLM Router",
            category="llm",
            configured=inworld_llm_cfg,
            status=_status_from_probe_and_circuit(configured=inworld_llm_cfg, probe_result=inworld_models_probe or inworld_voices_probe),
            verified=False,
            active_model=getattr(settings, "inworld_llm_model", "inworld/models/gemma-4-26b-a4b-it"),
            supported_languages=["te-IN", "hi-IN", "en-IN"],
            auth_status="valid" if (inworld_models_probe and inworld_models_probe.get("ok")) else ("key_present" if inworld_key else "missing"),
            quota_status="unknown",
            last_http_status=(inworld_models_probe or {}).get("http_status"),
            detail="OpenAI-compatible LLM endpoint using Basic auth with Standard API key.",
            remediation="Set INWORLD_API_KEY and INWORLD_LLM_ENABLED=true on Render." if not inworld_llm_cfg else None,
        ),
        "inworld_tts": _card(
            name="Inworld TTS",
            category="tts",
            configured=inworld_key,
            status=inworld_tts_status,
            verified=False,
            active_model=getattr(settings, "inworld_tts_model", "inworld-tts-2-flash"),
            supported_languages=["te-IN", "hi-IN", "en-IN"],
            auth_status="valid" if (inworld_voices_probe and inworld_voices_probe.get("ok")) else ("key_present" if inworld_key else "missing"),
            quota_status="exhausted" if inworld_tts_status == "quota_exhausted" else "unknown",
            circuit=circuits.get("inworld_tts"),
            last_http_status=(inworld_voices_probe or {}).get("http_status"),
            detail="Streaming TTS-2 Flash fallback supporting native 8 kHz MULAW & Basic auth.",
            remediation="Set INWORLD_API_KEY in Render Environment Variables to enable." if not inworld_key else None,
        ),
        "openai": _card(
            name="OpenAI",
            category="multi",
            configured=openai_key,
            status=openai_status,
            verified=False,
            active_model="gpt-4o-mini / whisper-1 / tts-1-hd",
            supported_languages=["hi-IN", "en-IN"],
            auth_status="valid" if (openai_probe and openai_probe.get("ok")) else ("failed" if openai_status == "auth_failed" else ("key_present" if openai_key else "missing")),
            quota_status="rate_limited" if openai_status == "rate_limited" else "unknown",
            circuit=circuits.get("openai_tts"),
            last_http_status=(openai_probe or {}).get("http_status"),
            detail=(openai_probe or {}).get("note") or "Fallback LLM, Whisper STT and TTS-1-HD. No Telugu TTS routing.",
            remediation=openai_remediation,
        ),
        "twilio_voice": _card(
            name="Twilio Voice",
            category="telephony",
            configured=twilio_cfg,
            status=twilio_status,
            verified=False,
            active_model=settings.twilio_voice_transport,
            supported_languages=["te-IN", "hi-IN", "en-IN"],
            auth_status="valid" if (twilio_probe and twilio_probe.get("ok")) else ("key_present" if twilio_cfg else "missing"),
            quota_status=(
                f"{twilio_probe['balance']['balance']} {twilio_probe['balance'].get('currency', '')}".strip()
                if twilio_probe and isinstance(twilio_probe.get("balance"), dict) and twilio_probe["balance"].get("balance") is not None
                else "unknown"
            ),
            detail=f"ENABLE_LIVE_CALLS={settings.enable_live_calls}; {len(settings.authorized_test_numbers_list)} authorized destinations.",
            remediation="Keep ENABLE_LIVE_CALLS=false until at least one TTS provider is verified healthy." if not settings.enable_live_calls else None,
        ),
        "whatsapp": _card(
            name="WhatsApp Notifications",
            category="messaging",
            configured=whatsapp["enabled"] and whatsapp["sender_configured"],
            status=wa_status,
            verified=False,
            active_model="twilio_sandbox" if whatsapp["is_twilio_sandbox"] else whatsapp["provider"],
            supported_languages=["en", "te", "hi"],
            auth_status="configured" if whatsapp["sender_configured"] else "missing_sender",
            quota_status=f"{len(whatsapp['blockers'])} blocker(s)",
            detail=(
                "Historical WhatsApp sends returned Twilio error 63007."
                if wa_has_63007
                else "; ".join(whatsapp["blockers"]) or "Ready for sandbox/approved template dispatch."
            ),
            remediation=wa_remediation,
        ),
        "postgresql": _card(
            name="PostgreSQL",
            category="infra",
            configured=bool(settings.database_url),
            status="not_tested" if db_info is None else ("healthy" if db_info.get("ok") else "unavailable"),
            verified=bool(db_info and db_info.get("ok")),
            detail=f"Latency: {db_info['latency_ms']} ms" if db_info and db_info.get("latency_ms") is not None else None,
            remediation="Check DATABASE_URL and Neon connectivity." if db_info and not db_info.get("ok") else None,
        ),
        "redis": _card(
            name="Redis",
            category="infra",
            configured=bool(settings.redis_url),
            status="not_tested" if redis_info is None else ("healthy" if redis_info.get("ok") else "unavailable"),
            verified=bool(redis_info and redis_info.get("ok")),
            detail=f"Latency: {redis_info['latency_ms']} ms" if redis_info and redis_info.get("latency_ms") is not None else None,
            remediation="Check REDIS_URL connectivity from Render." if redis_info and not redis_info.get("ok") else None,
        ),
        "render_runtime": _card(
            name="Render Runtime",
            category="infra",
            configured=True,
            status="healthy" if event_loop_lag_ms < 250 else "unavailable",
            verified=True,
            active_model=_env_var("RENDER_GIT_COMMIT")[:8] or "local",
            detail=f"Loop lag: {event_loop_lag_ms:.1f} ms (peak {event_loop_max_lag_ms:.0f} ms); auto_start_voice_worker={settings.auto_start_voice_worker}",
            remediation="Render free-tier cold starts can spike peak lag. Keep AUTO_START_VOICE_WORKER=false." if event_loop_max_lag_ms > 1000 else None,
        ),
    }


async def run_provider_diagnostics(
    settings: Settings,
    *,
    probe: bool = False,
    probe_sarvam_tts: bool = False,
) -> dict[str, Any]:
    """Return a strictly redacted snapshot of runtime config, circuits, DB/Redis, WhatsApp, and optional probes."""
    from app.modules.live_call.transport.event_loop_lag import event_loop_lag_monitor

    lang_readiness = {
        lang: {
            "ready": r.ready,
            "stt_routes": list(r.stt_routes),
            "tts_routes": list(r.tts_routes),
            "speech_blockers": list(r.speech_blockers),
            "call_blockers": list(r.call_blockers),
            "warnings": list(r.warnings),
        }
        for lang, r in ((c, assess_voice_readiness(settings, c)) for c in ("te-IN", "hi-IN", "en-IN"))
    }
    circuits = tts_circuit_status()
    whatsapp = _whatsapp_config(settings)
    cur_lag = event_loop_lag_monitor.current_lag_ms
    max_lag = event_loop_lag_monitor.max_lag_ms
    routing = {
        "stt_order": list(ordered_stt_providers(settings)),
        "tts_order": list(ordered_tts_providers(settings)),
        "llm_order": list(ordered_llm_providers(settings)),
    }

    report: dict[str, Any] = {
        "env": settings.app_env,
        "git_commit": _env_var("RENDER_GIT_COMMIT") or None,
        "probe_executed": probe,
        "probe_sarvam_tts_executed": probe_sarvam_tts,
        "runtime": {
            "enable_live_calls": settings.enable_live_calls,
            "testlab_verified_numbers_enabled": settings.testlab_verified_numbers_enabled,
            "authorized_test_numbers_count": len(settings.authorized_test_numbers_list),
            "authorized_test_numbers_valid": settings.authorized_test_numbers_valid,
            "voice_transport": settings.twilio_voice_transport,
            "configured_tts_provider": select_tts_provider(settings),
            "effective_stt_mode": settings.effective_stt_mode,
            "effective_tts_mode": settings.effective_tts_mode,
            "effective_turn_detection_mode": settings.effective_turn_detection_mode,
            "effective_barge_in_enabled": settings.effective_barge_in_enabled,
            "conversation_engine_mode": settings.conversation_engine_mode,
            "llm_response_mode": settings.llm_response_mode,
            "stt_stream_failure_policy": settings.stt_stream_failure_policy,
            "tts_stream_failure_policy": settings.tts_stream_failure_policy,
            "greeting_cache_enabled": settings.voice_greeting_cache_enabled,
            "short_turns_enabled": settings.voice_short_turns_enabled,
            "sarvam_realtime_v4_enabled": settings.sarvam_realtime_v4_enabled,
            "twilio_say_fallback_enabled": settings.twilio_say_fallback_enabled,
            "auto_start_voice_worker": settings.auto_start_voice_worker,
            "webhook_base": _safe_url_summary(settings.effective_public_webhook_base_url),
            "event_loop_lag_ms": cur_lag,
            "event_loop_max_lag_ms": max_lag,
        },
        "credentials_present": {
            "sarvam_api_key": bool(settings.sarvam_api_key),
            "sarvam_tts_api_key": bool(settings.sarvam_tts_api_key),
            "cartesia_api_key": bool(settings.cartesia_api_key),
            "inworld_api_key": bool(getattr(settings, "inworld_api_key", "")),
            "openai_api_key": bool(settings.openai_api_key),
            "groq_api_key": bool(settings.groq_api_key),
            "twilio_account_sid": bool(settings.twilio_account_sid),
            "twilio_auth_token": bool(settings.twilio_auth_token),
            "twilio_from_number": bool(settings.twilio_from_number),
            "twilio_from_number_masked": _mask_tail(settings.twilio_from_number),
            "s3_endpoint_configured": bool(_env_var("S3_ENDPOINT_URL")),
            "firebase_project_id": settings.firebase_project_id or None,
        },
        "routing": routing,
        "tts_circuits": circuits,
        "voice_readiness": lang_readiness,
        "whatsapp": whatsapp,
        "free_tier_tts_alternatives": [
            {"provider": "Google Cloud TTS (Standard/WaveNet)", "free_monthly": "4,000,000 chars/mo (billing account required)", "languages": ["te-IN", "hi-IN", "en-IN"]},
            {"provider": "Azure AI Speech F0", "free_monthly": "500,000 chars/mo neural", "languages": ["te-IN", "hi-IN", "en-IN"]},
            {"provider": "Twilio <Say> Standard (opt-in emergency)", "cost": "$0.0008 / 100 chars on existing Twilio balance", "voices": {"te-IN": "Google.te-IN-Standard-B", "hi-IN": "Polly.Aditi", "en-IN": "Polly.Aditi"}},
        ],
    }

    infra: dict[str, Any] | None = None
    probes: dict[str, Any] | None = None

    if probe:
        infra, twilio_res = await asyncio.gather(
            _probe_db_and_redis(settings),
            _probe_twilio(settings),
        )
        report["infra"] = infra
        probes = {"twilio": twilio_res}

        non_billable = {}
        if settings.cartesia_api_key:
            non_billable["cartesia_voices"] = _probe_http_get(
                "https://api.cartesia.ai/voices",
                {"X-API-Key": settings.cartesia_api_key, "Cartesia-Version": "2024-11-13"},
            )
        inworld_key = (getattr(settings, "inworld_api_key", "") or "").strip()
        if inworld_key:
            basic_hdr = {"Authorization": basic_auth_header(inworld_key)}
            non_billable["inworld_voices"] = _probe_http_get("https://api.inworld.ai/tts/v1/voices", basic_hdr)
            non_billable["inworld_models"] = _probe_http_get("https://api.inworld.ai/v1/models", basic_hdr)
        if settings.openai_api_key:
            non_billable["openai_models"] = _probe_http_get(
                "https://api.openai.com/v1/models",
                {"Authorization": f"Bearer {settings.openai_api_key}"},
            )
        if settings.groq_api_key:
            non_billable["groq_models"] = _probe_http_get(
                "https://api.groq.com/openai/v1/models",
                {"Authorization": f"Bearer {settings.groq_api_key}"},
                target_models=_GROQ_TARGET_MODELS,
            )
        if non_billable:
            keys = list(non_billable.keys())
            vals = await asyncio.gather(*non_billable.values())
            for k, v in zip(keys, vals):
                probes[k] = v

        probes["sarvam_balance_api"] = {
            "available": False,
            "note": "Sarvam does not expose a public self-service credit balance endpoint. Check Settings -> Billing or run with --probe-sarvam-tts.",
        }
        if probe_sarvam_tts:
            probes["sarvam_tts_minimal"] = await _probe_sarvam_tts_minimal(settings)
        report["probes"] = probes

    report["providers"] = _build_provider_cards(
        settings,
        circuits=circuits,
        whatsapp=whatsapp,
        infra=infra,
        probes=probes,
        event_loop_lag_ms=cur_lag,
        event_loop_max_lag_ms=max_lag,
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secret-safe JKR Calling provider readiness diagnostic.")
    parser.add_argument("--probe", action="store_true", help="Run non-billable read-only API probes (Twilio/Cartesia/Inworld/OpenAI/Groq/DB/Redis).")
    parser.add_argument("--probe-sarvam-tts", action="store_true", help="Send one minimal 2-char Sarvam TTS check ('Hi'). May consume minimal credits.")
    args = parser.parse_args(argv)
    report = asyncio.run(run_provider_diagnostics(get_settings(), probe=args.probe, probe_sarvam_tts=args.probe_sarvam_tts))
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
