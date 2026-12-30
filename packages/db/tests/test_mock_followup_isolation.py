from types import SimpleNamespace

import pytest

from jkr_db.pipeline import _should_dispatch_follow_up


@pytest.mark.parametrize("category", ["appointment_booked", "do_not_call", "wrong_number", "needs_human"])
def test_mock_calls_never_dispatch_followup(category):
    assert not _should_dispatch_follow_up(SimpleNamespace(
        is_mock=True, contact_id="existing-real-contact", end_reason=None,
    ), category)


def test_real_calls_still_dispatch_followup_when_appropriate():
    assert _should_dispatch_follow_up(SimpleNamespace(
        is_mock=False, contact_id="existing-real-contact", end_reason=None,
    ), "appointment_booked")
    assert not _should_dispatch_follow_up(SimpleNamespace(
        is_mock=False, contact_id=None, end_reason=None,
    ), "appointment_booked")
    assert not _should_dispatch_follow_up(SimpleNamespace(
        is_mock=False, contact_id="existing-real-contact", end_reason="audio_input_failed",
    ), "needs_human")


@pytest.mark.parametrize("category", ["qualified", "interested", "callback_requested", "needs_human"])
def test_lead_scores_and_handled_callbacks_never_generate_another_contact(category):
    assert not _should_dispatch_follow_up(SimpleNamespace(
        is_mock=False, contact_id="real", end_reason="completed", state={"handoff_attempted": True},
    ), category)


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["interested", "qualified"])
async def test_previous_marketing_jobs_fail_closed(monkeypatch, category):
    from unittest.mock import AsyncMock
    from uuid import uuid4

    from jkr_db import pipeline

    send = AsyncMock()
    monkeypatch.setattr(pipeline, "execute_tool", send)
    task = SimpleNamespace(id=uuid4(), channel="whatsapp", status="pending", payload={})
    await pipeline._dispatch_follow_up(AsyncMock(), workspace_id=uuid4(), follow_up_task=task, category=category)
    assert task.status == "failed"
    send.assert_not_awaited()
