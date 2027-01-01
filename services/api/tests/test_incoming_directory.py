"""Restricted-role, disposable PostgreSQL only. No voice or directory network requests."""
import os
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import Settings
from app.modules.live_call import directory
from jkr_db.models.agents import Agent, AgentVersion
from jkr_db.session import workspace_scoped_session


@pytest.mark.parametrize("bad", [
    {"enabled": True}, {"aliases": ["Example"]}, {"name": "*?"}, {"aliases": ["private"] * 15},
    {"hours": {0: ["09:30-18:00", "17:30-20:30"]}}, {"hours": {8: ["09:00-20:00"]}},
    {"hours": {0: ["24:00-24:00"]}}, {"max_seconds": 3601}, {"agent_id": "not-client-controlled"},
])
def test_reject_bad_directory_settings(bad):
    with pytest.raises(ValidationError):
        directory.Incoming.model_validate({"name": "Example", **bad})


@pytest.mark.asyncio
async def test_restricted_directory_lifecycle_and_languages(monkeypatch):
    url = os.getenv("JKR_TEST_DATABASE_URL")
    if not url or make_url(url).host not in ("127.0.0.1", "localhost", "::1"):
        pytest.skip("Requires local disposable PostgreSQL")
    monkeypatch.setenv("DATABASE_URL", url)
    import jkr_db.session as sessions
    from .test_live_call_appointment_booking import _cleanup, _seed_workspace_agent_and_call

    monkeypatch.setattr(sessions, "_engine", None)
    monkeypatch.setattr(sessions, "_session_factory", None)
    settings = Settings(_env_file=None, enable_live_calls=False)
    seeds = []

    async def register(name, aliases, **kwargs):
        seed = await _seed_workspace_agent_and_call()
        seeds.append(seed)
        ws, agent = seed["workspace_id"], seed["call_session"].agent_id
        auth = SimpleNamespace(workspace_id=ws, user=SimpleNamespace(id=None))
        async with workspace_scoped_session(ws) as db:
            initial = await directory.read_incoming(agent, auth, db, settings)
            assert not initial["enabled"] and initial["problems"]
            config = directory.Incoming(name=name, aliases=aliases, enabled=True, hours={0: ["09:00-17:00"]}, **kwargs)
            result = await directory.save_incoming(agent, config, auth, db, settings)
            assert result["enabled"] and result["problems"]
        return ws, agent, auth, config

    try:
        ws, agent, auth, config = await register("Aaha Dental Care", ["ఆహా డెంటల్", "आहा डेंटल"])
        other, galaxy, _, _ = await register("Galaxy Cinemas", ["Galaxy Theatre"])
        _, shop, _, _ = await register("Hilltop Fabrics", [])
        for phrase in ("I want to know about AAHA DENTAL CARE", "Aha Dentel Care",
                       "ఆహా డెంటల్ గురించి చెప్పండి", "आहा डेंटल के बारे में"):
            assert [x.agent_id for x in await directory.search(phrase)] == [agent]
        assert [x.agent_id for x in await directory.search("Galaxy Theatre")] == [galaxy]
        assert [x.agent_id for x in await directory.search("Hilltop Fabrics")] == [shop]
        assert not await directory.search("unknown merchant")
        assert not await directory.search("I want to know about Unknown Galaxy Cinemas Group")
        assert not await directory.search("I want to know about Galaxy Cinemas or Hilltop Fabrics")
        assert not await directory.search("*")
        async with workspace_scoped_session(ws) as db:
            assert not await directory.load(db, other, galaxy)
            with pytest.raises(HTTPException) as rejected:
                await directory.save_incoming(galaxy, config, auth, db, settings)
            assert rejected.value.status_code == 404
            assert await directory.search("Galaxy Cinemas", db)
            assert await db.scalar(text("SELECT current_setting('app.current_workspace_id')")) == str(ws)
            assert (await db.scalars(text("SELECT agent_id FROM incoming_agents"))).all() == [agent]
        await register("Aaha Dental Kare", [])
        assert len(await directory.search("Aaha Dental Care")) == 2
        async with workspace_scoped_session(ws) as db:
            await directory.save_incoming(agent, config.model_copy(update={"enabled": False}), auth, db, settings)
        assert not await directory.search("आहा डेंटल")
        async with workspace_scoped_session(other) as db:
            record = await db.get(Agent, galaxy)
            version = await db.get(AgentVersion, record.published_version_id)
            version.status = "draft"
        assert not await directory.search("Galaxy Cinemas")
        await register("Dedicated Garage", [], mode="dedicated")
        assert not await directory.search("Dedicated Garage")
    finally:
        for seed in seeds:
            await _cleanup(seed["workspace_id"])
        if sessions._engine:
            await sessions._engine.dispose()
