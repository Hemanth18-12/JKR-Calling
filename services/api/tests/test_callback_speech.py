from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.live_call.service import _end_reason_for, _spoken_tool_reply


@pytest.mark.parametrize("failed,receipt,saved", [
    (False, {"handoff_id": str(uuid4())}, True),
    (False, {"handoff_id": "invalid"}, False),
    (False, {}, False),
    (True, {"handoff_id": str(uuid4())}, False),
])
def test_callback_speech_requires_a_valid_pending_handoff(failed, receipt, saved):
    result = SimpleNamespace(
        planner_action="HUMAN_HANDOFF", planner_reason="callback_requested",
        state={"tool_results": {"create_human_callback": receipt}},
    )
    reply = _spoken_tool_reply(result, failed, "en-IN")
    assert _end_reason_for(result) == "completed"
    assert ("I've recorded" in reply) is saved
    assert ("couldn't record" in reply) is not saved
    assert "appointment" not in reply and "transferred" not in reply and "scheduled" not in reply
