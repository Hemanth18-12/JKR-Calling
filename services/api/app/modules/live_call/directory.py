"""Opt-in inbound settings and bounded matching over public names only."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from jkr_db.models.agents import Agent, AgentVersion
from jkr_db.models.audit import AuditLog
from jkr_db.models.providers import PhoneNumber
from jkr_db.models.tenancy import Workspace
from jkr_db.session import get_session
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, model_validator
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.deps import AuthContext, require_permission, workspace_db_for
from app.modules.agents.safety import detect_abusive_content

router = APIRouter()
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
WINDOW = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d-(?:(?:[01]\d|2[0-3]):[0-5]\d|24:00)", re.ASCII)


def normalize(value: str) -> str:
    # Keep vowel signs and combining marks in Telugu and Devanagari.
    folded = unicodedata.normalize("NFKC", value).casefold()
    return " ".join("".join(
        c if c.isalnum() or unicodedata.category(c).startswith("M") else " " for c in folded
    ).split())


class Incoming(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = False
    mode: Literal["shared", "dedicated"] = "shared"
    name: Name
    aliases: list[Name] = Field(default_factory=list, max_length=10)
    hours: dict[int, list[str]] = Field(default_factory=dict, max_length=7)
    max_seconds: int = Field(default=120, ge=30, le=3600, strict=True)
    outside_hours: Literal["reject", "message"] = "reject"
    callback_allowed: StrictBool = False

    @model_validator(mode="after")
    def validate_settings(self):
        seen = set()
        for label in [self.name, *self.aliases]:
            key = normalize(label)
            if (not any(c.isalpha() for c in key) or len(key.replace(" ", "")) < 2
                    or len(key.split()) > 12 or key in seen or detect_abusive_content(label)
                    or any(unicodedata.category(c)[0] not in "LMN" and c not in " .&()-,+’'/" for c in label)
                    or re.search(r"\d{7}", label)):
                raise ValueError("Use distinct public names with letters and up to 12 words.")
            seen.add(key)
        if self.enabled and not any(self.hours.values()):
            raise ValueError("Add at least one opening window.")
        for day, windows in self.hours.items():
            if day not in range(7) or len(windows) > 4:
                raise ValueError("Use Monday (0) through Sunday (6) with up to four windows per day.")
            previous = ""
            for value in sorted(windows):
                if not WINDOW.fullmatch(value) or value[:5] >= value[6:] or value[:5] < previous:
                    raise ValueError("Use non-overlapping local hours such as 09:00-18:00. Split overnight windows.")
                previous = value[6:]
        return self


@dataclass(frozen=True)
class Candidate:
    workspace_id: UUID
    agent_id: UUID
    name: str
    aliases: list[str]


def _keys(value: str) -> set[str]:
    # Either edge survives a single substitution on names of six or more characters.
    if len(value) < 5:
        return {"=" + value}
    return {"^" + value[:3], "$" + value[-3:]}


def _names(phrase: str) -> set[str]:
    # Strip request framing, never match arbitrary substrings such as "about"
    # in an unknown-business query or "Care" inside a different company.
    request = re.sub(
        r"^(?:(?:hello|hi|please|నాకు|మాకు|मुझे|हमें) )*"
        r"(?:(?:i (?:want|need|would like) to )?(?:know about|(?:enquire|inquire) about|"
        r"talk to|speak to|ask about|contact|reach|connect (?:me )?to|tell me about|"
        r"can you tell me about|i am looking for|i want|information about|about) )?",
        "", phrase,
    )
    request = re.split(
        r" (?:గురించి|గూర్చి|గురుంచి|के बारे में|के बारे मे|ke baare mein|gurinchi)(?: |$)",
        request, maxsplit=1,
    )[0].removesuffix(" please")
    return {item.replace(" ", "") for item in (phrase, request) if item}


def _matches(candidate: Candidate, spans: set[str]) -> bool:
    for label in [candidate.name, *candidate.aliases]:
        key = normalize(label).replace(" ", "")
        if key in spans:
            return True
        if len(key) < 6:
            continue
        for span in spans:
            if abs(len(span) - len(key)) <= 2 and SequenceMatcher(None, key, span).ratio() >= 0.83:
                return True
    return False


async def search(transcript: str, db: AsyncSession | None = None) -> list[Candidate]:
    """Internal signed receptionist only. No browse, wildcard or best-guess fallback."""
    if not transcript or len(transcript) > 250:
        return []
    phrase = normalize(transcript)
    if not phrase or len(phrase.split()) > 24:
        return []
    if db is None:
        async with get_session() as connection:
            return await search(transcript, db=connection)
    spans = _names(phrase)
    keys = {key for span in spans for key in _keys(span)}
    rows = await db.execute(text("SELECT * FROM public.incoming_candidates(CAST(:keys AS text[]))"),
                            {"keys": sorted(keys)})
    found = []
    for row in rows:
        if row.agent_id is None:  # database shortlist overflow
            return []
        candidate = Candidate(row.workspace_id, row.agent_id, row.name, row.aliases)
        if _matches(candidate, spans):
            found.append(candidate)
            if len(found) > 5:
                return []
    return sorted(found, key=lambda item: item.name.casefold())


async def load(db: AsyncSession, ws: UUID, agent_id: UUID) -> Incoming | None:
    # None preserves existing dedicated routes. A saved opt-out is distinct.
    raw = await db.scalar(text("""
        SELECT settings FROM public.incoming_agents
        WHERE workspace_id = :ws AND agent_id = :agent FOR SHARE
    """), {"ws": ws, "agent": agent_id})
    return Incoming.model_validate(raw) if raw is not None else None


async def _agent(db, ws, agent_id):
    agent = await db.scalar(select(Agent).where(Agent.workspace_id == ws, Agent.id == agent_id))
    if not agent:
        raise HTTPException(404, "Agent not found")
    return agent


async def _dedicated_route(db, agent, raw):
    from .inbound import InboundRoute, resolve_route

    number = await db.scalar(select(PhoneNumber.number_e164).where(
        PhoneNumber.id == agent.active_phone_number_id, PhoneNumber.workspace_id == agent.workspace_id,
        PhoneNumber.is_active.is_(True), PhoneNumber.capabilities.contains(["voice"]),
    ))
    route = resolve_route(raw, number) if number else None
    if isinstance(route, InboundRoute) and route.workspace_id == agent.workspace_id and route.agent_id == agent.id:
        return route
    return None


async def _report(db, agent: Agent, data: Incoming, settings: Settings):
    from jkr_db.models.coins import CoinWallet
    from app.live_providers.readiness import assess_voice_readiness
    from .inbound import SharedRoute, resolve_route

    ws = agent.workspace_id
    timezone = await db.scalar(select(Workspace.timezone).where(Workspace.id == ws))
    problems = []
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        problems.append("Choose a valid workspace time zone.")
    published = await db.scalar(select(AgentVersion.id).where(
        AgentVersion.workspace_id == ws, AgentVersion.agent_id == agent.id,
        AgentVersion.id == agent.published_version_id, AgentVersion.status == "published",
    ))
    if agent.status != "active" or not published or not agent.business_identity.strip():
        problems.append("Activate the agent and publish its business identity and version.")
    wallet = await db.scalar(select(CoinWallet).where(CoinWallet.workspace_id == ws))
    if not wallet or wallet.balance_coins + wallet.trial_seconds_remaining <= 0:
        problems.append("No calling time available. Check the workspace wallet.")
    elif wallet.reserved_call_id:
        problems.append("Another call is currently using this workspace wallet.")
    if len(settings.session_secret) < 32 or settings.session_secret == "change_me_dev_only_session_secret":
        problems.append("The operator must configure a secure media signing secret.")
    if assess_voice_readiness(settings, agent.primary_language.split("-")[0] + "-IN").speech_blockers:
        problems.append("The operator must configure compatible speech services for this agent.")
    if not any(data.hours.values()):
        problems.append("Add opening hours.")
    if not settings.enable_live_calls or settings.twilio_voice_transport != "media_stream":
        problems.append("Live Media Streams are disabled by the operator.")
    if not settings.effective_media_stream_ws_base_url.startswith("wss://"):
        problems.append("A secure media endpoint is required.")
    if not settings.twilio_account_sid or not settings.twilio_auth_token:
        problems.append("Twilio authentication is missing.")
    raw = settings.twilio_inbound_routes
    if data.mode == "shared":
        try:
            routes = json.loads(raw)
            configured = any(isinstance(resolve_route(raw, r["number"]), SharedRoute) for r in routes)
        except (ValueError, TypeError, KeyError):
            configured = False
        if not configured or not settings.shared_reception_enabled:
            problems.append("The operator must configure and enable shared reception.")
    elif not await _dedicated_route(db, agent, raw):
        problems.append("Assign a voice number and configure a matching dedicated route.")
    return {**data.model_dump(), "timezone": timezone, "problems": problems}


@router.get("/incoming/{agent_id}")
async def read_incoming(
    agent_id: UUID, auth: AuthContext = Depends(require_permission("agents:publish")),
    db: AsyncSession = Depends(workspace_db_for("agents:publish")),
    settings: Settings = Depends(get_settings),
):
    agent = await _agent(db, auth.workspace_id, agent_id)
    data = await load(db, auth.workspace_id, agent_id)
    if not data:
        name = (agent.business_identity.strip() or agent.name.strip())[:100]
        legacy = await _dedicated_route(db, agent, settings.twilio_inbound_routes)
        if legacy:
            data = Incoming.model_construct(name=name, enabled=True, mode="dedicated", hours=legacy.hours)
            result = await _report(db, agent, data, settings)
            result["problems"].append(
                "A dedicated operator route exists. Saving limits its hours and duration. "
                "Disabling incoming calls or switching to shared stops that dedicated route."
            )
            return result
        data = Incoming.model_construct(name=name)
    return await _report(db, agent, data, settings)


@router.put("/incoming/{agent_id}")
async def save_incoming(
    agent_id: UUID, payload: Incoming, auth: AuthContext = Depends(require_permission("agents:publish")),
    db: AsyncSession = Depends(workspace_db_for("agents:publish")),
    settings: Settings = Depends(get_settings),
):
    ws = auth.workspace_id
    agent = await _agent(db, ws, agent_id)
    keys = {key for label in [payload.name, *payload.aliases]
            for key in _keys(normalize(label).replace(" ", ""))}
    await db.execute(text("""
        INSERT INTO public.incoming_agents(workspace_id, agent_id, settings, search_keys)
        VALUES (:ws, :agent, CAST(:config AS jsonb), CAST(:keys AS text[]))
        ON CONFLICT (workspace_id, agent_id) DO UPDATE
        SET settings = excluded.settings, search_keys = excluded.search_keys
    """), dict(ws=ws, agent=agent_id, config=payload.model_dump_json(), keys=sorted(keys)))
    db.add(AuditLog(workspace_id=ws, actor_user_id=auth.user.id, resource_type="agent",
                    resource_id=str(agent_id), action="incoming.enabled" if payload.enabled else "incoming.disabled"))
    return await _report(db, agent, payload, settings)
