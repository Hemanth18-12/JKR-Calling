"""Strict local-time appointment slot parsing for live calls.

Unlike the legacy simulation parser, this never guesses a missing time/date.
"""
from datetime import datetime, timedelta
import re
from zoneinfo import ZoneInfo

_DAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6,
    "సోమవారం": 0, "మంగళవారం": 1, "బుధవారం": 2, "గురువారం": 3, "శుక్రవారం": 4, "శనివారం": 5, "ఆదివారం": 6,
    "सोमवार": 0, "मंगलवार": 1, "बुधवार": 2, "गुरुवार": 3, "शुक्रवार": 4, "शनिवार": 5, "रविवार": 6,
}


def parse_confirmed_slot(date_text: str, time_text: str, *, timezone: str, now: datetime | None = None) -> datetime:
    zone = ZoneInfo(timezone)
    current = (now or datetime.now(zone)).astimezone(zone)
    day = date_text.strip().casefold()
    if day in {"today", "ఈ రోజు", "ఈరోజు", "आज"}:
        date = current.date()
    elif day in {"tomorrow", "రేపు", "कल"}:
        date = current.date() + timedelta(days=1)
    elif day in _DAYS:
        date = current.date() + timedelta(days=(_DAYS[day] - current.weekday()) % 7 or 7)
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        date = datetime.strptime(day, "%Y-%m-%d").date()
    else:
        raise ValueError("An explicit appointment date is required")
    clock = time_text.strip().casefold()
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)", clock)
    if match:
        hour, minute = int(match[1]), int(match[2] or 0)
        if not 1 <= hour <= 12:
            raise ValueError("Invalid hour")
        hour = hour % 12 + (12 if match[3] == "pm" else 0)
    else:
        match = re.fullmatch(r"(\d{1,2}):(\d{2})", clock)
        if not match:
            raise ValueError("An exact appointment time is required")
        hour, minute = int(match[1]), int(match[2])
    slot = datetime(date.year, date.month, date.day, hour, minute, tzinfo=zone)
    if slot.utcoffset() != slot.replace(fold=1).utcoffset():
        raise ValueError("Ambiguous or nonexistent local time")
    if slot <= current:
        raise ValueError("Appointment must be in the future")
    return slot
