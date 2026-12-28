from datetime import datetime, timezone
import pytest
from jkr_db.confirmed_slot import parse_confirmed_slot

NOW = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)

@pytest.mark.parametrize("day", ["tomorrow", "రేపు", "कल", "2026-12-29"])
def test_confirmed_slot_keeps_local_time(day):
    slot = parse_confirmed_slot(day, "4:30 pm", timezone="Asia/Kolkata", now=NOW)
    assert slot.isoformat() == "2026-12-29T16:30:00+05:30"
    assert slot.astimezone(timezone.utc).hour == 11

@pytest.mark.parametrize("day, clock", [
    ("", "10:00"), ("tomorrow", ""), ("tomorrow", "morning"),
    ("sometime", "11 AM"), ("tomorrow", "25:00"),
    ("tomorrow", "13 PM"), ("tomorrow", "10:99"), ("today", "10:00"),
    ("2026-02-30", "15:00"),
])
def test_ambiguous_invalid_or_past_slot_rejected(day, clock):
    with pytest.raises(ValueError):
        parse_confirmed_slot(day, clock, timezone="Asia/Kolkata", now=NOW)
