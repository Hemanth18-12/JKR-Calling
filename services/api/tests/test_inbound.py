"""No provider network calls. Synthetic Twilio fixtures only."""
import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.modules.live_call import inbound


def route():
    return dict(workspace_id=str(uuid4()), agent_id=str(uuid4()), number="+12025550127", hours={"0": ["09:00-14:00"]})


def test_inbound_exact_mapping_or_reject():
    data = route()
    number = data["number"]
    assert inbound.resolve_route(json.dumps([data]), number).agent_id.hex == data["agent_id"].replace("-", "")
    assert inbound.resolve_route(json.dumps([data, route()]), number) is None
    assert inbound.resolve_route(json.dumps([data]), "+12025550128") is None
    assert inbound.resolve_route("not JSON", number) is None


def test_inbound_uses_local_time_and_fails_closed_for_invalid_hours():
    mapping = inbound.InboundRoute(**route())
    now = datetime(2026, 12, 28, 8, 29, tzinfo=UTC)
    assert inbound.is_open(mapping, now, "Asia/Kolkata")
    assert not inbound.is_open(mapping, now.replace(minute=30), "Asia/Kolkata")
    assert not inbound.is_open(mapping, now, "UTC")
    assert not inbound.is_open(mapping, now, "Unknown")
    mapping.hours[0].append("bad")
    assert not inbound.is_open(mapping, now, "Asia/Kolkata")


@pytest.mark.asyncio
async def test_unsigned_inbound_no_side_effects():
    redis = AsyncMock()
    settings = Settings(_env_file=None, twilio_auth_token="mock", twilio_account_sid="ACmock")
    kwargs = dict(settings=settings, signature="bad",
                  form=dict(AccountSid="ACmock", CallSid="CA"+"a"*32, Direction="inbound", To="+12025550127"))
    with pytest.raises(HTTPException) as error:
        await inbound.answer(**kwargs, redis=redis)
    assert error.value.status_code == 403
    with pytest.raises(HTTPException):
        await inbound.settle(**kwargs)
    redis.set.assert_not_awaited()
