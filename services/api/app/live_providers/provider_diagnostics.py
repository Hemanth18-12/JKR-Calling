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
import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.config import Settings, get_settings
from app.live_providers._speech_common import select_tts_provider
from app.live_providers.readiness import assess_voice_readiness
from app.live_providers.tts_recovery import tts_circuit_status

_HX_RE = re.compile(r"^HX[0-9a-fA-F]{32}$")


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
    import os
    return (os.getenv(name) or "").strip()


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
    is_sandbox = clean_from == "+14155238886"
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
    if settings.whatsapp_provider == "twilio":
        if not wa_from:
            blockers.append("TWILIO_WHATSAPP_FROM is empty")
        if not any(t["valid_hx_format"] for t in appt_templates.values()):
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


async def _probe_http_get(url: str, headers: dict[str, str], *, timeout: float = 6.0) -> dict[str, Any]:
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
                data = resp.json().get("data") or []
                entry["model_count"] = len(data)
            except Exception:
                pass
        elif resp.status_code == 200 and "voices" in url:
            try:
                data = resp.json()
                entry["voice_count"] = len(data) if isinstance(data, list) else len(data.get("data") or [])
            except Exception:
                pass
        elif resp.status_code in (401, 403):
            entry["category"] = "auth_failed"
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
                json={"text": "Hi", "language_code": "en-IN", "speaker": "kavitha", "model": "bulbul:v3", "output_audio_codec": "wav"},
            )
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        entry: dict[str, Any] = {"http_status": resp.status_code, "ok": resp.is_success, "elapsed_ms": elapsed_ms}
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
            "event_loop_lag_ms": event_loop_lag_monitor.current_lag_ms,
            "event_loop_max_lag_ms": event_loop_lag_monitor.max_lag_ms,
        },
        "credentials_present": {
            "sarvam_api_key": bool(settings.sarvam_api_key),
            "sarvam_tts_api_key": bool(settings.sarvam_tts_api_key),
            "cartesia_api_key": bool(settings.cartesia_api_key),
            "openai_api_key": bool(settings.openai_api_key),
            "groq_api_key": bool(settings.groq_api_key),
            "twilio_account_sid": bool(settings.twilio_account_sid),
            "twilio_auth_token": bool(settings.twilio_auth_token),
            "twilio_from_number": bool(settings.twilio_from_number),
            "twilio_from_number_masked": _mask_tail(settings.twilio_from_number),
            "s3_endpoint_configured": bool(_env_var("S3_ENDPOINT_URL")),
            "firebase_project_id": settings.firebase_project_id or None,
        },
        "tts_circuits": tts_circuit_status(),
        "voice_readiness": lang_readiness,
        "whatsapp": _whatsapp_config(settings),
        "free_tier_tts_alternatives": [
            {"provider": "Google Cloud TTS (Standard/WaveNet)", "free_monthly": "4,000,000 chars/mo (billing account required)", "languages": ["te-IN", "hi-IN", "en-IN"]},
            {"provider": "Azure AI Speech F0", "free_monthly": "500,000 chars/mo neural", "languages": ["te-IN", "hi-IN", "en-IN"]},
            {"provider": "Twilio <Say> Standard (opt-in emergency)", "cost": "$0.0008 / 100 chars on existing Twilio balance", "voices": {"te-IN": "Google.te-IN-Standard-B", "hi-IN": "Polly.Aditi", "en-IN": "Polly.Aditi"}},
        ],
    }

    if probe:
        infra, twilio_res = await asyncio.gather(
            _probe_db_and_redis(settings),
            _probe_twilio(settings),
        )
        report["infra"] = infra
        probes: dict[str, Any] = {"twilio": twilio_res}

        non_billable = {}
        if settings.cartesia_api_key:
            non_billable["cartesia_voices"] = _probe_http_get(
                "https://api.cartesia.ai/voices",
                {"X-API-Key": settings.cartesia_api_key, "Cartesia-Version": "2024-11-13"},
            )
        if settings.openai_api_key:
            non_billable["openai_models"] = _probe_http_get(
                "https://api.openai.com/v1/models",
                {"Authorization": f"Bearer {settings.openai_api_key}"},
            )
        if settings.groq_api_key:
            non_billable["groq_models"] = _probe_http_get(
                "https://api.groq.com/openai/v1/models",
                {"Authorization": f"Bearer {settings.groq_api_key}"},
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

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Secret-safe JKR Calling provider readiness diagnostic.")
    parser.add_argument("--probe", action="store_true", help="Run non-billable read-only API probes (Twilio/Cartesia/OpenAI/Groq/DB/Redis).")
    parser.add_argument("--probe-sarvam-tts", action="store_true", help="Send one minimal 2-char Sarvam TTS check ('Hi'). May consume minimal credits.")
    args = parser.parse_args(argv)
    report = asyncio.run(run_provider_diagnostics(get_settings(), probe=args.probe, probe_sarvam_tts=args.probe_sarvam_tts))
    print(json.dumps(report, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
