from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from jkr_conversation.engine import process_turn
from jkr_conversation.language import get_language_profile
from jkr_conversation.schemas import ConversationPolicySnapshot
from jkr_conversation.state import new_conversation_state
from jkr_db.models.agents import Agent, AgentVersion, ConversationPolicy, VoicePersona
from jkr_db.models.calls import CallEvent, CallParticipant, CallSession, CallTranscript, CallTurn
from app.modules.coins.service import check_call_allowed, deduct_call_coins, reserve_call
from jkr_db.models.contacts import Contact
from jkr_db.models.tenancy import Workspace
from jkr_db.session import get_engine, workspace_scoped_session
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.rate_limit import rate_limit
from app.modules.live_call.audio_quality import support_opening
from app.modules.live_call.service import (
    _execute_tool_calls, _sarvam_language_code, _slot_available, _speak, _spoken_tool_reply,
)

logger = logging.getLogger("jkr_api.widget")

router = APIRouter(prefix="/widget", tags=["widget"])


class WidgetConfigResponse(BaseModel):
    agent_id: str
    name: str
    business_identity: str
    primary_language: str
    supported_languages: list[str]
    greeting_text: str
    primary_objective: str
    theme_color: str = "#4f46e5"
    position: str = "bottom-right"
    launcher_text: str = "Talk to AI Assistant"
    allow_voice: bool = True


_widget_session_limit = rate_limit("widget_session", max_requests=15, window_seconds=60)
_widget_message_limit = rate_limit("widget_message", max_requests=30, window_seconds=60)


class StartWidgetSessionRequest(BaseModel):
    agent_id: uuid.UUID
    visitor_name: str | None = Field(default="Website Visitor", max_length=120)
    visitor_phone: str | None = Field(default=None, max_length=24)
    language: str | None = None

    @field_validator("visitor_phone")
    @classmethod
    def validate_phone(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        from jkr_db.phone import normalize_e164
        try:
            return normalize_e164(v.strip())
        except Exception as exc:
            raise ValueError("Enter a valid phone number with country code (e.g. +919876543210).") from exc


class StartWidgetSessionResponse(BaseModel):
    session_id: str
    agent_name: str
    business_identity: str
    greeting: str
    language: str
    theme_color: str = "#4f46e5"


class WidgetMessageRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    language: str | None = None


class WidgetMessageResponse(BaseModel):
    reply_text: str
    audio_url: str | None = None
    turn_ref: str
    session_status: str = "in_progress"
    appointment_booked: bool = False
    tools_executed: list[str] = []


def _widget_greeting(agent: Agent, version: AgentVersion | None, business: str, profile: str) -> str:
    if version and version.greeting_text and profile == agent.primary_language:
        return version.greeting_text.replace("{business}", business).replace("{business_identity}", business).strip()
    return support_opening(business, profile)


async def _route(public_id: uuid.UUID, *, agent: bool = False) -> uuid.UUID:
    """Resolve a single unguessable ID to a tenant, never read a tenant row unscoped."""
    kind = "agent" if agent else "session"
    async with AsyncSession(get_engine()) as db:
        await db.execute(text(f"SELECT set_config('app.widget_{kind}_id', :value, true)"), {"value": str(public_id)})
        workspace_id = await db.scalar(
            text(f"SELECT workspace_id FROM public.widget_{kind}_routes WHERE id = :key"), {"key": public_id},
        )
    if not workspace_id:
        raise HTTPException(404, "Agent not found" if agent else "Widget session not found")
    return workspace_id


async def _published(db: AsyncSession, workspace_id: uuid.UUID, agent_id: uuid.UUID):
    row = (await db.execute(
        select(Agent, AgentVersion).join(AgentVersion, AgentVersion.id == Agent.published_version_id).where(
            Agent.workspace_id == workspace_id, Agent.id == agent_id, Agent.status == "active",
            AgentVersion.workspace_id == workspace_id, AgentVersion.agent_id == agent_id,
            AgentVersion.status == "published",
        )
    )).one_or_none()
    if not row:
        raise HTTPException(404, "Agent not found")
    return row


async def _locked_widget(db: AsyncSession, workspace_id: uuid.UUID, session_id: uuid.UUID) -> CallSession:
    call = await db.scalar(select(CallSession).where(
        CallSession.id == session_id, CallSession.workspace_id == workspace_id, CallSession.direction == "inbound",
    ).with_for_update())
    if not call or (call.state or {}).get("web_widget_session") is not True:
        raise HTTPException(404, "Widget session not found")
    return call


@router.get("/config/{agent_id}", response_model=WidgetConfigResponse)
async def get_widget_config(agent_id: uuid.UUID) -> WidgetConfigResponse:
    """Public endpoint to fetch widget configuration for embedding on any site."""
    workspace_id = await _route(agent_id, agent=True)
    async with workspace_scoped_session(workspace_id) as session:
        agent, version = await _published(session, workspace_id, agent_id)
        biz_name = (agent.business_identity or "").strip() or agent.name
        greeting = _widget_greeting(agent, version, biz_name, agent.primary_language or "te-IN")

        return WidgetConfigResponse(
            agent_id=str(agent.id),
            name=agent.name,
            business_identity=biz_name,
            primary_language=agent.primary_language or "te-IN",
            supported_languages=["te-IN", "te-en-IN", "hi-IN", "hi-en-IN", "en-IN"],
            greeting_text=greeting,
            primary_objective=version.primary_objective if version else "book_appointment",
            theme_color="#4f46e5",
            position="bottom-right",
            launcher_text=f"Chat with {agent.name}",
            allow_voice=True,
        )


@router.post("/session", response_model=StartWidgetSessionResponse, dependencies=[Depends(_widget_session_limit)])
async def start_widget_session(
    payload: StartWidgetSessionRequest,
    settings: Settings = Depends(get_settings),
) -> StartWidgetSessionResponse:
    """Public endpoint: Starts an interactive in-browser voice/chat session with coin wallet metering."""
    workspace_id = await _route(payload.agent_id, agent=True)
    async with workspace_scoped_session(workspace_id) as write_db:
        agent, version = await _published(write_db, workspace_id, payload.agent_id)
        profile = get_language_profile(payload.language or agent.primary_language or "te-IN").code
        biz_name = (agent.business_identity or "").strip() or agent.name

        conversation_state = new_conversation_state(
            objective=version.primary_objective if version else "book_appointment",
            language=profile,
        )
        conversation_state["web_widget_session"] = True
        profile_data = (version.escalation_policy or {}).get("business_profile")
        if isinstance(profile_data, dict):
            conversation_state["business_profile"] = profile_data
        conversation_state["live_real_call"] = True
        conversation_state["business_identity"] = biz_name
        conversation_state["customer_name"] = payload.visitor_name or "Website Visitor"
        conversation_state["customer_phone"] = payload.visitor_phone

        greeting_text = _widget_greeting(agent, version, biz_name, profile)

        allowed, _, reason = await check_call_allowed(write_db, workspace_id=workspace_id)
        if not allowed:
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, reason)
        conversation_state["timezone"] = await write_db.scalar(
            select(Workspace.timezone).where(Workspace.id == workspace_id)
        ) or "Asia/Kolkata"
        # Create or find contact
        contact_id = None
        if payload.visitor_phone:
            c_res = await write_db.execute(
                select(Contact).where(Contact.workspace_id == workspace_id, Contact.phone_e164 == payload.visitor_phone)
            )
            contact = c_res.scalar_one_or_none()
            if not contact:
                contact = Contact(
                    workspace_id=workspace_id,
                    full_name=payload.visitor_name or "Website Visitor",
                    phone_e164=payload.visitor_phone,
                )
                write_db.add(contact)
                await write_db.flush()
            contact_id = contact.id

        # Create CallSession
        call_session = CallSession(
            workspace_id=workspace_id,
            direction="inbound",
            status="in_progress",
            agent_id=agent.id,
            agent_version_id=version.id if version else None,
            contact_id=contact_id,
            idempotency_key=f"widget-{uuid.uuid4()}",
            language=profile,
            state=conversation_state,
            started_at=datetime.now(UTC),
            answered_at=None,
            is_mock=False,
            disclosure_confirmed=True,
        )
        write_db.add(call_session)
        await write_db.flush()
        session_id = call_session.id

        # Initial Agent Greeting Turn
        write_db.add(
            CallTurn(
                workspace_id=workspace_id,
                call_session_id=session_id,
                turn_ref="turn-0",
                sequence_index=0,
                speaker="agent",
                text=greeting_text,
                language=profile,
                is_interrupted=False,
                started_at=datetime.now(UTC),
                ended_at=datetime.now(UTC),
            )
        )
        write_db.add(
            CallEvent(
                workspace_id=workspace_id,
                call_session_id=session_id,
                event_type="call_started",
                payload={"web_widget": True, "agent_name": agent.name},
            )
        )
        await write_db.flush()

    return StartWidgetSessionResponse(
        session_id=str(session_id),
        agent_name=agent.name,
        business_identity=biz_name,
        greeting=greeting_text,
        language=profile,
        theme_color="#4f46e5",
    )


@router.post("/session/{session_id}/message", response_model=WidgetMessageResponse, dependencies=[Depends(_widget_message_limit)])
async def send_widget_message(
    session_id: uuid.UUID,
    payload: WidgetMessageRequest,
    settings: Settings = Depends(get_settings),
) -> WidgetMessageResponse:
    """Processes a user message from the embeddable widget, meters coins, returns reply and audio."""
    from jkr_messaging import get_redis

    workspace_id = await _route(session_id)
    async with workspace_scoped_session(workspace_id) as write_db:
        call_sess = await _locked_widget(write_db, workspace_id, session_id)
        if call_sess.status != "in_progress":
            raise HTTPException(status.HTTP_409_CONFLICT, "This widget session has ended.")
        agent_id = call_sess.agent_id
        _, version = await _published(write_db, workspace_id, agent_id)
        if version.id != call_sess.agent_version_id:
            await _finish_widget(write_db, call_sess, datetime.now(UTC))
            return WidgetMessageResponse(
                reply_text="This assistant has changed. Start a new session.", turn_ref="agent-updated",
                session_status="completed",
            )
        now = datetime.now(UTC)
        reserved = await reserve_call(write_db, workspace_id=workspace_id, call_id=session_id)
        if call_sess.answered_at is None:
            call_sess.answered_at = now
        if (now - call_sess.answered_at).total_seconds() >= reserved:
            await _finish_widget(write_db, call_sess, now)
            return WidgetMessageResponse(
                reply_text="This session has reached its time limit.", turn_ref="time-limit",
                session_status="completed",
            )

        t_res = await write_db.execute(
            select(CallTurn).where(CallTurn.call_session_id == session_id).order_by(CallTurn.sequence_index)
        )
        turns = list(t_res.scalars().all())
        sequence_index = len(turns)

        now = datetime.now(UTC)
        user_turn_ref = f"turn-{sequence_index}"
        write_db.add(
            CallTurn(
                workspace_id=workspace_id,
                call_session_id=session_id,
                turn_ref=user_turn_ref,
                sequence_index=sequence_index,
                speaker="customer",
                text=payload.message,
                language=call_sess.language,
                is_interrupted=False,
                started_at=now,
                ended_at=now,
            )
        )
        await write_db.flush()

        # Load conversation policy if exists
        policy_res = await write_db.execute(
            select(ConversationPolicy).where(
                ConversationPolicy.workspace_id == workspace_id,
                ConversationPolicy.agent_version_id == version.id,
            )
        )
        policy_row = policy_res.scalars().first()
        policy_snapshot = (
            ConversationPolicySnapshot(
                max_response_sentences=policy_row.max_response_sentences,
                human_transfer_enabled=policy_row.human_transfer_enabled,
                do_not_call_behavior=policy_row.do_not_call_behavior,
                wrong_number_behavior=policy_row.wrong_number_behavior,
                clarification_behavior=policy_row.clarification_behavior,
                confirmation_behavior=policy_row.confirmation_behavior,
            )
            if policy_row
            else ConversationPolicySnapshot()
        )

        state = dict(call_sess.state or {})
        recent_turns = [
            {"speaker": t.speaker, "text": t.text}
            for t in turns[-6:]
        ]
        recent_turns.append({"speaker": "customer", "text": payload.message})

        result = await process_turn(
            write_db,
            workspace_id=workspace_id,
            call_session_id=session_id,
            state=state,
            customer_utterance=payload.message,
            conversation_policy=policy_snapshot,
            agent_id=agent_id,
            business_identity=state.get("business_identity", ""),
            recent_turns=recent_turns,
            engine_mode=settings.conversation_engine_mode,
            response_mode=settings.llm_response_mode,
            check_availability=lambda slot: _slot_available(write_db, workspace_id, slot),
        )

        failed = await _execute_tool_calls(
            write_db, workspace_id=workspace_id, call_session_id=session_id,
            call_session=call_sess, result=result,
        )
        reply_text = _spoken_tool_reply(result, failed, call_sess.language)
        tools_executed_names = list(result.state.get("tool_results", {}))
        appointment_booked = not failed and "book_appointment" in tools_executed_names

        agent_turn_ref = f"turn-{sequence_index + 1}"
        write_db.add(
            CallTurn(
                workspace_id=workspace_id,
                call_session_id=session_id,
                turn_ref=agent_turn_ref,
                sequence_index=sequence_index + 1,
                speaker="agent",
                text=reply_text,
                language=call_sess.language,
                is_interrupted=False,
                started_at=now,
                ended_at=now,
            )
        )

        call_sess.state = result.state
        await write_db.flush()
        finished_at = datetime.now(UTC)
        if result.call_should_end or (finished_at - call_sess.answered_at).total_seconds() >= reserved:
            await _finish_widget(write_db, call_sess, finished_at)

    # Generate Sarvam TTS Audio for spoken playback in widget
    audio_url = None
    try:
        kind, play_target = await _speak(
            reply_text,
            language_code=_sarvam_language_code(call_sess.language or "te-IN"),
            settings=settings,
            redis=get_redis(),
            speaker="kavitha" if "te" in (call_sess.language or "") else "shubh",
        )
        if kind == "play":
            audio_url = play_target
    except Exception as exc:
        logger.warning("Could not synthesize widget audio (%s)", type(exc).__name__)

    return WidgetMessageResponse(
        reply_text=reply_text,
        audio_url=audio_url,
        turn_ref=agent_turn_ref,
        session_status=call_sess.status,
        appointment_booked=appointment_booked,
        tools_executed=tools_executed_names,
    )


@router.post("/session/{session_id}/end")
async def end_widget_session(session_id: uuid.UUID) -> dict[str, Any]:
    """Ends the widget session and persists final transcript."""
    workspace_id = await _route(session_id)
    async with workspace_scoped_session(workspace_id) as write_db:
        call_sess = await _locked_widget(write_db, workspace_id, session_id)
        if call_sess.status == "in_progress":
            await _finish_widget(write_db, call_sess, datetime.now(UTC))
    return {"status": call_sess.status, "session_id": str(session_id), "duration_seconds": call_sess.duration_seconds}


async def _finish_widget(db: AsyncSession, call: CallSession, now: datetime) -> None:
    turns = (await db.scalars(select(CallTurn).where(
        CallTurn.workspace_id == call.workspace_id, CallTurn.call_session_id == call.id,
    ).order_by(CallTurn.sequence_index))).all()
    call.status = "completed"
    call.ended_at = now
    call.duration_seconds = 0
    if call.answered_at and any(t.speaker == "customer" for t in turns):
        # Even a single completed text exchange consumes at least one second.
        call.duration_seconds = max(1, int((now - call.answered_at).total_seconds()))
    db.add(CallTranscript(
        workspace_id=call.workspace_id, call_session_id=call.id,
        full_text="\n".join(f"[{t.speaker.upper()}]: {t.text}" for t in turns),
        language=call.language, is_final=True,
    ))
    if call.answered_at:
        await deduct_call_coins(
            db, workspace_id=call.workspace_id, call_id=call.id, duration_seconds=call.duration_seconds,
        )
    await db.flush()


class CheckInstallRequest(BaseModel):
    url: str


class CheckInstallResponse(BaseModel):
    installed: bool
    url: str
    message: str
    details: dict[str, Any] = {}


async def _check_public_page(raw_url: str) -> tuple[int, bool]:
    """Resolve and pin each hop. No proxy, private network or unchecked redirects."""
    import asyncio
    import ipaddress
    import socket

    import httpx

    url = httpx.URL(raw_url)
    for _ in range(4):
        if (url.scheme not in {"http", "https"} or not url.host or url.userinfo
                or url.port not in {None, 80, 443} or "%" in url.host):
            raise ValueError("Invalid public URL")
        addresses = await asyncio.get_running_loop().getaddrinfo(
            url.raw_host.decode("ascii"), url.port or (443 if url.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
        ips = [ipaddress.ip_address(row[4][0]) for row in addresses]
        if not ips or any(not ip.is_global or ip.is_multicast or ip.is_reserved for ip in ips):
            raise ValueError("Public web addresses only")
        # Pin to a verified address while retaining both Host and TLS
        # hostname verification. A fresh client avoids cross-host reuse.
        headers = {"Host": url.netloc.decode("ascii"), "User-Agent": "JKR-Widget-Checker/1.0",
                   "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(timeout=6.0, trust_env=False, follow_redirects=False) as client:
            async with client.stream(
                "GET", url.copy_with(host=str(ips[0])), headers=headers,
                extensions={"sni_hostname": url.raw_host.decode("ascii")},
            ) as response:
                if response.has_redirect_location:
                    url = url.join(response.headers["location"])
                    continue
                if not response.is_success or response.headers.get("content-encoding", "identity") != "identity":
                    raise ValueError("Unsupported page")
                content = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(content) + len(chunk) > 2_000_000:
                        raise ValueError("Page too large")
                    content.extend(chunk)
                return response.status_code, b"jkr-widget.js" in content
    raise ValueError("Too many redirects")


@router.post("/check-install", response_model=CheckInstallResponse)
async def check_widget_installed(payload: CheckInstallRequest) -> CheckInstallResponse:
    import asyncio
    import httpx

    target_url = payload.url.strip()
    if not target_url.startswith(("http://", "https://")):
        target_url = f"https://{target_url}"
    try:
        async with asyncio.timeout(10):
            code, installed = await _check_public_page(target_url)
    except (ValueError, OSError, httpx.HTTPError, httpx.InvalidURL):
        return CheckInstallResponse(
            installed=False, url=target_url, message="Could not verify this public website. Check its URL and try again.",
        )
    return CheckInstallResponse(
        installed=installed, url=target_url,
        message=("Widget script successfully detected on your website!" if installed
                 else "Widget script was not found. Add the script tag before the closing </body> tag."),
        details={"status_code": code, "has_script": installed},
    )
