"""Opt-in shared and dedicated ingress. Never select a tenant from caller identity."""
from __future__ import annotations

import json
from contextlib import suppress
from typing import Literal
import re
import uuid
from dataclasses import asdict, fields
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from jkr_conversation.language import get_language_profile
from jkr_conversation.schemas import ConversationPolicySnapshot
from jkr_conversation.state import new_conversation_state
from jkr_db.models.agents import Agent, AgentVersion, ConversationPolicy, VoicePersona
from jkr_db.models.calls import CallEvent, CallSession
from jkr_db.models.providers import PhoneNumber
from jkr_db.models.tenancy import Workspace
from jkr_db.session import workspace_scoped_session
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.live_providers.readiness import assess_voice_readiness
from app.live_providers.twilio_telephony import validate_twilio_signature
from app.modules.coins.service import reserve_call
from app.modules.live_call import service
from app.modules.live_call.audio_quality import support_opening
from app.modules.live_call.transport.media_tokens import create_media_session_token

REJECT = '<Response><Reject reason="rejected"/></Response>'
PATH = "/api/v1/live-call/webhooks/twilio/inbound"
E164 = r"^\+[1-9]\d{6,14}$"


class InboundRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str = Field(pattern=E164)
    workspace_id: uuid.UUID
    agent_id: uuid.UUID
    branch: str = Field(default="", max_length=100)
    # Explicit local-time windows, Monday = 0. Split overnight windows.
    hours: dict[int, list[str]]


class SharedRoute(BaseModel):
    model_config = ConfigDict(extra="forbid")
    number: str = Field(pattern=E164)
    mode: Literal["shared"]


def resolve_route(raw: str, number: str) -> InboundRoute | SharedRoute | None:
    try:
        routes = TypeAdapter(list[InboundRoute | SharedRoute]).validate_json(raw)
    except ValidationError:
        return None
    matches = [r for r in routes if r.number == number]
    return matches[0] if len(matches) == 1 else None


def is_open(route: InboundRoute, now: datetime, timezone: str) -> bool:
    try:
        local = now.astimezone(ZoneInfo(timezone))
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        return False
    open_now = False
    for day, windows in route.hours.items():
        if day not in range(7):
            return False
        for window in windows:
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)", window):
                return False
            start, end = window.split("-")
            if end <= start:
                return False
            if day == local.weekday() and start <= local.strftime("%H:%M") < end:
                open_now = True
    return open_now


def _authenticate(settings, form, signature, *, suffix=""):
    base = settings.effective_public_webhook_base_url.rstrip("/")
    if not (
        settings.twilio_auth_token and signature and settings.twilio_account_sid
        and form.get("AccountSid") == settings.twilio_account_sid
        and form.get("Direction") == "inbound"
        and re.fullmatch("CA[0-9a-fA-F]{32}", form.get("CallSid", ""))
        and validate_twilio_signature(
            auth_token=settings.twilio_auth_token, signature=signature, params=form,
            url=base + PATH + suffix,
        )
    ):
        raise HTTPException(403, "Invalid inbound webhook")
    return resolve_route(settings.twilio_inbound_routes, form.get("To", ""))


def ready(settings):
    return (settings.enable_live_calls and settings.twilio_voice_transport == "media_stream"
            and settings.effective_media_stream_ws_base_url.startswith("wss://")
            and len(settings.session_secret) >= 32 and settings.session_secret != "change_me_dev_only_session_secret")


async def answer(*, settings, form, signature, redis):
    route = _authenticate(settings, form, signature)
    if route is None or not ready(settings):
        return REJECT
    if isinstance(route, SharedRoute):
        from .reception import begin
        return await begin(settings, form, redis)
    token = uuid.uuid4().hex
    staged = False
    committed = False
    try:
        async with workspace_scoped_session(route.workspace_id) as db:
            admitted = await _admit(db, route, settings, form, token)
            if admitted is None:
                return REJECT
            if isinstance(admitted, str):
                return admitted
            xml, media_state = admitted
            staged = True
            await redis.set(service._redis_key(token), json.dumps(media_state), ex=service.REDIS_TTL_SECONDS)
        committed = True
        return xml
    except HTTPException as exc:
        if exc.status_code not in (402, 409):
            raise
        return REJECT
    except IntegrityError:
        # Global unique CallSid key also covers replays after settlement.
        return REJECT
    finally:
        if staged and not committed:
            # A failed commit cannot issue TwiML. TTL is the final cleanup
            # guard if Redis itself fails during rollback.
            with suppress(Exception):
                await redis.delete(service._redis_key(token))


async def _admit(db, route, settings, form, token, *, shared=None, language=None):
    from . import directory, reception
    from app.modules.live_call.transport.twilio_media_stream import build_media_stream_twiml

    ws, now = route.workspace_id, datetime.now(UTC)
    timezone = await db.scalar(select(Workspace.timezone).where(Workspace.id == ws))
    config = shared or await directory.load(db, ws, route.agent_id)
    if config and (not config.enabled or config.mode != ("shared" if shared else "dedicated")):
        return None
    if not is_open(route, now, timezone) or (config and not is_open(config, now, timezone)):
        if config and config.outside_hours == "message":
            return reception.message("This business is currently closed. Please call again during business hours.")
        return None
    query = (select(Agent, AgentVersion)
             .join(AgentVersion, AgentVersion.id == Agent.published_version_id)
             .where(Agent.workspace_id == ws, Agent.id == route.agent_id, Agent.status == "active",
                    AgentVersion.agent_id == Agent.id, AgentVersion.workspace_id == ws,
                    AgentVersion.status == "published"))
    if not shared:
        query = query.join(PhoneNumber, PhoneNumber.id == Agent.active_phone_number_id).where(
            PhoneNumber.workspace_id == ws, PhoneNumber.number_e164 == route.number,
            PhoneNumber.is_active.is_(True), PhoneNumber.capabilities.contains(["voice"]),
        )
    row = (await db.execute(query.with_for_update(read=True))).one_or_none()
    if row is None:
        return None
    agent, version = row
    profile = get_language_profile(language or agent.primary_language).code
    language = service._sarvam_language_code(profile)
    if assess_voice_readiness(settings, language).speech_blockers:
        return None
    sid = form["CallSid"]
    policy_row = await db.scalar(select(ConversationPolicy).where(
        ConversationPolicy.workspace_id == ws, ConversationPolicy.agent_version_id == version.id,
    ))
    policy = ConversationPolicySnapshot(**{
        f.name: getattr(policy_row, f.name) for f in fields(ConversationPolicySnapshot)
        if policy_row and hasattr(policy_row, f.name)
    })
    voice = await db.scalar(select(VoicePersona).where(
        VoicePersona.workspace_id == ws, VoicePersona.agent_version_id == version.id,
    ))
    business = config.name if config else agent.business_identity.strip()
    if not business or not agent.business_identity.strip() or policy.max_call_duration_seconds <= 0:
        return None
    state = new_conversation_state(objective=version.primary_objective, language=profile)
    state.update(live_real_call=True, inbound_call=True, business_identity=business, timezone=timezone,
                 branch=route.branch, customer_name="Customer", service_name="customer support",
                 calling_reason="incoming business enquiry")
    business_profile = (version.escalation_policy or {}).get("business_profile")
    if isinstance(business_profile, dict):
        from jkr_db.business_evidence import public_profile
        business_profile = public_profile(business_profile)
        state["business_profile"] = business_profile
    if config:
        state.update(callback_allowed=config.callback_allowed and bool(re.fullmatch(E164, form.get("From", ""))), shared_reception=bool(shared))
    call = CallSession(
        workspace_id=ws, direction="inbound", status="queued", agent_id=agent.id, agent_version_id=version.id,
        idempotency_key=f"inbound-{sid}", phone_number_id=None if shared else agent.active_phone_number_id, language=profile, state=state,
        started_at=now, is_mock=False, disclosure_confirmed=False,
    )
    db.add(call)
    await db.flush()
    reserved = await reserve_call(db, workspace_id=ws, call_id=call.id)
    limit = min(reserved, policy.max_call_duration_seconds, config.max_seconds if config else 3600)
    if config:
        state["inbound_limit_seconds"] = limit
    # Caller ID is a routing hint only. Never read prior name, appointments,
    # conversations, credentials or payment details into the conversation.
    caller = form.get("From", "")
    if re.fullmatch(E164, caller):
        contact = await service._get_or_create_contact(db, workspace_id=ws, phone_e164=caller)
        call.contact_id = contact.id
        state["customer_phone"] = caller
    call.state = {**state, "reserved_seconds": reserved}
    db.add(CallEvent(workspace_id=ws, call_session_id=call.id, event_type="call_started",
                     payload={"inbound": True, "branch": route.branch}))
    await db.flush()
    greeting = support_opening(business, profile)
    if shared and isinstance(business_profile, dict):
        catalog = (business_profile.get("services") or "").strip().rstrip(".")
        if catalog and len(catalog) <= 150:
            intro = {
                "en-IN": f"Welcome to {business}. I'm the AI assistant. We offer {catalog}. How can I help?",
                "te-IN": f"{business}కి స్వాగతం. నేను కృత్రిమ మేధ సహాయకుడిని. మా సేవలు {catalog}. ఎలా సహాయపడగలను?",
                "te-en-IN": f"{business}కి welcome అండి. నేను AI assistant ని. మా services {catalog}. ఎలా help చేయగలను?",
                "hi-IN": f"{business} में स्वागत है। मैं एआई सहायक हूँ। हमारी सेवाएँ हैं {catalog}। कैसे मदद करूँ?",
                "hi-en-IN": f"{business} में welcome है। मैं AI assistant हूँ। हमारी services हैं {catalog}। कैसे help करूँ?",
            }
            greeting = intro[profile]
    media_state = {
        "workspace_id": str(ws), "call_session_id": str(call.id),
        "language_profile": profile, "language_code": language, "business_identity": business,
        "closing_text": version.closing_text, "policy": asdict(policy),
        "service_name": state["service_name"], "calling_reason": state["calling_reason"],
        "customer_name": "Customer", "customer_phone": state.get("customer_phone"),
        "tts_speaker": service._resolve_tts_speaker(voice, provider=service.select_tts_provider(settings)),
        "tts_pace": service._resolve_tts_pace(voice), "greeted": False, "reserved_seconds": reserved,
        "recent_turns": [{"speaker": "agent", "text": greeting}], "agent_turns": 1, "next_sequence_index": 0,
        "answered_webhook_at": now.isoformat(), "inbound_expires_at": (now + timedelta(seconds=limit)).isoformat(),
    }
    signed = create_media_session_token(
        secret=settings.session_secret, call_session_id=call.id, workspace_id=ws,
        twilio_call_sid=sid, redis_state_token=token, ttl_seconds=min(60, limit),
    )
    return build_media_stream_twiml(
        settings.effective_media_stream_ws_base_url.rstrip("/") + "/api/v1/live-call/ws/twilio/media/" + signed,
    ), media_state


async def settle(*, settings, form, signature):
    route = _authenticate(settings, form, signature, suffix="/status")
    result = form.get("CallStatus")
    if not route or result not in {"completed", "busy", "failed", "no-answer", "canceled"}:
        return
    if isinstance(route, SharedRoute):
        from .reception import terminal
        return await terminal(settings, form)
    async with workspace_scoped_session(route.workspace_id) as db:
        await finalize(db, settings, form, route.workspace_id, route.agent_id)


async def finalize(db, settings, form, ws, agent_id, *, shared=False):
    result = form["CallStatus"]
    call = await db.scalar(select(CallSession).where(
        CallSession.workspace_id == ws, CallSession.direction == "inbound",
        CallSession.idempotency_key == "inbound-" + form["CallSid"],
        CallSession.agent_id == agent_id,
    ).with_for_update())
    if call is None or not (call.state or {}).get("inbound_call"):
        return
    status_and_reason = {
        "completed": ("completed", "customer_hangup"),
        "no-answer": ("no_answer", "timeout"),
        "busy": ("busy", "error"),
        "failed": ("failed", "error"),
        "canceled": ("failed", "error"),
    }.get(result, ("failed", "error"))
    provider_dur_raw = form.get("CallDuration")
    provider_duration = (
        int(provider_dur_raw)
        if result == "completed" and provider_dur_raw and provider_dur_raw.isdigit()
        else None
    )
    await service._finalize_call(
        db, workspace_id=ws, call_session_id=call.id,
        call_status=status_and_reason[0], end_reason=status_and_reason[1],
        had_exchange=False, language_code=call.language, settings=settings,
        provider_duration=None if shared else provider_duration,
    )
