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
