"""Service logic for the live real-call test path.

Conversation intelligence (field extraction, RAG, next-action planning,
response generation) now comes from jkr_conversation — the exact same shared
engine services/voice-worker/app/conversation_engine.py uses for Test Lab
calls. This module's own job is transport: driving Twilio's webhook loop,
Sarvam TTS/STT, and persisting turns into the same call_sessions/call_turns
tables everything else uses, so a real call shows up in the normal Calls
UI/analytics exactly like a mock one — just with is_mock=False. It keeps a
minimal Redis-backed cache (recent turns, cached policy) for the duration of
one call since each webhook is a fresh, stateless HTTP request; the durable
conversation state (known_fields, objective_status, etc.) lives on
CallSession.state, same as every other call.

Speaking uses Sarvam TTS (real Telugu/Hindi/English pronunciation), played
via TwiML <Play> of a briefly-cached audio URL; listening uses Twilio's
<Record> to capture raw audio, transcribed by Sarvam STT — Twilio's own
<Say>/<Gather> only support English and were replaced for exactly that
reason (see docs.sarvam.ai). This is still a synchronous, one-request-per-
turn webhook loop, not the real-time streaming MediaRuntime/TurnManager
pipeline used elsewhere — no barge-in, no duplex audio. If Sarvam TTS
synthesis fails for any reason, this falls back to Twilio's <Say> in English
rather than dropping the call, since a live phone call must always end
gracefully.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import time
import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any

logger = logging.getLogger(__name__)

from fastapi import HTTPException, status
from jkr_conversation.engine import process_turn
from jkr_conversation.schemas import ConversationPolicySnapshot, ConversationTurnResult
from jkr_conversation.state import classify_provisional_outcome, new_conversation_state
from jkr_db.enums import ProviderName
from jkr_db.models.agents import Agent, AgentVersion, ConversationPolicy, VoicePersona
from jkr_db.models.billing import UsageEvent
from jkr_db.models.calls import (
    CallEvent,
    CallLatencyMetric,
    CallOutcome,
    CallParticipant,
    CallSession,
    CallSummary,
    CallTranscript,
    CallTurn,
)
from jkr_db.models.contacts import Contact
from jkr_db.models.tenancy import Workspace
from jkr_db.appointment_slots import slot_available as _slot_available
from jkr_db.session import workspace_scoped_session
from jkr_db.tools_engine import REAL_SIDE_EFFECT_TOOLS, ToolNotDefinedError, ToolNotEnabledError, execute_tool
from jkr_messaging import enqueue
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.live_providers._speech_common import select_tts_provider
from app.live_providers.readiness import assess_voice_readiness
from app.live_providers.cartesia_tts import CartesiaTTS
from app.live_providers.sarvam_stt import SarvamSTT
from app.live_providers.sarvam_tts import SarvamTTS
from app.live_providers.twilio_telephony import NotConfiguredError as TelephonyNotConfiguredError
from app.live_providers.twilio_telephony import (
    TwilioClient,
    fetch_recording,
    validate_twilio_signature,
)

# Real ending is the shared engine's planner reaching a terminal state
# (ConversationPolicy.max_turns/max_call_duration_seconds are the safety-net
# ceiling, enforced inside process_turn) — no local turn cap needed here
# anymore. agent_turns below is kept only as an observability counter.
REDIS_KEY_PREFIX = "jkr:live_call:"
REDIS_TTL_SECONDS = 1800
AUDIO_KEY_PREFIX = "jkr:live_call_audio:"
AUDIO_TTL_SECONDS = 300  # only needs to survive until Twilio's <Play> fetches it, once
FALLBACK_LANGUAGE = "en-IN"  # only used if Sarvam TTS errors and we fall back to Twilio's <Say>

# <Record>'s "timeout" is seconds of trailing silence Twilio waits before it
# ends the recording and POSTs it to us. Real conversational voice AI
# systems benchmark much lower than Twilio's 5s default (LiveKit VAD
# 0.25-0.55s, OpenAI Realtime 500ms, Deepgram ~1s, Vapi 0.1-1.5s) — but
# those are all real VAD, which separately tracks "waiting for speech to
# start" vs. "silence after speech ended." <Record> has only ONE timer for
# both. Confirmed by a real call: a customer who paused to think before
# answering an open-ended question ("describe your issue") had their
# recording end in total silence at timeout=2s — before they'd said a
# word — and the call was abandoned as a false "lost your response."
# Tuned up to prioritize never losing a genuine reply over shaving off
# dead-air; a dropped call is a far worse outcome than an extra second of
# gap. This whole class of bug goes away once real streaming VAD (which
# can tell "still thinking" apart from "done talking") replaces <Record> —
# see docs/REALTIME_VOICE_MIGRATION_AUDIT.md.
RECORD_SILENCE_TIMEOUT_SECONDS = 4


def _sarvam_language_code(primary_language: str | None) -> str:
    """Maps this codebase's agent.primary_language values (e.g. "te-IN",
    "te-en-IN", "hi-IN") onto one of Sarvam's supported single BCP-47 codes —
    Sarvam's REST TTS endpoint takes exactly one language per request, so a
    code-switched value like "te-en-IN" resolves to its non-English half."""
    lang = (primary_language or "").lower()
    if "te" in lang:
        return "te-IN"
    if "hi" in lang:
        return "hi-IN"
    return "en-IN"


def _resolve_tts_speaker(voice: VoicePersona | None, *, provider: str | None = None) -> str | None:
    """None means "use SarvamTTS's own default (priya)" — the safe choice
    for every agent that isn't explicitly configured for provider=
    sarvam_tts, since VoicePersona.voice_id otherwise holds a provider-
    specific placeholder (e.g. the seed/demo default "mock-warm-female-te")
    that would break a real Sarvam TTS call if sent as a literal speaker
    name. Only pass voice_id through when the persona was actually set up
    for Sarvam — see docs/REALTIME_VOICE_MIGRATION_AUDIT.md."""
    if voice is not None and voice.provider in (ProviderName.SARVAM_TTS, ProviderName.CARTESIA) and voice.voice_id:
        expected = {"cartesia": ProviderName.CARTESIA, "sarvam": ProviderName.SARVAM_TTS}.get(provider)
        if provider is None:
            expected = voice.provider
        if voice.provider == expected:
            return voice.voice_id
    return None


# P7 — bulbul:v3's own verified pace range (docs/SARVAM_STREAMING_TTS_CONTRACT.md);
# bulbul:v2 supports a wider 0.3-3.0 range, but this codebase's streaming
# path is pinned to v3 (see sarvam_streaming_tts.py), so v3's tighter range
# is the one that actually matters — clamping here means an out-of-range
# VoicePersona.speaking_speed value degrades to the nearest valid pace
# rather than the provider rejecting the whole config message.
SARVAM_V3_MIN_PACE = 0.5
SARVAM_V3_MAX_PACE = 2.0


def _resolve_tts_pace(voice: VoicePersona | None) -> float:
    """Only meaningful for a persona actually configured for Sarvam or Cartesia — same
    gating _resolve_tts_speaker already applies, for the same reason (a
    non-TTS persona's speaking_speed wasn't necessarily authored with
    pace semantics/range in mind)."""
    if voice is None or voice.provider not in (ProviderName.SARVAM_TTS, ProviderName.CARTESIA):
        return 1.0
    return max(SARVAM_V3_MIN_PACE, min(SARVAM_V3_MAX_PACE, voice.speaking_speed))


def _redis_key(token: str) -> str:
    return f"{REDIS_KEY_PREFIX}{token}"


def _ended_redis_key(token: str) -> str:
    return f"{REDIS_KEY_PREFIX}{token}:provider_ended"


async def _call_has_ended(redis: Any, token: str) -> bool:
    return await redis.get(_ended_redis_key(token)) is not None or await redis.get(_redis_key(token)) is None


def _audio_redis_key(audio_id: str) -> str:
    return f"{AUDIO_KEY_PREFIX}{audio_id}"


def _webhook_urls(settings: Settings, token: str) -> tuple[str, str, str, str]:
    base = settings.effective_public_webhook_base_url.rstrip("/")
    return (
        f"{base}/api/v1/live-call/webhooks/twilio/voice/{token}",
        f"{base}/api/v1/live-call/webhooks/twilio/status/{token}",
        f"{base}/api/v1/live-call/webhooks/twilio/recording/{token}",
        f"{base}/api/v1/live-call/webhooks/twilio/closing-grace/{token}",
    )


def _audio_url(settings: Settings, audio_id: str) -> str:
    base = settings.effective_public_webhook_base_url.rstrip("/")
    return f"{base}/api/v1/live-call/audio/{audio_id}.wav"


async def cache_audio(redis: Any, *, audio_bytes: bytes) -> str:
    audio_id = uuid.uuid4().hex
    # Redis is configured decode_responses=True; store ASCII base64 with TTL.
    # Shared across API instances, unlike a local file on Render.
    await redis.set(_audio_redis_key(audio_id), base64.b64encode(audio_bytes).decode("ascii"), ex=AUDIO_TTL_SECONDS)
    return audio_id


async def get_cached_audio(redis: Any, *, audio_id: str) -> bytes | None:
    try:
        if uuid.UUID(hex=audio_id).hex != audio_id:
            return None
    except (ValueError, AttributeError):
        return None
    encoded = await redis.get(_audio_redis_key(audio_id))
    if encoded is None:
        return None
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        return None


async def _prepare_stream_greeting(redis, *, workspace_id, version_id, profile, language_code, text,
                                   speaker, pace, settings, raise_on_failure: bool = False) -> str | None:
    """Cache only the final, approved script. A miss has one synthesis owner."""
    import hashlib
    from app.live_providers._speech_common import select_tts_provider, require_wav
    from app.live_providers.speech_diagnostics import TTSAllRoutesFailedError
    from app.live_providers.tts_recovery import synthesize_with_recovery

    provider = select_tts_provider(settings)
    key_data = (str(workspace_id), str(version_id), profile, language_code, provider,
                settings.cartesia_model, settings.cartesia_voice_id, settings.sarvam_tts_model,
                settings.inworld_tts_model, settings.inworld_tts_voice_id, settings.tts_provider_order,
                speaker, pace, text)
    digest = hashlib.sha256(json.dumps(key_data).encode()).hexdigest()
    key = f"jkr:voice:greeting:v1:{digest}"
    # Turning off reusable caching must never defer first synthesis until after answer.
    if not settings.voice_greeting_cache_enabled:
        key = f"jkr:voice:greeting:once:{uuid.uuid4().hex}"
    lock = key + ":loading"
    owner = uuid.uuid4().hex

    def validate(audio):
        from app.modules.live_call.transport.audio_codec import wav_bytes_to_pcm16

        pcm, _, _ = wav_bytes_to_pcm16(require_wav(audio))
        if not any(pcm):
            raise ValueError("Greeting contains only silence")

    async def prepared():
        cached = await redis.get(key)
        if not cached:
            return False
        validate(base64.b64decode(cached, validate=True))
        # Pin for answer handoff even on hits near expiry.
        if not await redis.set(key, cached, xx=True, ex=3600):
            raise RuntimeError("Greeting expired during preparation")
        return True

    try:
        if await prepared():
            return key
        if not await redis.set(lock, owner, nx=True, ex=12):
            # Contention is not a receipt. Wait only for the current synthesis owner.
            async with asyncio.timeout(6.5):
                while await redis.get(lock):
                    if await prepared():
                        return key
                    await asyncio.sleep(0.05)
                if await prepared():
                    return key
                raise RuntimeError("Concurrent greeting synthesis failed")
        try:
            if not await prepared():
                audio = await synthesize_with_recovery(
                    text=text, language_code=language_code, settings=settings, speaker=speaker, pace=pace,
                )
                validate(audio)
                ttl = 3600 if settings.voice_greeting_cache_enabled else 300
                if not await redis.set(key, base64.b64encode(audio).decode("ascii"), ex=ttl):
                    raise RuntimeError("Greeting could not be stored")
            return key
        finally:
            with contextlib.suppress(Exception):
                await redis.eval("if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end", 1, lock, owner)
    except TTSAllRoutesFailedError as exc:
        logger.warning("Greeting preparation failed: %s", exc.user_message)
        if raise_on_failure:
            raise
        return None
    except Exception as exc:
        logger.warning("Greeting preparation failed (%s)", type(exc).__name__)
        if raise_on_failure:
            raise
        return None


def twilio_say_voice(language_code: str) -> tuple[str, str]:
    """Return verified Twilio <Say> (language, voice) pair for emergency audio."""
    lang = (language_code or "").lower()
    if lang.startswith("te"):
        return "te-IN", "Google.te-IN-Standard-B"
    if lang.startswith("hi"):
        return "hi-IN", "Polly.Aditi"
    return "en-IN", "Polly.Aditi"


def provider_failure_spoken_message(language_code: str) -> str:
    lang = (language_code or "").lower()
    if lang.startswith("te"):
        return "క్షమించండి, ప్రస్తుతం మా వాయిస్ సేవలో సాంకేతిక సమస్య ఉంది. దయచేసి కొద్ది సేపట్లో మళ్ళీ ప్రయత్నించండి. ధన్యవాదాలు."
    if lang.startswith("hi"):
        return "क्षमा कीजिए, अभी हमारी वॉइस सेवा में तकनीकी समस्या है। कृपया थोड़ी देर बाद फिर प्रयास करें। धन्यवाद।"
    return "Sorry, our voice service is temporarily unavailable. Please try again shortly. Goodbye."


async def announce_call_failure_and_hangup(*, settings: Settings, call_sid: str | None, language_code: str) -> bool:
    """Speak a polite audible error via Twilio REST TwiML update instead of dropping in silence."""
    if not (call_sid and settings.twilio_account_sid and settings.twilio_auth_token and settings.twilio_from_number):
        return False
    lang, voice = twilio_say_voice(language_code)
    message = provider_failure_spoken_message(language_code)
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Say language="{lang}" voice="{voice}">{_escape_xml(message)}</Say><Hangup/></Response>'
    )
    try:
        client = TwilioClient(
            account_sid=settings.twilio_account_sid,
            auth_token=settings.twilio_auth_token,
            from_number=settings.twilio_from_number,
        )
        await client.update_call_twiml(call_sid=call_sid, twiml=twiml, timeout=4.0)
        return True
    except Exception as exc:
        logger.warning("Audible failure announcement failed (%s)", type(exc).__name__)
        return False


async def _speak(
    text: str, *, language_code: str, settings: Settings, redis: Any, speaker: str | None = None, pace: float = 1.0,
    allow_say_fallback: bool | None = None,
) -> tuple[str, str]:
    """Returns ("play", audio_url) on successful synthesis, or ("say", text)
    for Twilio <Say> fallback when allowed — never raises."""
    from jkr_conversation.formatter import clean_spoken_text
    text = clean_spoken_text(text, language=language_code)
    if not text:
        return ("say", "")
    try:
        from app.live_providers.tts_recovery import synthesize_with_recovery
        audio_bytes = await synthesize_with_recovery(text=text, language_code=language_code,
                                                     settings=settings, speaker=speaker, pace=pace)
        audio_id = await cache_audio(redis, audio_bytes=audio_bytes)
    except Exception as exc:
        logger.warning("Live TTS failed for %s (%s)", language_code, type(exc).__name__)
        use_say = settings.twilio_say_fallback_enabled if allow_say_fallback is None else allow_say_fallback
        if use_say:
            return ("say", text)
        return ("say", text if language_code.lower().startswith("en") else "Sorry, the voice system is having a technical problem.")
    return ("play", _audio_url(settings, audio_id))


async def _get_or_create_contact(db: AsyncSession, *, workspace_id: uuid.UUID, phone_e164: str) -> Contact:
    """The canonical contact_id this call's tool requests must carry all the
    way through — resolved once, here, at call creation, from the one real
    identity a live call actually has at that point (the number being
    dialed). Previously never resolved at all: CallSession.contact_id stayed
    None for every /api/v1/live-call call, so book_appointment always
    received contact_id=None and could never legally succeed (see
    docs/STAGE2_REAL_CALL_FIXES.md Fix 1). full_name is a placeholder — the
    real name isn't known until/unless the conversation captures one — same
    placeholder spirit as the CallParticipant display_name already used for
    this call below."""
    existing = await db.execute(select(Contact).where(Contact.workspace_id == workspace_id, Contact.phone_e164 == phone_e164))
    contact = existing.scalar_one_or_none()
    if contact is not None:
        return contact
    contact = Contact(workspace_id=workspace_id, full_name="Live test call", phone_e164=phone_e164)
    db.add(contact)
    await db.flush()
    return contact


async def start_live_test_call(
    db: AsyncSession, redis: Any, *, settings: Settings, workspace_id: uuid.UUID, agent_id: uuid.UUID, to_number: str | None,
    destination_id: uuid.UUID | None = None,
    customer_name: str | None = None,
) -> dict:
    if not settings.enable_live_calls:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Live calls are disabled — set ENABLE_LIVE_CALLS=true to enable this")

    from .destinations import authorize, limit

    to_e164 = await authorize(db, settings, workspace_id, to_number, destination_id)

    agent_result = await db.execute(select(Agent).where(Agent.id == agent_id, Agent.workspace_id == workspace_id))
    agent = agent_result.scalar_one_or_none()
    if agent is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Agent not found")
    if agent.published_version_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Agent has no published version")

    version_result = await db.execute(select(AgentVersion).where(
        AgentVersion.id == agent.published_version_id, AgentVersion.agent_id == agent_id,
        AgentVersion.workspace_id == workspace_id, AgentVersion.status == "published",
    ))
    version = version_result.scalar_one_or_none()
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Published agent version not found")

    policy_result = await db.execute(select(ConversationPolicy).where(ConversationPolicy.agent_version_id == version.id))
    policy = policy_result.scalar_one_or_none()
    policy_snapshot = (
        ConversationPolicySnapshot(
            max_response_sentences=policy.max_response_sentences,
            human_transfer_enabled=policy.human_transfer_enabled,
            do_not_call_behavior=policy.do_not_call_behavior,
            wrong_number_behavior=policy.wrong_number_behavior,
            clarification_behavior=policy.clarification_behavior,
            confirmation_behavior=policy.confirmation_behavior,
            max_turns=policy.max_turns,
            max_call_duration_seconds=policy.max_call_duration_seconds,
        )
        if policy
        else ConversationPolicySnapshot()
    )

    voice_result = await db.execute(select(VoicePersona).where(VoicePersona.agent_version_id == version.id))
    voice = voice_result.scalar_one_or_none()
    tts_speaker = _resolve_tts_speaker(voice, provider=select_tts_provider(settings))
    tts_pace = _resolve_tts_pace(voice)

    missing_twilio = []
    if not settings.twilio_account_sid:
        missing_twilio.append("TWILIO_ACCOUNT_SID")
    if not settings.twilio_auth_token:
        missing_twilio.append("TWILIO_AUTH_TOKEN")
    if not settings.twilio_from_number:
        missing_twilio.append("TWILIO_FROM_NUMBER")
    if missing_twilio:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            f"Twilio credentials missing on Render: {', '.join(missing_twilio)}. Please check the Environment tab on Render.",
        )

    try:
        telephony = TwilioClient(
            account_sid=settings.twilio_account_sid, auth_token=settings.twilio_auth_token, from_number=settings.twilio_from_number
        )
    except TelephonyNotConfiguredError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from exc

    # Speech providers need a single BCP-47 locale, whereas the
    # conversation/greeting must retain the chosen mixed-language profile.
    from jkr_conversation.language import get_language_profile
    language_profile = get_language_profile(agent.primary_language or FALLBACK_LANGUAGE).code
    language_code = _sarvam_language_code(language_profile)
    readiness = assess_voice_readiness(settings, language_code)
    blockers = readiness.speech_blockers + readiness.call_blockers
    if blockers:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Live call configuration incomplete; no phone call was placed. " + " ".join(blockers),
        )

    await limit(redis, settings.session_secret, [
        (f"dial-cooldown:{to_e164}", 1, 30),
        (f"dial-hour:{to_e164}", 10, 3600),
        (f"dial-workspace:{workspace_id}", 30, 3600),
    ])

    biz_name = (agent.business_identity or "").strip()
    if not biz_name or any(p in biz_name.lower() for p in ["hackathon", "test biz", "original name"]):
        biz_name = agent.name.strip() if agent.name else "Our Business"

    from jkr_conversation.sales_flow import SALES_OBJECTIVES, outbound_opening, product_label
    sales = version.primary_objective in SALES_OBJECTIVES
    product = product_label(agent.description)
    if sales:
        service_name = product or "products or services"
        calling_reason = f"introducing {product or 'the business offerings'} from {biz_name}"
    elif version.primary_objective == "renewal_reminder":
        service_name = "account renewal"
        calling_reason = f"courtesy call from {biz_name} regarding your account"
    elif version.primary_objective == "collect_feedback":
        service_name = "customer feedback"
        calling_reason = f"requesting feedback about {biz_name}"
    else:
        service_name = "customer support"
        calling_reason = f"calling from {biz_name} to assist you"

    resolved_cust_name = (customer_name or "").strip()
    conversation_state = new_conversation_state(
        objective=version.primary_objective, language=language_profile,
    )
    conversation_state["live_real_call"] = True
    profile = (getattr(version, "escalation_policy", None) or {}).get("business_profile")
    if isinstance(profile, dict):
        conversation_state["business_profile"] = profile
    timezone = await db.scalar(select(Workspace.timezone).where(Workspace.id == workspace_id))
    conversation_state["timezone"] = timezone or "Asia/Kolkata"
    conversation_state["business_identity"] = biz_name
    conversation_state["customer_name"] = resolved_cust_name or "Customer"
    conversation_state["service_name"] = service_name
    conversation_state["calling_reason"] = calling_reason
    if sales:
        conversation_state["sales_stage"] = "permission"
        conversation_state["product_label"] = product

    async with workspace_scoped_session(workspace_id) as write_db:
        contact = await _get_or_create_contact(write_db, workspace_id=workspace_id, phone_e164=to_e164)
        from jkr_db.models.contacts import SuppressionEntry

        blocked = await write_db.scalar(select(SuppressionEntry.id).where(
            SuppressionEntry.workspace_id == workspace_id, SuppressionEntry.phone_e164 == to_e164,
        ))
        if blocked or contact.is_suppressed or contact.consent_status in {"revoked", "opted_out", "denied"}:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This number is excluded from outbound calls")
        if await write_db.scalar(select(CallSession.id).where(
            CallSession.workspace_id == workspace_id, CallSession.contact_id == contact.id,
            CallSession.direction == "outbound", CallSession.is_mock.is_(False),
            CallSession.status.in_(["queued", "dialing", "ringing", "in_progress"]),
        )):
            raise HTTPException(409, "There is already a live call for this destination.")
        if resolved_cust_name:
            contact.full_name = resolved_cust_name
            conversation_state["customer_name"] = resolved_cust_name
        elif contact and contact.full_name and contact.full_name != "Live test call":
            conversation_state["customer_name"] = contact.full_name
            resolved_cust_name = contact.full_name
        conversation_state["customer_phone"] = contact.phone_e164
        call_session = CallSession(
            workspace_id=workspace_id,
            direction="outbound",
            status="queued",
            agent_id=agent.id,
            agent_version_id=version.id,
            contact_id=contact.id,
            idempotency_key=f"live-{uuid.uuid4()}",
            language=language_profile,
            state=conversation_state,
            started_at=datetime.now(UTC),
            is_mock=False,
            disclosure_confirmed=True,
        )
        write_db.add(call_session)
        await write_db.flush()
        call_session_id = call_session.id
        from app.modules.coins.service import reserve_call
        reserved_seconds = await reserve_call(write_db, workspace_id=workspace_id, call_id=call_session_id)
        call_session.state = {**conversation_state, "reserved_seconds": reserved_seconds}
        write_db.add(
            CallParticipant(
                workspace_id=workspace_id, call_session_id=call_session_id, role="agent",
                display_name=agent.name, joined_at=datetime.now(UTC),
            )
        )
        write_db.add(
            CallParticipant(
                workspace_id=workspace_id, call_session_id=call_session_id, role="customer",
                display_name=resolved_cust_name or "Live test call", phone_e164=to_e164, joined_at=datetime.now(UTC),
            )
        )
        write_db.add(CallEvent(workspace_id=workspace_id, call_session_id=call_session_id, event_type="call_started", payload={"live_real_call": True}))

    # Live calls use a single opening; do not concatenate two stored scripts.
    from app.modules.agents.safety import detect_abusive_content
    from jkr_conversation.formatter import clean_spoken_text

    token = uuid.uuid4().hex
    redis_staged = False

    async def _release_failed_start(end_reason: str = "error") -> None:
        async with workspace_scoped_session(workspace_id) as write_db:
            failed_session = (await write_db.execute(select(CallSession).where(CallSession.id == call_session_id))).scalar_one_or_none()
            if failed_session is not None and failed_session.status in {"queued", "dialing"}:
                failed_session.status = "failed"
                failed_session.end_reason = end_reason
                from app.modules.coins.service import deduct_call_coins
                await deduct_call_coins(write_db, workspace_id=workspace_id, call_id=call_session_id, duration_seconds=0)
        if redis_staged:
            with contextlib.suppress(Exception):
                await redis.delete(_redis_key(token))

    release_reason = "error"
    try:
        from app.live_providers.speech_diagnostics import TTSAllRoutesFailedError
        from app.live_providers.tts_recovery import configured_tts_route_names, tts_circuit_status

        greeting = outbound_opening(biz_name, version.primary_objective, product, language_profile)
        if detect_abusive_content(greeting):
            greeting = outbound_opening("our company", version.primary_objective, None, language_profile)
        greeting = clean_spoken_text(greeting, language=language_code)

        webhook_url, status_callback_url, _recording_url, _closing_grace_url = _webhook_urls(settings, token)

        # Publish call state before the provider can invoke the answer webhook.
        # Pre-synthesize before dialing: an immediate answer must never race Redis,
        # and exhausted/broken TTS providers must block dialing rather than place a silent call.
        greeting_key = None
        prepare_at = time.monotonic()
        if settings.twilio_voice_transport == "media_stream":
            # Cached audio alone cannot carry the next turn when every route is cooling down.
            route_names = configured_tts_route_names(settings, language_code)
            if settings.effective_tts_mode == "streaming" and settings.tts_stream_failure_policy == "fail":
                route_names = [name for name in route_names if name != "openai_tts"]
            circuits = tts_circuit_status(tuple(route_names))
            if route_names and all(not circuits[n]["available"] for n in route_names):
                release_reason = "provider_unavailable"
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "No phone call was placed. All compatible speech providers are cooling down.",
                )
            try:
                greeting_key = await _prepare_stream_greeting(
                    redis, workspace_id=workspace_id, version_id=version.id, profile=language_profile,
                    language_code=language_code, text=greeting, speaker=tts_speaker, pace=tts_pace,
                    settings=settings, raise_on_failure=True,
                )
            except TTSAllRoutesFailedError as exc:
                release_reason = "provider_unavailable"
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "No phone call was placed. " + exc.user_message,
                ) from exc
            except Exception as exc:
                release_reason = "provider_unavailable"
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "Voice greeting preparation failed; no phone call was placed. Check speech provider status in server logs.",
                ) from exc
            if not greeting_key:
                release_reason = "provider_unavailable"
                raise HTTPException(
                    status.HTTP_503_SERVICE_UNAVAILABLE,
                    "Voice greeting could not be prepared; no phone call was placed.",
                )
            greeting_kind, greeting_content = None, None
        else:
            from app.live_providers.tts_recovery import synthesize_with_recovery
            try:
                audio_bytes = await synthesize_with_recovery(
                    text=greeting, language_code=language_code, settings=settings, speaker=tts_speaker, pace=tts_pace,
                )
                audio_id = await cache_audio(redis, audio_bytes=audio_bytes)
                greeting_kind, greeting_content = "play", _audio_url(settings, audio_id)
            except TTSAllRoutesFailedError as exc:
                if settings.twilio_say_fallback_enabled:
                    logger.warning("Using explicit Twilio <Say> fallback for greeting: %s", exc.user_message)
                    greeting_kind, greeting_content = "say", greeting
                else:
                    release_reason = "provider_unavailable"
                    raise HTTPException(
                        status.HTTP_503_SERVICE_UNAVAILABLE,
                        "No phone call was placed. " + exc.user_message,
                    ) from exc
            except Exception as exc:
                if settings.twilio_say_fallback_enabled:
                    logger.warning("Using explicit Twilio <Say> fallback after greeting error (%s)", type(exc).__name__)
                    greeting_kind, greeting_content = "say", greeting
                else:
                    release_reason = "provider_unavailable"
                    raise HTTPException(
                        status.HTTP_503_SERVICE_UNAVAILABLE,
                        "Voice synthesis unavailable for the selected language. No phone call was placed. Check the speech provider status in server logs.",
                    ) from exc
        state = {
            "workspace_id": str(workspace_id),
            "call_session_id": str(call_session_id),
            "closing_text": version.closing_text,
            "language_code": language_code,
            "language_profile": language_profile,
            "business_identity": biz_name,
            "customer_name": conversation_state["customer_name"],
            "customer_phone": to_e164,
            "service_name": conversation_state["service_name"],
            "calling_reason": conversation_state["calling_reason"],
            "policy": asdict(policy_snapshot),
            # None for every agent still on the mock/default voice persona —
            # SarvamTTS's own "priya" default covers that case, see _speak().
            "tts_speaker": tts_speaker,
            "tts_pace": tts_pace,
            "greeted": False,
            "reserved_seconds": reserved_seconds,
            "recent_turns": [{"speaker": "agent", "text": greeting}],
            "agent_turns": 1,
            "next_sequence_index": 0,
            # Pre-synthesized above — handle_voice_webhook uses this directly
            # instead of calling _speak() again once the customer answers.
            "greeting_cache_key": greeting_key,
            "greeting_prepare_ms": int((time.monotonic() - prepare_at) * 1000) if greeting_key else None,
            "greeting_kind": greeting_kind,
            "greeting_content": greeting_content,
        }
        state["objective"] = version.primary_objective
    except Exception:
        await _release_failed_start(release_reason)
        raise

    try:
        await redis.set(_redis_key(token), json.dumps(state), ex=REDIS_TTL_SECONDS)
        redis_staged = True
        # Use the same Twilio transport that owns our signed callbacks and state.
        # A separate Dograh workflow cannot be assumed to use JKR's agent engine.
        async with workspace_scoped_session(workspace_id) as write_db:
            dialing_session = (await write_db.execute(select(CallSession).where(CallSession.id == call_session_id))).scalar_one_or_none()
            if dialing_session is not None:
                dialing_session.status = "dialing"
        call_sid = await telephony.create_call(
            to=to_e164, webhook_url=webhook_url, status_callback_url=status_callback_url,
            time_limit=reserved_seconds,
        )
    except Exception as exc:
        match = re.search(r"Twilio error (\d+)", str(exc))
        logger.warning(
            "Twilio call creation failed call_id=%s error_type=%s twilio_code=%s",
            call_session_id, type(exc).__name__, match.group(1) if match else None,
        )
        await _release_failed_start()
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Twilio call creation failed") from exc
    async with workspace_scoped_session(workspace_id) as write_db:
        dialing_session = (await write_db.execute(select(CallSession).where(CallSession.id == call_session_id))).scalar_one_or_none()
        if dialing_session is not None:
            dialing_session.state = {**(dialing_session.state or {}), "provider_call_sid": call_sid}

    return {"call_id": call_session_id, "call_sid": call_sid, "status": "dialing"}


def _escape_xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _speak_element(kind: str, content: str, *, language_code: str = FALLBACK_LANGUAGE) -> str:
    """`kind`/`content` come from `_speak()`: ("play", url) for real provider
    audio, or ("say", text) for the verified Twilio <Say> voice fallback."""
    if kind == "play":
        return f"<Play>{_escape_xml(content)}</Play>"
    lang, voice = twilio_say_voice(language_code)
    return f'<Say language="{lang}" voice="{voice}">{_escape_xml(content)}</Say>'


def _twiml_speak_and_record(kind: str, content: str, *, action_url: str) -> str:
    # playBeep=true (was false): <Record> has no volume/sensitivity
    # parameter at all — "must speak loudly to be heard" was never
    # fixable via any silence-threshold tuning. The real, documented-
    # adjacent cause is the customer having no cue for exactly when
    # recording starts without a beep, so they likely began speaking
    # right as/before the verb transitioned, clipping their utterance's
    # onset — a beep gives them an explicit "go" signal instead.
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response>{_speak_element(kind, content)}"
        f'<Record action="{action_url}" method="POST" maxLength="30" timeout="{RECORD_SILENCE_TIMEOUT_SECONDS}" '
        f'trim="do-not-trim" finishOnKey="#" playBeep="true"/>'
        f'<Say language="{FALLBACK_LANGUAGE}">We did not catch a response. Thank you, goodbye.</Say><Hangup/></Response>'
    )


def _twiml_speak_and_hangup(kind: str, content: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{_speak_element(kind, content)}<Hangup/></Response>'


def _twiml_speak_then_grace_listen(kind: str, content: str, *, action_url: str) -> str:
    """The closing line, followed by a short listening window instead of an
    immediate hangup. Twilio's <Play> always finishes before <Record> starts
    (sequential TwiML execution — confirmed, not assumed), so this alone is
    what guarantees the closing audio fully plays before any hangup logic
    can run. Real speech within the window routes to
    handle_closing_grace_webhook, which either resumes the conversation or
    (for a do-not-call/wrong-number closing) still ends the call — see that
    handler. Silence there finalizes for real. The trailing <Say>/<Hangup>
    is a defensive fallback only: action_url always fires once <Record>
    completes, silence or not, so this line normally never executes.
    playBeep=true for the same reason as _twiml_speak_and_record — without
    it, a customer speaking up right after the closing line risks having
    its onset clipped."""
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<Response>{_speak_element(kind, content)}"
        f'<Record action="{action_url}" method="POST" maxLength="6" timeout="{RECORD_SILENCE_TIMEOUT_SECONDS}" '
        f'trim="trim-silence" finishOnKey="#" playBeep="true"/>'
        f'<Say language="{FALLBACK_LANGUAGE}">Goodbye.</Say><Hangup/></Response>'
    )


def _twiml_hangup_only() -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


def _reopen_conversation_state(state: dict) -> dict:
    """Called only when the customer speaks again during the closing grace
    window for a genuinely resumable closing (objective completion / human
    handoff) — the call isn't actually over yet. Flips objective_status back
    to in_progress so the shared engine treats this as a live turn again.
    Deliberately does NOT reset do_not_call/wrong_number — those are never
    reached from here in the first place (handle_closing_grace_webhook
    short-circuits before calling this for that case), but even so, this
    function must never be the thing that could silently undo either flag."""
    reopened = dict(state)
    if reopened.get("objective_status") == "completed":
        reopened["objective_status"] = "in_progress"
    reopened["awaiting_field"] = None
    reopened["next_best_action"] = "ask_question"
    reopened["reopened_from_closing"] = True
    return reopened


_END_REASON_BY_PLANNER_REASON = {
    "do_not_call_requested": "do_not_call",
    "wrong_number": "wrong_number",
    "all_fields_collected": "completed",
    "max_turns_reached": "completed",
    "max_duration_reached": "completed",
}


def _end_reason_for(result: ConversationTurnResult) -> str:
    # Pending callback requests never imply an established transfer.
    if result.planner_reason in {"callback_requested", "handoff_unavailable"} or any(
        tool.tool_name == "create_human_callback" for tool in getattr(result, "tool_calls_requested", ())
    ):
        return "completed"
    return _END_REASON_BY_PLANNER_REASON.get(
        result.planner_reason, "transferred" if result.planner_action == "HUMAN_HANDOFF" else "completed"
    )


# Spoken ONLY when a REAL_SIDE_EFFECT_TOOLS call (book_appointment etc.)
# actually failed this turn — never the canned objective closing_text
# (objectives.py), which is unconditionally success-flavored and, before
# this fix, was spoken regardless of whether the tool succeeded. See
# docs/STAGE2_REAL_CALL_FIXES.md Fix 1: the customer must never hear a
# false success.
_TOOL_FAILURE_REPLY = {
    "te-IN": "క్షమించండి అండి, మీ అపాయింట్‌మెంట్‌ను ఇప్పుడు ఖరారు చేయలేకపోయాను. దయచేసి కొద్దిసేపటి తర్వాత మళ్ళీ ప్రయత్నించండి, లేదా మమ్మల్ని నేరుగా సంప్రదించండి.",
    "hi-IN": "माफ़ कीजिए, आपकी अपॉइंटमेंट अभी बुक नहीं हो पाई। कृपया थोड़ी देर बाद फिर कोशिश करें, या हमसे सीधे संपर्क करें।",
    "en-IN": "Sorry, I wasn't able to book your appointment just now. Please try again shortly, or contact us directly.",
}


def _tool_failure_reply(language_code: str) -> str:
    return _TOOL_FAILURE_REPLY.get(language_code, _TOOL_FAILURE_REPLY["en-IN"])


def is_hallucinatory_transcript(text: str) -> bool:
    from app.modules.live_call.audio_quality import unusable_transcript
    return unusable_transcript(text)


def analyze_audio_vad(audio_bytes: bytes) -> tuple[bool, float]:
    """Only near-digital silence is discarded before STT; quiet speech is not."""
    from app.modules.live_call.audio_quality import prepare_recording
    _, peak_rms = prepare_recording(audio_bytes)
    return peak_rms >= 8.0, peak_rms


def ensure_16k_wav(audio_bytes: bytes) -> bytes:
    from app.modules.live_call.audio_quality import prepare_recording
    return prepare_recording(audio_bytes)[0]


def _audio_problem_message(language_code: str, *, closing: bool) -> str:
    if language_code.lower().startswith("te"):
        return "క్షమించండి, ధ్వని వ్యవస్థలో సమస్య ఉంది. తర్వాత మళ్లీ ప్రయత్నించండి." if closing else "క్షమించండి, మీ మాటను గుర్తించలేకపోయాను. మరోసారి చెప్పండి."
    if language_code.lower().startswith("hi"):
        return "क्षमा कीजिए, आवाज़ की तकनीकी समस्या है। बाद में फिर कोशिश करें।" if closing else "क्षमा कीजिए, आपकी बात समझ नहीं पाई। कृपया फिर कहें।"
    return "Sorry, there is an audio problem. Please try again later." if closing else "Sorry, I could not recognize your speech. Could you say that again?"


def _silence_reprompt(language_code: str, attempt: int) -> str:
    lang = (language_code or "").lower()
    if "te" in lang:
        return (
            "హలో అండి, మీ మాట వినపడలేదు. దయచేసి మళ్ళీ చెప్పండి."
            if attempt == 1
            else "హలో అండి, నేను వింటున్నాను. దయచేసి మాట్లాడండి, మీకు ఎలా సహాయపడగలను?"
        )
    if "hi" in lang:
        return (
            "नमस्ते, मुझे आपकी आवाज़ सुनाई नहीं दी। कृपया फिर से बोलिए।"
            if attempt == 1
            else "नमस्ते, क्या आप मुझे सुन पा रहे हैं? कृपया बताइए मैं आपकी क्या मदद कर सकता हूँ।"
        )
    return (
        "Hello, I couldn't hear you clearly. Could you please repeat that?"
        if attempt == 1
        else "Hello, are you still there? Please go ahead, I am listening."
    )


def _silence_closing(language_code: str) -> str:
    lang = (language_code or "").lower()
    if "te" in lang:
        return "క్షమించండి, మీ నుంచి ఎటువంటి స్పందన రాలేదు. మీ సమయానికి ధన్యవాదాలు, సెలవు."
    if "hi" in lang:
        return "माफ़ी चाहता हूँ, आपकी तरफ से कोई जवाब नहीं मिला। आपके समय के लिए धन्यवाद, अलविदा।"
    return "We seem to have lost your response. Thank you for your time, goodbye."


def _booking_confirmed(output: dict, request: dict, timezone: str) -> bool:

    if not isinstance(output, dict) or output.get("status", "scheduled") not in {"scheduled", "already_scheduled"}:
        return False
    try:
        uuid.UUID(str(output["appointment_id"]))
        scheduled = datetime.fromisoformat(output["scheduled_for"])
        if scheduled.tzinfo is None:
            return False
        if not request.get("require_exact_slot"):
            return True
        requested = datetime.fromisoformat(
            f"{request['preferred_date']}T{request['preferred_time']}"
        ).replace(tzinfo=ZoneInfo(timezone))
        return scheduled == requested
    except (KeyError, ValueError, TypeError, ZoneInfoNotFoundError):
        return False


def _confirmed_booking_reply(receipt: dict, state: dict) -> str:
    """Speak only the verified slot. Delivery is handled by the notification worker."""
    zone = ZoneInfo(state.get("timezone") or "Asia/Kolkata")
    slot = datetime.fromisoformat(receipt["scheduled_for"]).astimezone(zone)
    day = slot.strftime("%d %B")
    clock = slot.strftime("%I:%M %p").lstrip("0").replace(":00 ", " ")
    language = state.get("language", "en-IN")
    if slot.date() == datetime.now(zone).date():
        day = "ఈ రోజు" if language.startswith("te") else "आज" if language.startswith("hi") else "today"
    if language == "te-en-IN":
        return f"మీ appointment {day}, {clock}కి confirm అయింది అండి."
    if language == "hi-en-IN":
        return f"आपका appointment {day} को {clock} के लिए confirm हो गया है।"
    if language == "te-IN":
        return f"మీ అపాయింట్‌మెంట్ {day}, {clock}కి ఖరారైంది అండి."
    if language == "hi-IN":
        return f"आपका अपॉइंटमेंट {day} को {clock} के लिए पक्का हो गया है।"
    return f"Your appointment is confirmed for {day} at {clock}."


def _spoken_tool_reply(result: ConversationTurnResult, failed: bool, language_code: str) -> str:
    if getattr(result, "planner_action", None) == "HUMAN_HANDOFF":
        receipt = result.state.get("tool_results", {}).get("create_human_callback") or {}
        try:
            saved = not failed and bool(uuid.UUID(str(receipt["handoff_id"])).int)
        except (ValueError, KeyError, TypeError):
            saved = False
        lang = result.state.get("language", language_code)
        if saved:
            return {
                "te-IN": "మా సిబ్బంది మీకు ఫోన్ చేయాలన్న అభ్యర్థన నమోదు చేశాను అండి.",
                "hi-IN": "हमारी टीम से फ़ोन के लिए आपका अनुरोध दर्ज हो गया है।",
                "te-en-IN": "మీ callback request నమోదు చేశాను అండి.",
                "hi-en-IN": "आपकी callback request दर्ज हो गई है।",
            }.get(lang, "I've recorded your request for a call from our team.")
        return {
            "te-IN": "క్షమించండి, మీ అభ్యర్థనను నమోదు చేయలేకపోయాను. దయచేసి మా కార్యాలయాన్ని సంప్రదించండి.",
            "hi-IN": "क्षमा करें, आपका अनुरोध दर्ज नहीं हो सका। कृपया सीधे हमारी टीम से संपर्क करें।",
            "te-en-IN": "మీ callback request save కాలేదు అండి. మా team ని నేరుగా contact చేయండి.",
            "hi-en-IN": "आपकी callback request save नहीं हुई। कृपया सीधे हमारी team से संपर्क करें।",
        }.get(lang, "I couldn't record a callback request. Please contact our team directly.")
    if failed:
        return _tool_failure_reply(language_code)
    if any(t.tool_name == "book_appointment" and t.tool_input.get("require_exact_slot")
           for t in result.tool_calls_requested):
        receipt = result.state.get("tool_results", {}).get("book_appointment")
        return _confirmed_booking_reply(receipt, result.state) if receipt else _tool_failure_reply(language_code)
    return result.reply_text


async def _execute_tool_calls(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID,
    call_session: CallSession | None, result: ConversationTurnResult,
) -> bool:
    """Require an actual booking receipt before speaking a success reply."""
    requested_branch = result.state.pop("requested_map_branch", None)
    if (requested_branch and call_session and not call_session.is_mock and call_session.contact_id
            and not result.tool_calls_requested):
        from app.modules.operations.whatsapp import queue_map
        await queue_map(db, call_session, requested_branch)
    any_real_tool_failed = False
    for tool_call in result.tool_calls_requested:
        try:
            execution = await execute_tool(
                db, workspace_id=workspace_id, tool_name=tool_call.tool_name, tool_input=tool_call.tool_input,
                idempotency_key=f"call-{call_session_id}-{tool_call.idempotency_suffix}",
                call_session_id=call_session_id, contact_id=call_session.contact_id if call_session else None,
                agent_version_id=call_session.agent_version_id if call_session else None,
            )
            if execution.status == "succeeded" and tool_call.tool_name == "book_appointment":
                if not _booking_confirmed(
                    execution.output, tool_call.tool_input, result.state.get("timezone") or "Asia/Kolkata",
                ):
                    any_real_tool_failed = True
                    continue
            if execution.status == "succeeded":
                result.state.setdefault("tool_results", {})[tool_call.tool_name] = execution.output
                if tool_call.tool_name == "book_appointment":
                    result.state.pop("booking_pending_tool_receipt", None)
            elif tool_call.tool_name in REAL_SIDE_EFFECT_TOOLS:
                any_real_tool_failed = True
        except (ToolNotDefinedError, ToolNotEnabledError):
            if tool_call.tool_name in REAL_SIDE_EFFECT_TOOLS:
                any_real_tool_failed = True
    if any_real_tool_failed and any(t.tool_name == "book_appointment" for t in result.tool_calls_requested):
        result.state.pop("booking_pending_tool_receipt", None)
        result.state["objective_status"] = "needs_human"
        result.state["appointment_readiness"] = "APPOINTMENT_PENDING"
    return any_real_tool_failed


async def _record_latency(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID, stage: str, duration_ms: int, provider: str | None = None
) -> None:
    """Real (is_simulated=False) per-stage timing for the batch Twilio
    <Record> pipeline — this is the baseline instrumentation the real-time
    migration audit (docs/REALTIME_VOICE_MIGRATION_AUDIT.md) is measured
    against, mirroring services/voice-worker/app/conversation_engine.py's
    own _record_latency (same CallLatencyMetric table, is_simulated=True
    there since that path has no real audio at all)."""
    db.add(
        CallLatencyMetric(
            workspace_id=workspace_id, call_session_id=call_session_id, provider=provider,
            stage=stage, duration_ms=duration_ms, is_simulated=False, recorded_at=datetime.now(UTC),
        )
    )


async def _persist_turn(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID, state: dict, speaker: str, text: str,
    metadata: dict | None = None,
) -> None:
    now = datetime.now(UTC)
    seq = state["next_sequence_index"]
    db.add(
        CallTurn(
            workspace_id=workspace_id, call_session_id=call_session_id, turn_ref=f"{speaker}-{seq}",
            sequence_index=seq, speaker=speaker, text=text,
            language=state.get("language_profile", state.get("language_code", FALLBACK_LANGUAGE)),
            confidence=None, is_interrupted=False, started_at=now, ended_at=now,
        )
    )
    payload = {"text": text, **(metadata or {})}
    db.add(CallEvent(workspace_id=workspace_id, call_session_id=call_session_id, event_type=f"{speaker}_turn", payload=payload))
    state["next_sequence_index"] = seq + 1


async def _finalize_call(
    db: AsyncSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID, call_status: str, end_reason: str,
    had_exchange: bool, language_code: str = FALLBACK_LANGUAGE, settings: Settings | None = None,
    provider_duration: int | None = None,
) -> None:
    session_result = await db.execute(select(CallSession).where(CallSession.id == call_session_id).with_for_update())
    call_session = session_result.scalar_one_or_none()
    if call_session is None or call_session.status in {"completed", "failed", "no_answer", "busy", "abandoned"}:
        return

    turns_result = await db.execute(select(CallTurn).where(CallTurn.call_session_id == call_session_id).order_by(CallTurn.sequence_index))
    turns = list(turns_result.scalars().all())
    # Repeated agent prompts do not constitute a customer exchange.
    had_exchange = any(t.speaker == "customer" and t.text.strip() for t in turns)
    if call_status == "completed" and not had_exchange:
        # Twilio completed means the phone connection ended, not that the
        # agent heard or understood the customer.
        call_status, end_reason = "abandoned", "customer_hangup"
    full_text = "\n".join(f"[{t.speaker}] {t.text}" for t in turns)

    now = datetime.now(UTC)
    call_session.status = call_status
    call_session.end_reason = end_reason
    call_session.ended_at = now

    # Connected window billing rule:
    # Charge ZERO for unanswered, busy, failed, canceled, no-answer, or calls without an exchange
    unanswered_statuses = {"no_answer", "busy", "failed", "canceled", "abandoned", "no-answer"}
    if call_status in unanswered_statuses or call_session.answered_at is None or not had_exchange:
        call_session.duration_seconds = 0
    else:
        # Billable window starts strictly when customer picks up (answered_at) and ends at hangup (ended_at)
        if provider_duration is not None and provider_duration > 0:
            call_session.duration_seconds = int(provider_duration)
        elif call_session.answered_at is not None:
            call_session.duration_seconds = max(0, int((now - call_session.answered_at).total_seconds()))
        else:
            call_session.duration_seconds = 0

    limit = (call_session.state or {}).get("inbound_limit_seconds")
    if limit:
        call_session.duration_seconds = min(call_session.duration_seconds, limit)

    existing_transcript = (await db.execute(select(CallTranscript).where(CallTranscript.call_session_id == call_session_id))).scalar_one_or_none()
    if existing_transcript is None:
        db.add(CallTranscript(workspace_id=workspace_id, call_session_id=call_session_id, full_text=full_text, language=language_code, is_final=True))
    else:
        existing_transcript.full_text = full_text
        existing_transcript.is_final = True

    conversation_state = call_session.state or {}
    category, lead_score = classify_provisional_outcome(conversation_state)
    objective_status = conversation_state.get("objective_status", "in_progress" if had_exchange else "abandoned")
    if end_reason == "audio_input_failed" and category == "unreachable":
        category, lead_score, objective_status = "needs_human", "not_qualified", "needs_human"

    existing_outcome = (await db.execute(select(CallOutcome).where(CallOutcome.call_session_id == call_session_id))).scalar_one_or_none()
    if existing_outcome is None:
        db.add(
            CallOutcome(
                workspace_id=workspace_id, call_session_id=call_session_id, category=category, lead_score=lead_score,
                score_reasons=[f"{k}: {v}" for k, v in conversation_state.get("known_fields", {}).items()],
                objective_status=objective_status,
                notes="Real live call via Twilio + Sarvam TTS/STT + the shared jkr_conversation engine — see app/modules/live_call/service.py.",
            )
        )

    existing_summary = (await db.execute(select(CallSummary).where(CallSummary.call_session_id == call_session_id))).scalar_one_or_none()
    if existing_summary is None:
        db.add(
            CallSummary(
                workspace_id=workspace_id, call_session_id=call_session_id,
                summary_text=full_text or "No exchange occurred.", generated_by="openai_live_test",
            )
        )

    db.add(CallEvent(workspace_id=workspace_id, call_session_id=call_session_id, event_type="call_ended", payload={"reason": end_reason}))

    if call_session.duration_seconds is not None and call_session.duration_seconds > 0:
        db.add(
            UsageEvent(
                workspace_id=workspace_id, call_session_id=call_session_id, event_type="telephony_seconds",
                quantity=call_session.duration_seconds, unit="seconds", occurred_at=now,
            )
        )
    if call_session.duration_seconds or (getattr(call_session, "state", None) or {}).get("reserved_seconds"):
        from app.modules.coins.service import deduct_call_coins
        await deduct_call_coins(
            db, workspace_id=workspace_id, call_id=call_session_id,
            duration_seconds=call_session.duration_seconds,
        )

    await db.flush()
    try:
        from app.config import get_settings
        eff_settings = settings or get_settings()
        from jkr_db.pipeline import run_post_call_pipeline
        async with db.begin_nested():
            await run_post_call_pipeline(
                db, workspace_id=workspace_id, call_id=call_session_id,
                encryption_key=eff_settings.credentials_encryption_key,
            )
    except Exception as exc:
        logger.exception("Error executing post_call_pipeline inline: %s", exc)


async def handle_voice_webhook(*, token: str, form: dict[str, str], signature: str | None, settings: Settings, redis: Any) -> str:
    """Handles only Twilio's *initial* connection — speaks the greeting and
    starts recording the customer's reply. All subsequent turns go through
    `handle_recording_webhook` instead, since <Record> (not <Gather>) is now
    what captures customer speech."""
    webhook_url, _, recording_url, _closing_grace_url = _webhook_urls(settings, token)
    if not signature or not validate_twilio_signature(auth_token=settings.twilio_auth_token, url=webhook_url, params=form, signature=signature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Twilio signature")

    raw = await redis.get(_redis_key(token))
    if raw is None:
        return _twiml_speak_and_hangup("say", "This test session has expired. Goodbye.")

    state = json.loads(raw)
    workspace_id = uuid.UUID(state["workspace_id"])
    call_session_id = uuid.UUID(state["call_session_id"])
    language_code = state.get("language_code", FALLBACK_LANGUAGE)

    if settings.twilio_voice_transport == "media_stream":
        # P2: hand off to the persistent bidirectional Media Stream —
        # everything else (greeting, in_progress/answered_at, listening for
        # customer turns) happens inside the WebSocket handler once Twilio's
        # `start` event arrives (transport/twilio_media_stream.py), not
        # here. This webhook's only job in this mode is producing the
        # <Connect><Stream> TwiML with a signed session token.
        from app.modules.live_call.transport.media_tokens import create_media_session_token
        from app.modules.live_call.transport.twilio_media_stream import build_media_stream_twiml

        state["answered_webhook_at"] = datetime.now(UTC).isoformat()
        await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
        session_token = create_media_session_token(
            secret=settings.session_secret, call_session_id=call_session_id, workspace_id=workspace_id,
            twilio_call_sid=form.get("CallSid", ""), redis_state_token=token,
        )
        ws_url = f"{settings.effective_media_stream_ws_base_url.rstrip('/')}/api/v1/live-call/ws/twilio/media/{session_token}"
        return build_media_stream_twiml(ws_url)

    async with workspace_scoped_session(workspace_id) as db:
        session_result = await db.execute(select(CallSession).where(CallSession.id == call_session_id).with_for_update())
        call_session = session_result.scalar_one_or_none()
        if call_session is None or call_session.status not in {"queued", "dialing", "ringing", "in_progress"}:
            return _twiml_hangup_only()
        greeting = state["recent_turns"][0]["text"]
        if state.get("greeted"):
            if state.get("greeting_content"):
                return _twiml_speak_and_record(
                    state["greeting_kind"], state["greeting_content"], action_url=recording_url,
                )
            return _twiml_speak_and_record("say", greeting, action_url=recording_url)
        await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="agent", text=greeting)
        call_session.status = "in_progress"
        call_session.answered_at = call_session.answered_at or datetime.now(UTC)
        state["greeted"] = True
        await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)

    # Normally already synthesized during dialing (start_live_test_call) —
    # this only re-synthesizes as a defensive fallback (e.g. redis state
    # written by an older code path mid-deploy).
    greeting_kind = state.get("greeting_kind")
    greeting_content = state.get("greeting_content")
    if greeting_kind and greeting_content:
        kind, content = greeting_kind, greeting_content
    else:
        kind, content = await _speak(greeting, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
        state.update(greeting_kind=kind, greeting_content=content)
        await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
    return _twiml_speak_and_record(kind, content, action_url=recording_url)


async def handle_recording_webhook(*, token: str, form: dict[str, str], signature: str | None, settings: Settings, redis: Any) -> str:
    """Handles every turn after the greeting: downloads what <Record> just
    captured, transcribes it via Sarvam STT, gets the next reply, and either
    continues (speak + record again) or ends the call (speak + hangup).

    Instrumented (CallLatencyMetric, is_simulated=False) as the real-time
    migration's Phase 1 baseline — see docs/REALTIME_VOICE_MIGRATION_AUDIT.md.
    Every stage here is a blocking, sequential network round-trip; this is
    exactly what real numbers from this instrumentation quantify,
    turn_total_backend most of all."""
    turn_t0 = time.perf_counter()
    _, _, recording_url, closing_grace_url = _webhook_urls(settings, token)
    if not signature or not validate_twilio_signature(auth_token=settings.twilio_auth_token, url=recording_url, params=form, signature=signature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Twilio signature")

    raw = await redis.get(_redis_key(token))
    if raw is None:
        return _twiml_speak_and_hangup("say", "This test session has expired. Goodbye.")

    state = json.loads(raw)
    workspace_id = uuid.UUID(state["workspace_id"])
    call_session_id = uuid.UUID(state["call_session_id"])
    language_code = state.get("language_code", FALLBACK_LANGUAGE)

    twilio_recording_url = form.get("RecordingUrl") or ""
    speech_result = ""
    stt_metadata: dict = {}
    fetch_recording_ms: int | None = None
    stt_transcribe_ms: int | None = None
    stt = transcript = None
    audio_status = "recording_missing"
    if twilio_recording_url:
        try:
            audio_status = "recording_fetch_failed"
            t0 = time.perf_counter()
            audio_bytes = await fetch_recording(
                account_sid=settings.twilio_account_sid, auth_token=settings.twilio_auth_token, recording_url=twilio_recording_url
            )
            fetch_recording_ms = int((time.perf_counter() - t0) * 1000)
            audio_status = "audio_invalid"
            from app.modules.live_call.audio_quality import prepare_recording
            stt_audio, audio_rms = prepare_recording(audio_bytes)
            stt_metadata["stt_audio_rms"] = audio_rms
            if audio_rms < 8.0:
                audio_status = "silence"
            else:
                audio_status = "stt_failed"
                t0 = time.perf_counter()
                stt = SarvamSTT(api_key=settings.sarvam_api_key or settings.sarvam_tts_api_key)
                stt_options = {"mode": "transcribe"} if state.get("language_profile") in {"te-IN", "hi-IN", "en-IN"} else {}
                transcript = await stt.transcribe(audio_bytes=stt_audio, language_code=language_code, **stt_options)
                stt_transcribe_ms = int((time.perf_counter() - t0) * 1000)
                raw_text = transcript.text.strip()
                if not is_hallucinatory_transcript(raw_text):
                    speech_result = raw_text
                audio_status = "recognized" if speech_result else "unrecognized"
                stt_metadata.update({
                    "stt_detected_language_code": transcript.detected_language_code,
                    "stt_language_probability": transcript.language_probability,
                    "stt_requested_language_code": language_code,
                })
        except Exception as exc:  # failure is distinct from a silent customer
            elapsed = int((time.perf_counter() - t0) * 1000)
            if audio_status == "stt_failed":
                stt_transcribe_ms = elapsed
                stt_metadata["provider_http_status"] = getattr(stt, "failure_status", None)
            elif audio_status == "recording_fetch_failed":
                fetch_recording_ms = elapsed
            stt_metadata["failure_type"] = type(exc).__name__
            logger.warning("Audio input failed for call %s at %s (%s)", call_session_id, audio_status, type(exc).__name__)

    # A caller may hang up while we wait for the media/transcription. Do
    # not resurrect Redis state or run business tools for an ended session.
    if await _call_has_ended(redis, token):
        return _twiml_hangup_only()
    async with workspace_scoped_session(workspace_id) as db:
        active_session = (await db.execute(select(CallSession).where(CallSession.id == call_session_id))).scalar_one_or_none()
        if active_session is None or active_session.status != "in_progress":
            return _twiml_hangup_only()
        if fetch_recording_ms is not None:
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="twilio_recording_fetch", duration_ms=fetch_recording_ms, provider="twilio")
        if stt_transcribe_ms is not None:
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="stt_transcribe", duration_ms=stt_transcribe_ms, provider=getattr(transcript, "provider", None))

        db.add(CallEvent(
            workspace_id=workspace_id, call_session_id=call_session_id, event_type="audio_input_diagnostic",
            payload={"status": audio_status, "peak_rms": stt_metadata.get("stt_audio_rms"),
                     "language_code": language_code, "failure_type": stt_metadata.get("failure_type"),
                     "provider_http_status": stt_metadata.get("provider_http_status")},
        ))
        if not speech_result:
            technical_failure = audio_status != "silence"
            state["audio_failure_seen"] = state.get("audio_failure_seen", False) or technical_failure
            silence_count = state.get("silence_count", 0) + 1
            state["silence_count"] = silence_count
            if silence_count <= 2:
                logger.info(
                    "No speech detected for call %s (attempt %d/2). Re-prompting user in %s.",
                    call_session_id, silence_count, language_code,
                )
                reprompt = _audio_problem_message(language_code, closing=False) if technical_failure else _silence_reprompt(language_code, silence_count)
                state["recent_turns"].append({"speaker": "agent", "text": reprompt})
                state["agent_turns"] += 1
                await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="agent", text=reprompt)
                await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
                t0 = time.perf_counter()
                kind, content = await _speak(
                    reprompt, language_code=language_code, settings=settings, redis=redis,
                    speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0),
                )
                await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="tts_synthesize", duration_ms=int((time.perf_counter() - t0) * 1000), provider=select_tts_provider(settings))
                await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="turn_total_backend", duration_ms=int((time.perf_counter() - turn_t0) * 1000))
                return _twiml_speak_and_record(kind, content, action_url=recording_url)

            # Silence exceeded 2 retries -> finalize call gracefully
            failed_audio = state.get("audio_failure_seen", False)
            closing = _audio_problem_message(language_code, closing=True) if failed_audio else _silence_closing(language_code)
            await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="agent", text=closing)
            await _finalize_call(
                db, workspace_id=workspace_id, call_session_id=call_session_id,
                call_status="failed" if failed_audio else "abandoned", end_reason="audio_input_failed" if failed_audio else "timeout", had_exchange=state["agent_turns"] > 1,
                language_code=language_code, settings=settings,
            )
            await redis.delete(_redis_key(token))
            kind, content = await _speak(closing, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
            return _twiml_speak_and_hangup(kind, content)

        # Reset silence counter on valid speech
        state["silence_count"] = 0
        state["audio_failure_seen"] = False

        await _persist_turn(
            db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="customer",
            text=speech_result, metadata=stt_metadata,
        )

        # Everything from here down — field extraction, knowledge retrieval,
        # next-action planning, response generation — is the shared engine,
        # the exact same code path services/voice-worker uses for Test Lab
        # calls. This module only handles Twilio transport and persistence,
        # never conversation reasoning itself.
        call_session = active_session
        conversation_state = dict(call_session.state) if call_session is not None and call_session.state else {}
        if not conversation_state.get("objective") and state.get("objective"):
            conversation_state["objective"] = state["objective"]
        for ctx_key in ("customer_name", "business_identity", "calling_reason", "service_name"):
            if not conversation_state.get(ctx_key) and state.get(ctx_key):
                conversation_state[ctx_key] = state[ctx_key]
        policy_snapshot = ConversationPolicySnapshot(**state.get("policy", {}))

        result = await process_turn(
            db, workspace_id=workspace_id, call_session_id=call_session_id, state=conversation_state,
            customer_utterance=speech_result, conversation_policy=policy_snapshot,
            agent_id=call_session.agent_id if call_session else None,
            business_identity=state.get("business_identity", ""), recent_turns=state.get("recent_turns", [])[-6:],
            engine_mode=settings.conversation_engine_mode, response_mode=settings.llm_response_mode,
            check_availability=lambda slot: _slot_available(db, workspace_id, slot),
        )
        # jkr_conversation's own internal stage breakdown (domain_vocabulary,
        # extraction, planning, rag if it ran, generation) — process_turn
        # already measures this; just persisting it here, for free.
        for stage, duration_ms in result.latency_ms.items():
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage=f"engine_{stage}", duration_ms=duration_ms, provider="jkr_conversation")

        if await _call_has_ended(redis, token):
            return _twiml_hangup_only()
        tool_failed = await _execute_tool_calls(
            db, workspace_id=workspace_id, call_session_id=call_session_id, call_session=call_session, result=result,
        )

        if call_session is not None:
            call_session.state = result.state

        if state.get("reserved_seconds"):
            result.state["reserved_seconds"] = state["reserved_seconds"]
        if result.state.get("language"):
            state["language_profile"] = result.state["language"]
            language_code = state["language_code"] = _sarvam_language_code(state["language_profile"])
        reply = _spoken_tool_reply(result, tool_failed, language_code)
        # live_call has no real warm-transfer capability yet, so a human-
        # handoff decision closes the call here too — unlike Test Lab, which
        # keeps the session open after an acknowledged handoff.
        force_close = result.call_should_end or result.planner_action == "HUMAN_HANDOFF"

        # Mid-call coin balance guard: if coins run out, close gracefully
        from app.modules.coins.service import get_or_create_wallet
        wallet = await get_or_create_wallet(db, workspace_id=workspace_id)
        now_ts = datetime.now(UTC)
        elapsed_s = int((now_ts - call_session.answered_at).total_seconds()) if call_session and call_session.answered_at else 0
        if state.get("reserved_seconds", wallet.balance_coins) <= elapsed_s:
            logger.info("Balance exhausted mid-call for session %s (balance: %s, elapsed: %ss)", call_session_id, wallet.balance_coins, elapsed_s)
            reply = "Your account balance has run out. Thank you for speaking with us. Goodbye."
            force_close = True
            state["pending_end_reason"] = "balance_exhausted"

        state["recent_turns"].append({"speaker": "customer", "text": speech_result})
        state["recent_turns"].append({"speaker": "agent", "text": reply})
        state["agent_turns"] += 1
        await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="agent", text=reply)

        if force_close:
            # Never finalize the instant a closing is decided — the closing
            # audio must fully play, then a short grace window gives the
            # customer a real chance to speak before the call actually ends
            # (this is the direct fix for the abrupt-hangup bug: previously
            # this hung up immediately after speaking, so a customer reply
            # captured nothing). handle_closing_grace_webhook does the real
            # finalize (on silence) or resumes the conversation (on speech).
            if state.get("pending_end_reason") != "balance_exhausted":
                state["pending_end_reason"] = _end_reason_for(result)
            await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
            t0 = time.perf_counter()
            kind, content = await _speak(reply, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="tts_synthesize", duration_ms=int((time.perf_counter() - t0) * 1000), provider=select_tts_provider(settings))
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="turn_total_backend", duration_ms=int((time.perf_counter() - turn_t0) * 1000))
            return _twiml_speak_then_grace_listen(kind, content, action_url=closing_grace_url)

        await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
        t0 = time.perf_counter()
        kind, content = await _speak(reply, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
        await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="tts_synthesize", duration_ms=int((time.perf_counter() - t0) * 1000), provider=select_tts_provider(settings))
        await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage="turn_total_backend", duration_ms=int((time.perf_counter() - turn_t0) * 1000))
        return _twiml_speak_and_record(kind, content, action_url=recording_url)


async def handle_closing_grace_webhook(*, token: str, form: dict[str, str], signature: str | None, settings: Settings, redis: Any) -> str:
    """Handles what happened during the short listening window after a
    closing line played. Silence means the call genuinely ends now — the
    closing already played in full, so this is the real finalize. Real
    speech means the customer had more to say: for a do-not-call/wrong-
    number closing, that never resumes the conversation (same "the LLM
    can't override do-not-call" guarantee extended to this mechanism — it's
    acknowledged, but the call still ends); for every other closing reason,
    it's fed back through process_turn on a reopened conversation state,
    exactly like any other turn, and may itself end in another closing
    (handled by recursing into this same grace flow again)."""
    _, _, recording_url, closing_grace_url = _webhook_urls(settings, token)
    if not signature or not validate_twilio_signature(auth_token=settings.twilio_auth_token, url=closing_grace_url, params=form, signature=signature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Twilio signature")

    raw = await redis.get(_redis_key(token))
    if raw is None:
        return _twiml_hangup_only()

    state = json.loads(raw)
    workspace_id = uuid.UUID(state["workspace_id"])
    call_session_id = uuid.UUID(state["call_session_id"])
    language_code = state.get("language_code", FALLBACK_LANGUAGE)

    twilio_recording_url = form.get("RecordingUrl") or ""

    speech_result = ""
    stt_metadata: dict = {}
    audio_status = "recording_missing"
    if twilio_recording_url:
        try:
            audio_status = "recording_fetch_failed"
            audio_bytes = await fetch_recording(
                account_sid=settings.twilio_account_sid, auth_token=settings.twilio_auth_token, recording_url=twilio_recording_url
            )
            audio_status = "audio_invalid"
            from app.modules.live_call.audio_quality import prepare_recording
            stt_audio, audio_rms = prepare_recording(audio_bytes)
            stt_metadata["stt_audio_rms"] = audio_rms
            if audio_rms < 8.0:
                audio_status = "silence"
            else:
                audio_status = "stt_failed"
                stt = SarvamSTT(api_key=settings.sarvam_api_key or settings.sarvam_tts_api_key)
                stt_options = {"mode": "transcribe"} if state.get("language_profile") in {"te-IN", "hi-IN", "en-IN"} else {}
                transcript = await stt.transcribe(audio_bytes=stt_audio, language_code=language_code, **stt_options)
                raw_text = transcript.text.strip()
                if not is_hallucinatory_transcript(raw_text):
                    speech_result = raw_text
                audio_status = "recognized" if speech_result else "unrecognized"
                stt_metadata.update({
                    "stt_detected_language_code": transcript.detected_language_code,
                    "stt_language_probability": transcript.language_probability,
                    "stt_requested_language_code": language_code,
                })
        except Exception as exc:
            stt_metadata["failure_type"] = type(exc).__name__
            logger.warning("Closing grace audio input failed for call %s at %s (%s)", call_session_id, audio_status, type(exc).__name__)

    if await _call_has_ended(redis, token):
        return _twiml_hangup_only()
    async with workspace_scoped_session(workspace_id) as db:
        active_session = (await db.execute(select(CallSession).where(CallSession.id == call_session_id))).scalar_one_or_none()
        if active_session is None or active_session.status != "in_progress":
            return _twiml_hangup_only()
        db.add(CallEvent(
            workspace_id=workspace_id, call_session_id=call_session_id, event_type="audio_input_diagnostic",
            payload={"status": audio_status, "peak_rms": stt_metadata.get("stt_audio_rms"),
                     "language_code": language_code, "failure_type": stt_metadata.get("failure_type"),
                     "provider_http_status": stt_metadata.get("provider_http_status")},
        ))
        if not speech_result:
            # Closing already played. End gracefully on silence or technical
            # input failure; the diagnostic distinguishes the two outcomes.
            await _finalize_call(
                db, workspace_id=workspace_id, call_session_id=call_session_id, call_status="completed",
                end_reason=state.get("pending_end_reason", "completed"), had_exchange=True, language_code=language_code,
                settings=settings,
            )
            await redis.delete(_redis_key(token))
            return _twiml_hangup_only()

        call_session = active_session
        conversation_state = dict(call_session.state) if call_session is not None and call_session.state else {}

        await _persist_turn(
            db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="customer",
            text=speech_result, metadata=stt_metadata,
        )

        if conversation_state.get("do_not_call") or conversation_state.get("wrong_number"):
            # Compliance-critical: speaking up during the grace window after
            # a do-not-call/wrong-number closing never undoes it.
            await _finalize_call(
                db, workspace_id=workspace_id, call_session_id=call_session_id, call_status="completed",
                end_reason=state.get("pending_end_reason", "completed"), had_exchange=True, language_code=language_code,
                settings=settings,
            )
            await redis.delete(_redis_key(token))
            return _twiml_hangup_only()

        # A genuine resume — reopen the conversation state and feed this
        # utterance back through the shared engine like any other turn.
        conversation_state = _reopen_conversation_state(conversation_state)
        policy_snapshot = ConversationPolicySnapshot(**state.get("policy", {}))

        result = await process_turn(
            db, workspace_id=workspace_id, call_session_id=call_session_id, state=conversation_state,
            customer_utterance=speech_result, conversation_policy=policy_snapshot,
            agent_id=call_session.agent_id if call_session else None,
            business_identity=state.get("business_identity", ""), recent_turns=state.get("recent_turns", [])[-6:],
            engine_mode=settings.conversation_engine_mode, response_mode=settings.llm_response_mode,
            check_availability=lambda slot: _slot_available(db, workspace_id, slot),
        )
        # jkr_conversation's own internal stage breakdown (domain_vocabulary,
        # extraction, planning, rag if it ran, generation) — process_turn
        # already measures this; just persisting it here, for free.
        for stage, duration_ms in result.latency_ms.items():
            await _record_latency(db, workspace_id=workspace_id, call_session_id=call_session_id, stage=f"engine_{stage}", duration_ms=duration_ms, provider="jkr_conversation")

        if await _call_has_ended(redis, token):
            return _twiml_hangup_only()
        tool_failed = await _execute_tool_calls(
            db, workspace_id=workspace_id, call_session_id=call_session_id, call_session=call_session, result=result,
        )

        if call_session is not None:
            call_session.state = result.state

        if state.get("reserved_seconds"):
            result.state["reserved_seconds"] = state["reserved_seconds"]
        if result.state.get("language"):
            state["language_profile"] = result.state["language"]
            language_code = state["language_code"] = _sarvam_language_code(state["language_profile"])
        reply = _spoken_tool_reply(result, tool_failed, language_code)
        state["recent_turns"].append({"speaker": "customer", "text": speech_result})
        state["recent_turns"].append({"speaker": "agent", "text": reply})
        state["agent_turns"] += 1
        await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id, state=state, speaker="agent", text=reply)

        force_close = result.call_should_end or result.planner_action == "HUMAN_HANDOFF"
        if force_close:
            state["pending_end_reason"] = _end_reason_for(result)
            await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
            kind, content = await _speak(reply, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
            return _twiml_speak_then_grace_listen(kind, content, action_url=closing_grace_url)

        await redis.set(_redis_key(token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)
        kind, content = await _speak(reply, language_code=language_code, settings=settings, redis=redis, speaker=state.get("tts_speaker"), pace=state.get("tts_pace", 1.0))
        return _twiml_speak_and_record(kind, content, action_url=recording_url)


async def handle_status_webhook(*, token: str, form: dict[str, str], signature: str | None, settings: Settings, redis: Any) -> None:
    """Closes out the call record for outcomes the earlier webhooks never see
    at all — no-answer/busy/failed/the customer hanging up before Twilio ever
    reaches <Record>. A completed call is normally already finalized by
    handle_recording_webhook/handle_closing_grace_webhook, so the "completed"
    branch below is a no-op then (guarded by _finalize_call's own idempotency
    check) — it only does real work if Twilio's "completed" status fires
    without ever reaching those webhooks (e.g. the customer hangs up their
    phone entirely during the grace window instead of staying silent or
    speaking), which would otherwise leave that session stuck in_progress
    forever."""
    _, status_callback_url, _recording_url, _closing_grace_url = _webhook_urls(settings, token)
    if not signature or not validate_twilio_signature(auth_token=settings.twilio_auth_token, url=status_callback_url, params=form, signature=signature):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid Twilio signature")

    call_status = form.get("CallStatus", "")
    raw = await redis.get(_redis_key(token))
    if raw is None:
        return
    state = json.loads(raw)
    workspace_id = uuid.UUID(state["workspace_id"])
    call_session_id = uuid.UUID(state["call_session_id"])

    if call_status in {"in-progress", "ringing", "queued"}:
        return

    # Stop a deferred recording worker without deleting the call-state
    # snapshot until DB finalization succeeds (a status retry can recover).
    if settings.twilio_voice_transport != "media_stream":
        await redis.set(_ended_redis_key(token), "1", ex=REDIS_TTL_SECONDS)
    if call_status == "completed":
        provider_dur_raw = form.get("CallDuration")
        provider_duration = int(provider_dur_raw) if provider_dur_raw and provider_dur_raw.isdigit() else None
        async with workspace_scoped_session(workspace_id) as db:
            if state.get("deferred_processing_failed"):
                db.add(CallEvent(
                    workspace_id=workspace_id, call_session_id=call_session_id,
                    event_type="audio_input_diagnostic", payload={"status": "turn_processing_failed"},
                ))
            await _finalize_call(
                db, workspace_id=workspace_id, call_session_id=call_session_id, call_status="failed" if state.get("audio_failure_seen") else "completed",
                end_reason="audio_input_failed" if state.get("audio_failure_seen") else state.get("pending_end_reason", "completed"), had_exchange=state["agent_turns"] > 1,
                language_code=state.get("language_code", FALLBACK_LANGUAGE), settings=settings,
                provider_duration=provider_duration,
            )
        await redis.delete(_redis_key(token))
        return

    status_and_reason = {
        "no-answer": ("no_answer", "timeout"),
        "busy": ("busy", "error"),
        "failed": ("failed", "error"),
        "canceled": ("failed", "error"),
    }.get(call_status, ("failed", "error"))

    async with workspace_scoped_session(workspace_id) as db:
        await _finalize_call(
            db, workspace_id=workspace_id, call_session_id=call_session_id,
            call_status=status_and_reason[0], end_reason=status_and_reason[1], had_exchange=state["agent_turns"] > 1,
            language_code=state.get("language_code", FALLBACK_LANGUAGE), settings=settings,
        )
    await redis.delete(_redis_key(token))

