"""Bounded pre-tenant TwiML. Only a signed, current gather can enter a workspace."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from jkr_db.session import get_session
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.live_call import directory, inbound, service

END = "<Response><Hangup/></Response>"
MISS = "Sorry, I couldn't find that business in our available directory. Please repeat the business name."
LOCALES = {"1": "en-IN", "2": "te-en-IN", "3": "hi-en-IN", "4": "te-IN", "5": "hi-IN"}
MAX_ATTEMPTS = 3
DEADLINE = 35


def message(words):
    root = ET.Element("Response")
    ET.SubElement(root, "Say").text = words
    ET.SubElement(root, "Hangup")
    return ET.tostring(root, encoding="unicode")


def gather(settings, data, words):
    nonce = uuid.uuid4().hex
    data["nonce"] = nonce
    root = ET.Element("Response")
    locale = data.get("language", "en-IN").split("-")[0] + "-IN"
    action = settings.effective_public_webhook_base_url.rstrip("/") + inbound.PATH + "/select/" + nonce
    prompt = ET.SubElement(root, "Gather", input="speech dtmf", action=action, method="POST",
                           language=locale, speechTimeout="auto", timeout="4", numDigits="1",
                           actionOnEmptyResult="true")
    ET.SubElement(prompt, "Say").text = words
    ET.SubElement(root, "Hangup")
    return ET.tostring(root, encoding="unicode")


def _digest(settings, value):
    return hmac.new(settings.session_secret.encode(), value.encode(), hashlib.sha256).hexdigest()


async def _limit(redis, key, maximum, seconds=60):
    # INCR + expiry in a single transaction; fixed windows start on the first request.
    async with redis.pipeline(transaction=True) as pipe:
        count, _ = await pipe.incr("jkr:reception:" + key).expire("jkr:reception:" + key, seconds, nx=True).execute()
    return count <= maximum


async def _ticket(db, settings, form, *, create=False):
    key = _digest(settings, "inbound:" + form["CallSid"])
    await db.execute(text("SELECT set_config('app.reception_ticket', :key, true)"), {"key": key})
    if create:
        created = await db.scalar(text("""
            INSERT INTO reception_tickets(fingerprint,data) VALUES (:key,'{}')
            ON CONFLICT DO NOTHING RETURNING fingerprint
        """), {"key": key})
        if not created:
            return None
    return (await db.execute(text("""
        SELECT data, EXTRACT(EPOCH FROM clock_timestamp()-created_at) AS age
        FROM reception_tickets WHERE fingerprint=:key FOR UPDATE
    """), {"key": key})).one_or_none()


async def _save(db, data):
    await db.execute(text("""
        UPDATE reception_tickets SET data=CAST(:data AS jsonb)
        WHERE fingerprint=current_setting('app.reception_ticket')
    """), {"data": json.dumps(data)})


async def _scope(db, workspace_id):
    await db.execute(text("SELECT set_config('app.current_workspace_id', :ws, true)"), {"ws": str(workspace_id)})


async def begin(settings, form, redis):
    if not settings.shared_reception_enabled or not settings.effective_public_webhook_base_url.startswith("https://"):
        return inbound.REJECT
    caller = _digest(settings, "caller:" + form.get("From", ""))
    if (not await _limit(redis, caller, 3) or not await _limit(redis, _digest(settings, "starts"), 30)
            or not await _limit(redis, _digest(settings, "daily"), 100, 86400)):
        return inbound.REJECT
    async with get_session() as db:
        if not await _ticket(db, settings, form, create=True):
            return inbound.REJECT
        data = {"caller": caller, "number": form["To"], "attempt": 0}
        xml = gather(settings, data, "Hello! Welcome to JKR Calling. I'm an AI receptionist. "
                     "Which business would you like to enquire about today? "
                     "For English press 1, Telugu with English 2, Hindi with English 3, Telugu 4, or Hindi 5.")
        await _save(db, data)
        return xml


async def select_business(*, settings, form, signature, redis, nonce):
    route = inbound._authenticate(settings, form, signature, suffix="/select/" + nonce)
    if not (isinstance(route, inbound.SharedRoute) and settings.shared_reception_enabled
            and inbound.ready(settings) and re.fullmatch("[a-f0-9]{32}", nonce)):
        return END
    async with get_session() as db:
        ticket = await _ticket(db, settings, form)
        if not ticket or ticket.age >= DEADLINE:
            return END
        data = ticket.data
        if (data.get("nonce") != nonce or data.get("number") != route.number
                or data.get("caller") != _digest(settings, "caller:" + form.get("From", ""))):
            return END
        # Consume before attempting admission. Roll back any partial reservation separately.
        await _save(db, {})
        data["attempt"] += 1
        if data["attempt"] > MAX_ATTEMPTS or not await _limit(redis, _digest(settings, "actions"), 90):
            return END
        digit = form.get("Digits", "")
        choices = data.pop("choices", [])
        selected = None
        matches = []
        prompt = MISS
        if choices and digit:
            selected = next((c for i, c in enumerate(choices, 1) if str(i) == digit), None)
        elif digit in LOCALES:
            data["language"] = LOCALES[digit]
            prompt = "Please say the business name."
        else:
            speech = form.get("SpeechResult", "").strip()
            matches = await directory.search(speech, db=db) if 2 <= len(speech) <= 160 else []
            public = [{"ws": str(m.workspace_id), "agent": str(m.agent_id), "name": m.name} for m in matches]
            if len(public) == 1:
                selected = public[0]
            elif 1 < len(public) <= 3 and len({c["name"].casefold() for c in public}) == len(public):
                data["choices"] = public
                prompt = " ".join(f"Press {i} for {c['name']}." for i, c in enumerate(public, 1))
            elif public:
                prompt = "Please say the full business name, including the branch."
        if not selected:
            if data["attempt"] >= MAX_ATTEMPTS:
                return message("Sorry, I couldn't match that business. Goodbye.")
            xml = gather(settings, data, prompt)
            await _save(db, data)
            return xml

        ws, agent = uuid.UUID(selected["ws"]), uuid.UUID(selected["agent"])
        await _scope(db, ws)
        config = await directory.load(db, ws, agent)
        if (not config or not config.enabled or config.mode != "shared" or config.name != selected["name"]
                or (len(matches) == 1 and config.aliases != matches[0].aliases)):
            return message("Sorry, this business is unavailable.")
        resolved = inbound.InboundRoute(number=route.number, workspace_id=ws, agent_id=agent, hours=config.hours)
        token = uuid.uuid4().hex
        try:
            async with db.begin_nested():
                admitted = await inbound._admit(db, resolved, settings, form, token, shared=config,
                                                language=data.get("language"))
                if isinstance(admitted, str):
                    return admitted
                if not admitted:
                    return message("Sorry, this business is unavailable.")
                xml, media = admitted
                await _save(db, {"ws": str(ws), "agent": str(agent), "number": route.number})
                await redis.set(service._redis_key(token), json.dumps(media), ex=service.REDIS_TTL_SECONDS)
        except (HTTPException, IntegrityError):
            return message("Sorry, this business is unavailable.")
        return xml


async def terminal(settings, form):
    """Serialize a hangup with an in-flight selection. The route survives Redis expiry."""
    async with get_session() as db:
        ticket = await _ticket(db, settings, form)
        if not ticket:
            # Terminal callback can race initial ingress on different replicas.
            await _ticket(db, settings, form, create=True)
            ticket = await _ticket(db, settings, form)
        if not ticket or ticket.data.get("number") != form["To"]:
            return
        data = ticket.data
        await _save(db, {})
        if "ws" in data:
            ws = uuid.UUID(data["ws"])
            await _scope(db, ws)
            await inbound.finalize(db, settings, form, ws, uuid.UUID(data["agent"]), shared=True)
