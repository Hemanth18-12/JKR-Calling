"""Signed asynchronous recording turn dispatch.

Twilio voice requests have a hard 15-second response limit, while a turn may
need recording publication, STT, tool/LLM and TTS requests. A short fast path
returns immediate TwiML; slower turns return Pause + signed Redirect. Redis
stores one pending/result record per RecordingSid, not raw captured audio.
A bounded deadline fails closed rather than repeatedly spending provider
credits or holding the call indefinitely. No live call is placed here.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from typing import Any, Callable, Coroutine
from xml.sax.saxutils import escape

from fastapi import HTTPException

from app.config import Settings
from app.live_providers.twilio_telephony import validate_twilio_signature
from app.modules.live_call import service

logger = logging.getLogger(__name__)

FAST_RESPONSE_SECONDS = 2.0
TURN_DEADLINE_SECONDS = 28.0
RESULT_TTL_SECONDS = 120
_pending_tasks: set[asyncio.Task] = set()


def _job_key(token: str, turn_id: str) -> str:
    return f"jkr:record_turn:{token}:{turn_id}"


def _reply_url(settings: Settings, token: str, turn_id: str) -> str:
    base = settings.effective_public_webhook_base_url.rstrip("/")
    return f"{base}/api/v1/live-call/webhooks/twilio/reply/{token}/{turn_id}"


def _turn_id(form: dict[str, str], state: dict, *, grace: bool) -> str:
    # Recording IDs are unique and stable across Twilio webhook retries.
    # If Twilio reports no recording at all, use the current turn counter to
    # distinguish subsequent empty attempts from the first missing input.
    identity = form.get("RecordingSid") or form.get("RecordingUrl") or f"empty-{state.get('next_sequence_index', 0)}"
    return hashlib.sha256(f"{'grace' if grace else 'record'}:{identity}".encode()).hexdigest()


def _pending_response(settings: Settings, token: str, turn_id: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?><Response>'
        '<Pause length="1"/><Redirect method="POST">'
        f'{escape(_reply_url(settings, token, turn_id))}</Redirect></Response>'
    )


def _failure_response() -> str:
    # No extra paid synthesis request on a failing path.
    return service._twiml_speak_and_hangup("say", "Sorry, there was a technical issue. Thank you, goodbye.")


async def _flag_failure(redis: Any, token: str) -> None:
    key = service._redis_key(token)
    raw = await redis.get(key)
    if raw is None or await redis.get(service._ended_redis_key(token)) is not None:
        return
    state = json.loads(raw)
    state["audio_failure_seen"] = True
    state["deferred_processing_failed"] = True
    # xx prevents recreating a session deleted by the status callback.
    await redis.set(key, json.dumps(state), xx=True, ex=service.REDIS_TTL_SECONDS)


async def _run_turn(
    handler: Callable[..., Coroutine[Any, Any, str]], *, token: str,
    turn_id: str, form: dict[str, str], signature: str, settings: Settings, redis: Any,
) -> str:
    key = _job_key(token, turn_id)
    try:
        async with asyncio.timeout(TURN_DEADLINE_SECONDS):
            twiml = await handler(token=token, form=form, signature=signature, settings=settings, redis=redis)
    except Exception as exc:
        logger.warning("Recording turn processing failed (%s)", type(exc).__name__)
        try:
            await _flag_failure(redis, token)
        except Exception as flag_exc:
            logger.warning("Could not mark recording turn failure (%s)", type(flag_exc).__name__)
        twiml = _failure_response()
    try:
        await redis.set(key, json.dumps({"twiml": twiml}), ex=RESULT_TTL_SECONDS)
    except Exception as exc:
        logger.warning("Could not publish recording turn response (%s)", type(exc).__name__)
    return twiml


def _verify(*, settings: Settings, url: str, form: dict[str, str], signature: str | None) -> None:
    if not signature or not validate_twilio_signature(
        auth_token=settings.twilio_auth_token, url=url, params=form, signature=signature,
    ):
        raise HTTPException(status_code=403, detail="Invalid Twilio signature")


async def dispatch_recording_turn(
    *, token: str, form: dict[str, str], signature: str | None,
    settings: Settings, redis: Any, grace: bool = False,
) -> str:
    _, _, recording_url, grace_url = service._webhook_urls(settings, token)
    _verify(settings=settings, url=grace_url if grace else recording_url, form=form, signature=signature)
    raw = await redis.get(service._redis_key(token))
    if raw is None or form.get("Digits") == "hangup" or await redis.get(service._ended_redis_key(token)) is not None:
        return service._twiml_hangup_only()
    state = json.loads(raw)
    turn_id = _turn_id(form, state, grace=grace)
    key = _job_key(token, turn_id)
    acquired = await redis.set(
        key, json.dumps({"deadline": time.time() + TURN_DEADLINE_SECONDS + 2}),
        nx=True, ex=RESULT_TTL_SECONDS,
    )
    if not acquired:
        return await _poll(token=token, turn_id=turn_id, settings=settings, redis=redis)

    handler = service.handle_closing_grace_webhook if grace else service.handle_recording_webhook
    task = asyncio.create_task(
        _run_turn(handler, token=token, turn_id=turn_id, form=form, signature=signature,
                  settings=settings, redis=redis),
    )
    # asyncio only weakly references tasks; keep a strong reference until done.
    _pending_tasks.add(task)
    task.add_done_callback(_pending_tasks.discard)
    done, _ = await asyncio.wait({task}, timeout=FAST_RESPONSE_SECONDS)
    if done:
        return task.result()
    return _pending_response(settings, token, turn_id)


async def _poll(*, token: str, turn_id: str, settings: Settings, redis: Any) -> str:
    if await redis.get(service._ended_redis_key(token)) is not None:
        return service._twiml_hangup_only()
    raw = await redis.get(_job_key(token, turn_id))
    if raw is None:
        return service._twiml_hangup_only()
    job = json.loads(raw)
    # Normal finalization deletes the call-state key before the closing TwiML
    # is retrieved; a ready response remains accessible to the signed callback.
    if "twiml" in job:
        return job["twiml"]
    if await service._call_has_ended(redis, token):
        return service._twiml_hangup_only()
    if time.time() >= job.get("deadline", 0):
        await _flag_failure(redis, token)
        return _failure_response()
    return _pending_response(settings, token, turn_id)


async def poll_recording_turn(
    *, token: str, turn_id: str, form: dict[str, str], signature: str | None,
    settings: Settings, redis: Any,
) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", turn_id):
        raise HTTPException(status_code=404, detail="Recording turn not found")
    _verify(settings=settings, url=_reply_url(settings, token, turn_id), form=form, signature=signature)
    return await _poll(token=token, turn_id=turn_id, settings=settings, redis=redis)
