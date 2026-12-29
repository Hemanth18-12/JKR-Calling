"""Offline call evidence and recording safety regression tests."""
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.modules.calls import router as calls
from jkr_db import storage


def fake_detail(mock=False, has_recording=False, audio_status="stt_failed"):
    return {
        "call_session": SimpleNamespace(
            id=uuid.uuid4(), status="completed", direction="outbound", language="te-IN",
            agent_id=uuid.uuid4(), started_at=None, ended_at=None, duration_seconds=6,
            state={}, is_mock=mock, end_reason="error",
        ),
        "turns": [], "interruptions": [], "latency_metrics": [], "outcome": None,
        "audio_input_events": [
            SimpleNamespace(payload={"status": audio_status, "private_url": "not-to-be-returned"}, created_at=datetime.now(UTC)),
        ],
        "has_recording": has_recording,
    }


@pytest.mark.asyncio
async def test_call_details_expose_only_recorded_audio_status(monkeypatch):
    detail = fake_detail()
    mock_query = AsyncMock(return_value=detail)
    monkeypatch.setattr(calls.service, "get_call_detail", mock_query)
    workspace_id = uuid.uuid4()
    response = await calls.get_call(detail["call_session"].id, SimpleNamespace(workspace_id=workspace_id), None)
    assert response.audio_input_diagnostics[0].status == "stt_failed"
    assert response.recording_url is None
    assert response.turns == []
    assert response.latency_metrics == []
    assert "not-to-be-returned" not in response.model_dump_json()
    assert mock_query.call_args.kwargs["workspace_id"] == workspace_id


@pytest.mark.asyncio
@pytest.mark.parametrize("mock,has_recording", [(False, False), (True, True), (True, False)])
async def test_no_synthetic_or_mock_recording(monkeypatch, mock, has_recording):
    detail = fake_detail(mock, has_recording)
    monkeypatch.setattr(calls.service, "get_call_detail", AsyncMock(return_value=detail))
    read = Mock(side_effect=AssertionError("no storage access expected"))
    monkeypatch.setattr(storage, "get_call_recording", read)
    with pytest.raises(HTTPException) as exc:
        await calls.get_call_recording_endpoint(detail["call_session"].id, SimpleNamespace(workspace_id=uuid.uuid4()), None)
    assert exc.value.status_code == 404
    read.assert_not_called()


@pytest.mark.asyncio
async def test_missing_archive_returns_404_never_generated(monkeypatch):
    detail = fake_detail(False, True)
    monkeypatch.setattr(calls.service, "get_call_detail", AsyncMock(return_value=detail))
    monkeypatch.setattr(storage, "get_call_recording", Mock(return_value=None))
    with pytest.raises(HTTPException) as exc:
        await calls.get_call_recording_endpoint(detail["call_session"].id, SimpleNamespace(workspace_id=uuid.uuid4()), None)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_existing_archive_returned_private_and_unchanged(monkeypatch):
    detail = fake_detail(False, True)
    monkeypatch.setattr(calls.service, "get_call_detail", AsyncMock(return_value=detail))
    monkeypatch.setattr(storage, "get_call_recording", Mock(return_value=b"offline-wav-fixture"))
    response = await calls.get_call_recording_endpoint(detail["call_session"].id, SimpleNamespace(workspace_id=uuid.uuid4()), None)
    assert response.body == b"offline-wav-fixture"
    assert response.headers["cache-control"] == "private, no-store"
