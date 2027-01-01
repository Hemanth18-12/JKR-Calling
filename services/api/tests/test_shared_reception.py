"""Real local Postgres + Redis. Twilio is represented by signed synthetic forms."""
import base64
import hashlib
import hmac
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock
from xml.etree import ElementTree as ET

import pytest
import redis.asyncio
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

from app.config import Settings
from app.modules.coins import service as coins
from app.modules.live_call import directory, inbound, reception, service
from jkr_db.models.agents import AgentVersion
from jkr_db.models.calls import CallSession
from jkr_db.session import workspace_scoped_session

NUMBER = "+12025550127"
ORIGIN = "https://example.invalid"
ROUTES = json.dumps([{"number": NUMBER, "mode": "shared"}])


def test_route_cannot_be_both_dedicated_and_shared():
    dedicated = dict(number=NUMBER, workspace_id=str(uuid.uuid4()), agent_id=str(uuid.uuid4()), hours={})
    assert isinstance(inbound.resolve_route(ROUTES, NUMBER), inbound.SharedRoute)
    assert not inbound.resolve_route(json.dumps([dedicated, *json.loads(ROUTES)]), NUMBER)
    assert not inbound.resolve_route(json.dumps([dict(dedicated, mode="shared")]), NUMBER)


@pytest.fixture
async def lab(monkeypatch):
    url, cache = os.getenv("JKR_TEST_DATABASE_URL"), os.getenv("REDIS_URL")
    if not all(x and make_url(x).host in {"localhost", "127.0.0.1", "::1"} for x in [url, cache]):
        pytest.skip("Local disposable Redis and PostgreSQL required")
    import jkr_db.session as sessions
    from .test_live_call_appointment_booking import _cleanup, _seed_workspace_agent_and_call

    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setattr(sessions, "_engine", None)
    monkeypatch.setattr(sessions, "_session_factory", None)
    monkeypatch.setattr("jkr_db.pipeline.run_post_call_pipeline", AsyncMock())
    settings = Settings(_env_file=None, twilio_inbound_routes=ROUTES, shared_reception_enabled=True,
                        twilio_account_sid="ACtest", twilio_auth_token="fixture", session_secret=uuid.uuid4().hex,
                        public_webhook_base_url=ORIGIN, enable_live_calls=True,
                        twilio_voice_transport="media_stream", sarvam_api_key="fake")
    client = redis.asyncio.from_url(cache, decode_responses=True)
    seeds = []
    async def register(name, credit=120, closed=False):
        seed = await _seed_workspace_agent_and_call()
        ws, call = seed["workspace_id"], seed["call_session"]
        seeds.append(ws)
        async with workspace_scoped_session(ws) as db:
            wallet = await coins.get_or_create_wallet(db, workspace_id=ws)
            wallet.trial_seconds_remaining = credit
            version = await db.get(AgentVersion, call.agent_version_id)
            version.escalation_policy = {"business_profile": {"services": "Custom suits", "prices": "Suits 500"}}
            hours = {i: ["00:00-24:00"] for i in range(7)}
            if closed:
                hours.pop(datetime.now(UTC).astimezone(inbound.ZoneInfo("Asia/Kolkata")).weekday())
                hours.pop(datetime.now(UTC).weekday(), None)
            await directory.save_incoming(call.agent_id, directory.Incoming(
                name=name, enabled=True, hours=hours, max_seconds=45, outside_hours="message"),
                SimpleNamespace(workspace_id=ws, user=SimpleNamespace(id=None)), db, settings)
        return ws

    def form():
        return dict(CallSid="CA"+uuid.uuid4().hex, AccountSid="ACtest", Direction="inbound",
                    To=NUMBER, From="+12025550128", CallStatus="in-progress")

    def sign(data, path=""):
        words = ORIGIN + inbound.PATH + path + "".join(k+data[k] for k in sorted(data))
        return base64.b64encode(hmac.new(b"fixture", words.encode(), hashlib.sha1).digest()).decode()

    async def start(f):
        return await inbound.answer(settings=settings, redis=client, signature=sign(f), form=f)

    async def act(f, xml, speech="", digit="", forged=False):
        nonce = ET.fromstring(xml).find("Gather").attrib["action"].split("/")[-1]
        data = dict(f, SpeechResult=speech, Digits=digit)
        return await reception.select_business(settings=settings, redis=client, nonce=nonce, form=data,
            signature="bad" if forged else sign(data, "/select/"+nonce))

    async def stop(f):
        data = dict(f, CallStatus="completed", CallDuration="80")
        await inbound.settle(settings=settings, form=data, signature=sign(data, "/status"))

    try:
        yield SimpleNamespace(**locals())
    finally:
        for ws in seeds:
            await _cleanup(ws)
        await client.aclose()
        if sessions._engine:
            await sessions._engine.dispose()


@pytest.mark.parametrize("digit,language", [("2", "te-en-IN"), ("3", "hi-en-IN")])
async def test_shared_handoff_and_charge_only_business_time(lab, digit, language):
    ws = await lab.register("Banyan Tailors")
    other = await lab.register("River Theatre")
    f = lab.form()
    opening = await lab.start(f)
    assert "Welcome to JKR Calling" in opening
    assert await lab.start(f) == inbound.REJECT
    with pytest.raises(HTTPException):
        await lab.act(f, opening, "Banyan Tailors", forged=True)
    prompt = await lab.act(f, opening, digit=digit)
    assert language[:2]+"-IN" in prompt
    assert "<Connect><Stream" in await lab.act(f, prompt, "I want to know about Banyan Tailors")
    assert await lab.act(f, prompt, "River Theatre") == reception.END
    async with workspace_scoped_session(other) as db:
        assert (await coins.get_wallet_balance(db, workspace_id=other)).reserved_seconds == 0
    async with workspace_scoped_session(ws) as db:
        call = await db.scalar(select(CallSession).where(CallSession.direction == "inbound"))
        assert call.language == language and call.state["business_profile"]["prices"] == "Suits 500"
        assert call.state["inbound_limit_seconds"] == 45 and not call.state["callback_allowed"]
        assert (await coins.get_wallet_balance(db, workspace_id=ws)).reserved_seconds == 120
        call.answered_at = datetime.now(UTC)-timedelta(seconds=8)
        await service._persist_turn(db, workspace_id=ws, call_session_id=call.id,
            state={"next_sequence_index": 1}, speaker="customer", text="Prices?")
    await lab.stop(f)
    await lab.stop(f)
    async with workspace_scoped_session(ws) as db:
        wallet = await coins.get_wallet_balance(db, workspace_id=ws)
        assert not wallet.reserved_seconds and 108 <= wallet.trial_seconds_remaining <= 112


async def test_unknown_closed_no_credit_hangup_and_limit(lab):
    await lab.register("Cedar Flowers", credit=0)
    await lab.register("Mango Bakery", closed=True)
    f = lab.form()
    first = await lab.start(f)
    second = await lab.act(f, first, "missing shop")
    assert reception.MISS in second
    assert "unavailable" in await lab.act(f, second, "Cedar Flowers")
    f = lab.form()
    assert "currently closed" in await lab.act(f, await lab.start(f), "Mango Bakery")
    f = lab.form()
    prompt = await lab.start(f)
    await lab.stop(f)
    assert await lab.act(f, prompt, "Cedar Flowers") == reception.END
    assert await lab.start(lab.form()) == inbound.REJECT


async def test_ambiguous_and_expired(lab):
    await lab.register("Sunrise Optical")
    await lab.register("Sunrise Opticals")
    f = lab.form()
    prompt = await lab.act(f, await lab.start(f), "Sunrise Optical")
    assert "Press 1" in prompt and "Press 2" in prompt
    assert "<Connect>" in await lab.act(f, prompt, digit="2")
    await lab.stop(f)
    f = lab.form()
    prompt = await lab.start(f)
    async with reception.get_session() as db:
        assert not await db.scalar(text("SELECT count(*) FROM reception_tickets"))
        await reception._ticket(db, lab.settings, f)
        assert await db.scalar(text("SELECT count(*) FROM reception_tickets")) == 1
    with pytest.MonkeyPatch.context() as m:
        m.setattr(reception, "DEADLINE", 0)
        assert await lab.act(f, prompt, "Sunrise Optical") == reception.END


async def test_shared_off_and_bounded_attempts(lab):
    f = lab.form()
    lab.settings.shared_reception_enabled = False
    assert await lab.start(f) == inbound.REJECT
    lab.settings.shared_reception_enabled = True
    prompt = await lab.start(f)
    for _ in range(3):
        prompt = await lab.act(f, prompt, "missing shop")
    assert "Hangup" in prompt and "Gather" not in prompt
    early = lab.form()
    await lab.stop(early)
    assert await lab.start(early) == inbound.REJECT


async def test_hangup_without_exchange_and_lost_callback(lab):
    ws = await lab.register("Brook Farm")
    f = lab.form()
    opening = await lab.start(f)
    assert "<Connect>" in await lab.act(f, opening, "Brook Farm")
    async with workspace_scoped_session(ws) as db:
        call = await db.scalar(select(CallSession).where(CallSession.direction == "inbound"))
        call.answered_at = call.started_at = datetime.now(UTC)-timedelta(minutes=20)
        call.status = "in_progress"
        await db.flush()
        assert await coins.reconcile_stuck_calls(db, workspace_id=ws)
    await lab.stop(f)
    async with workspace_scoped_session(ws) as db:
        wallet = await coins.get_wallet_balance(db, workspace_id=ws)
        assert wallet.reserved_seconds == 0 and wallet.trial_seconds_remaining == 120
