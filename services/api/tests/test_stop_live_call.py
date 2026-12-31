from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from app.modules.calls import service
from app.modules.coins import service as wallet


@pytest.mark.parametrize("state,target", [("dialing", "canceled"), ("ringing", "canceled"), ("in_progress", "completed")])
async def test_real_stop_requires_receipt_and_settles_only_unanswered(monkeypatch, state, target):
    account, sid = "AC" + "a"*32, "CA" + "b"*32
    call = SimpleNamespace(workspace_id=uuid4(), id=uuid4(), status=state, answered_at=None, is_mock=False,
                           state={"live_real_call": True, "provider_call_sid": sid})
    db = Mock(scalar=AsyncMock(return_value=call))
    settings = SimpleNamespace(twilio_account_sid=account, twilio_auth_token="mock")
    settle = AsyncMock()
    monkeypatch.setattr(wallet, "deduct_call_coins", settle)
    requests = []

    def handle(req):
        requests.append(req)
        assert req.url.path.endswith("/Calls/" + sid + ".json")
        assert req.content.decode() == "Status=" + target
        return httpx.Response(200, json={"sid": sid, "account_sid": account, "status": target})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(handle), **kw))
    for _ in range(2):
        result = await service.terminate_call(db, settings=settings, workspace_id=call.workspace_id, call_id=call.id)
    assert len(requests) == 1
    if target == "completed":
        assert result["status"] == "pending" and call.status == "in_progress"
        settle.assert_not_awaited()
    else:
        assert result["status"] == "abandoned"
        settle.assert_awaited_once_with(db, workspace_id=call.workspace_id, call_id=call.id, duration_seconds=0)


async def test_stop_unknown_or_unconfirmed_does_not_report_success(monkeypatch):
    db = Mock(scalar=AsyncMock(return_value=None))
    settings = SimpleNamespace(twilio_account_sid="AC" + "a"*32, twilio_auth_token="mock")
    with pytest.raises(HTTPException) as missing:
        await service.terminate_call(db, settings=settings, workspace_id=uuid4(), call_id=uuid4())
    assert missing.value.status_code == 404
    call = SimpleNamespace(status="dialing", state={"provider_call_sid": "CA" + "a"*32}, answered_at=None)
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"status": "canceled", "sid": "wrong"}))
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=transport, **kw))
    with pytest.raises(HTTPException) as rejected:
        await service._stop_twilio_test(db, settings, call)
    assert rejected.value.status_code == 502
    assert call.status == "dialing"
    db.add.assert_not_called()
