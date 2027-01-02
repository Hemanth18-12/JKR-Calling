"""Conservative live appointment confirmation gate, independent of LLM claims."""
import re
from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfoNotFoundError

from jkr_db.confirmed_slot import parse_confirmed_slot
from jkr_conversation.schemas import ExtractionResult, PlannerDecision

_YES = {
    "yes", "yes please", "yes book it", "please book it", "confirm it", "yes confirm it",
    "yes, i confirm my appointment", "yes i confirm my appointment", "i confirm my appointment",
    "yeah", "yep", "yup", "avunu", "avunandi", "sari", "sare", "ha", "haan",
    "అవును", "అవునండి", "హా", "హాం", "సరే బుక్ చేయండి", "ఖరారు చేయండి", "బుక్ చేయండి",
    "అవును అండి", "సరే book చేయండి", "అవును book చేయండి", "book చేయండి", "confirm చేయండి", "సరే confirm చేయండి",
    "हाँ", "हां", "हाँ जी", "हां जी", "हाँ कर दीजिए", "बुक कर दीजिए", "पक्का कर दीजिए",
    "हाँ book कर दीजिए", "हाँ confirm कर दीजिए", "हाँ बुक कर दीजिए",
}
_NO = {
    "no", "no thanks", "no thank you", "nope", "not now", "cancel",
    "ledu", "kaadu", "nahi", "nahin", "vaddu",
    "కాదు", "కాదండి", "వద్దు", "వద్దండి", "లేదు", "లేదండి", "లేదు అండి", "నహి",
    "नहीं", "नही", "अभी नहीं",
}
_MERIDIEM_REPLIES = {
    "am", "a.m", "pm", "p.m", "morning", "afternoon", "evening", "night",
    "ఉదయం", "ఉదయం అండి", "మధ్యాహ్నం", "సాయంత్రం", "సాయంత్రం అండి", "రాత్రి",
    "सुबह", "सुबह को", "दोपहर", "शाम", "शाम को", "रात",
}
_DAY = re.compile(
    r"(?<!\w)(?:\d{4}-\d{2}-\d{2}|today|tomorrow|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday|ఈ ?రోజు|రేపు|సోమవారం|మంగళవారం|బుధవారం|గురువారం|శుక్రవారం|శనివారం|ఆదివారం|"
    r"आज|कल|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)(?!\w)"
)
_CLOCK = re.compile(
    r"(?<![\d:])(?:(?P<period>morning|afternoon|evening|night|ఉదయం|సాయంత్రం|మధ్యాహ్నం|రాత్రి|सुबह|दोपहर|शाम|रात)\s*)?"
    r"(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<suffix>am|pm|बजे|గంటలకు|గంటలకి|కి)?(?![\d:])"
)
_AM = {"morning", "ఉదయం", "ఉదయం అండి", "सुबह", "सुबह को", "am", "a.m"}


def booking_answer(text: str) -> str:
    """Collapse only unqualified affirmations. Never remove a condition or negation."""
    words = text.strip().casefold().rstrip(".!।… ")
    if repeated := re.fullmatch(r"(yes|yeah|అవును|హా|हाँ|हां)(?:[.,!।…\s]+\1)+", words):
        return repeated[1]
    return re.sub(r"^yes,\s+(?=(?:book|confirm) it$)", "yes ", words)


_HOURS = {
    word: str(i)
    for row in ("one two three four five six seven eight nine ten eleven twelve",
                "ఒకటి రెండు మూడు నాలుగు ఐదు ఆరు ఏడు ఎనిమిది తొమ్మిది పది పదకొండు పన్నెండు",
                "एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह")
    for i, word in enumerate(row.split(), 1)
}
_HOURS["पांच"] = "5"
_SPOKEN_HOUR = re.compile(r"(?<!\S)(" + "|".join(_HOURS) + r")(?=\s*(?:am|pm|बजे|గంట|కి|$))")


def slot_words(text: str) -> str:
    words = booking_answer(text)
    words = re.sub(r"(?<![a-z])([ap])\s*\.?\s*m\.?(?![a-z])", r"\1m", words)
    words = re.sub(r"\s+i\.?\s*s\.?\s*t\.?$", "", words)
    words = re.sub(r"^(?:actually[, ]+)?(?:make it |on )?", "", words)
    words = re.sub(r" (?:works(?: for me)?|is fine|instead)$", "", words)
    # Only discard the explicitly superseded value in a simple replacement.
    new, sep, old = words.partition(" instead of ")
    if sep and ((_DAY.fullmatch(new) and _DAY.fullmatch(old)) or
                (_CLOCK.fullmatch(new) and _CLOCK.fullmatch(old))):
        words = new
    return _SPOKEN_HOUR.sub(lambda match: _HOURS[match[1]], words)


def booking_detail(text: str) -> bool:
    """A standalone answer or correction during scheduling, not a general question."""
    words = re.sub(r"^(?:actually[, ]+)?(?:change|move|switch) (?:(?:that|the|my) appointment|it|the time|the date) to ", "", slot_words(text))
    # An explicit replacement during slot collection takes precedence
    # over the generic Telugu rescheduling objection.
    words = re.sub(r"(?: కి)? మార్చండి$", "", words)
    return bool(_DAY.fullmatch(words.removeprefix("next ")) or _CLOCK.fullmatch(words.removeprefix("at ")) or explicit_slot_reply(words))


def requests_appointment(text: str) -> bool:
    """Recognize an explicit booking request, even during a callback question."""
    words = booking_answer(text)
    if re.search(r"\b(?:don['’]t|do not|no|not|cancel|why|what|how much|cost|price|already booked|cannot|can['’]t)\b|వద్దు|नहीं", words):
        return False
    if words in {"yes book it", "book it", "please book it"}:
        return True
    if re.fullmatch(r"(?:can|could|may) i (?:visit|come in)(?: on)? .+\??", words) and _DAY.search(words):
        return True
    if re.search(r"\bconfirm (?:my|the|an|that) appointment\b", words):
        return not re.search(r"\b(?:already|existing|status|whether|if|did|was|when|check)\b", words)
    return bool(re.search(
        r"\b(?:book|schedule|arrange|make|need|want|like|get|set up)\b.{0,32}\bappointment\b"
        r"|(?:appointment|అపాయింట్‌?మెంట్|अपॉइंटमेंट|अपॉइंटमेण्ट).{0,16}"
        r"(?:book|schedule|కావాలి|బుక్|చేయండి|పెట్టండి|ఇవ్వండి|चाहिए|बुक|कर दीजिए|लेना)"
        r"|^(?:an? )?appointment(?: please)?[?]?$",
        words,
    ))


def explicit_slot_reply(text: str) -> bool:
    """An isolated date and clock, never a question, opt-out or callback request."""
    words = slot_words(text)
    day = _DAY.match(words)
    if not day:
        return False
    rest = words[day.end():].strip(" ,")
    return bool(_CLOCK.fullmatch(rest.removeprefix("at ").strip()))


def extract_slot(extraction: ExtractionResult, utterance: str, state: dict | None = None) -> ExtractionResult:
    """Recover explicit dates and clocks from the customer's own words, including mixed speech."""
    fields = dict(extraction.extracted_fields)
    confidence = dict(extraction.field_confidence)
    keys = ("preferred_date", "preferred_time")
    for key in keys:
        fields.pop(key, None)
        confidence.pop(key, None)
    text = slot_words(utterance)
    uncertain = dict(extraction.uncertain_fields)
    state = state if state is not None else {}
    pending_clock = state.get("ambiguous_clock")
    if pending_clock and text in _MERIDIEM_REPLIES:
        period = "AM" if text in _AM else "PM"
        text = f"{pending_clock} {period.casefold()}"
    if not extraction.detected_question and not extraction.objection and text not in _YES and text not in _NO:
        dates = list(_DAY.finditer(text))
        if len(dates) == 1:
            fields["preferred_date"] = dates[0][0]
        clocks = list(_CLOCK.finditer(_DAY.sub(" ", text)))
        if len(clocks) == 1:
            clock = clocks[0]
            hour = int(clock["hour"])
            minute = int(clock["minute"] or 0)
            period = clock["period"]
            suffix = clock["suffix"]
            meridiem = suffix if suffix in {"am", "pm"} else None
            if period:
                expected = "am" if period in _AM else "pm"
                if meridiem and meridiem != expected:
                    meridiem = None
                else:
                    meridiem = expected
            if meridiem:
                fields["preferred_time"] = f"{hour}:{minute:02d} {meridiem.upper()}"
            elif clock["minute"] and hour >= 13 and not period:
                fields["preferred_time"] = f"{hour}:{minute:02d}"
        # A proposed replacement with no unique value invalidates the older
        # component. A subsequent "yes" must never reconfirm a stale slot.
        if len(dates) > 1 or (dates and re.search(r"\b(?:next|not|either)\s+$", text[:dates[0].start()])):
            fields.pop("preferred_date", None)
            uncertain["preferred_date"] = [text]
        if clocks and re.search(r"\bi\.?\s*s\.?\s*t\b", utterance.casefold()) and state.get("timezone") not in (None, "Asia/Kolkata", "Asia/Calcutta"):
            fields.pop("preferred_time", None)
        if clocks:
            state.pop("ambiguous_clock", None)
            if "preferred_time" not in fields:
                uncertain["preferred_time"] = [text]
                if len(clocks) == 1 and 1 <= hour <= 12 and minute < 60 and not period and suffix not in {"am", "pm"}:
                    state["ambiguous_clock"] = f"{hour}:{minute:02d}"
        for key in keys:
            if key in fields:
                confidence[key] = 1.0
                uncertain.pop(key, None)
    return replace(extraction, extracted_fields=fields, field_confidence=confidence, uncertain_fields=uncertain)


def guard_live_booking(decision: PlannerDecision, *, state: dict, extraction: ExtractionResult,
                       utterance: str, now: datetime | None = None) -> PlannerDecision:
    if state.get("objective") != "book_appointment":
        return decision
    previous = state.pop("pending_appointment_slot", None)
    previous_iso = state.pop("pending_slot_iso", None)
    if decision.action in {"SAFETY_STOP", "HUMAN_HANDOFF"}:
        return decision
    if decision.reason in {"max_turns_reached", "max_duration_reached", "already_completed"}:
        return decision
    known = state.get("known_fields", {})
    slot = [known.get("preferred_date"), known.get("preferred_time")]
    answer = booking_answer(utterance)
    if (previous or state.get("sales_stage") == "booking") and answer in _NO:
        state["appointment_declined"] = True
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="appointment_declined", target_field=None, answer_question_first=False, rag_query=None)
    if state.get("ambiguous_clock") and not extraction.detected_question and not extraction.objection:
        return replace(decision, action="ASK_FIELD", reason="clarify_meridiem", target_field="preferred_time")
    if decision.action in {"CLARIFY", "CONFIRM_FIELD", "HANDLE_OBJECTION"}:
        return decision
    if decision.action != "COMPLETE_OBJECTIVE":
        return decision
    if extraction.detected_question or extraction.objection:
        return replace(decision, action="DEFER_QUESTION", reason="appointment_question_unresolved",
                       target_field=None, answer_question_first=extraction.detected_question,
                       rag_query=extraction.rewritten_query if extraction.question_type == "business_knowledge" else None)
    for key in ("preferred_date", "preferred_time"):
        if not known.get(key):
            if state.get("field_ask_counts", {}).get(key, 0) >= 2:
                return replace(decision, action="DEFER_QUESTION", reason="appointment_details_missing", target_field=None)
            return replace(decision, action="ASK_FIELD", reason="missing_appointment_slot", target_field=key)
    if state.get("pending_confirmation"):
        return replace(decision, action="DEFER_QUESTION", reason="appointment_question_unresolved", target_field=None)
    if state.get("live_real_call"):
        try:
            exact = parse_confirmed_slot(*slot, timezone=state.get("timezone") or "Asia/Kolkata", now=now)
        except ZoneInfoNotFoundError:
            return replace(decision, action="DEFER_QUESTION", reason="appointment_availability_unverified", target_field=None)
        except ValueError:
            # Ask for the date again if it cannot represent a future day.
            try:
                parse_confirmed_slot(slot[0], "23:59", timezone=state.get("timezone") or "Asia/Kolkata", now=now)
            except ValueError:
                key = "preferred_date"
            else:
                key = "preferred_time"
            known.pop(key, None)
            state.setdefault("missing_fields", []).append(key)
            if state.get("field_ask_counts", {}).get(key, 0) >= 2:
                return replace(decision, action="DEFER_QUESTION", reason="appointment_details_missing", target_field=None)
            return replace(decision, action="ASK_FIELD", reason="missing_appointment_slot", target_field=key)
        if previous == slot and answer in _YES and previous_iso == exact.isoformat():
            known["preferred_date"] = exact.date().isoformat()
            known["preferred_time"] = exact.strftime("%H:%M")
            return replace(decision, action="COMPLETE_OBJECTIVE", reason="appointment_slot_confirmed",
                           target_field=None, answer_question_first=False, rag_query=None)
        state["pending_slot_iso"] = exact.isoformat()
    elif previous == slot and answer in _YES:
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="appointment_slot_confirmed",
                       target_field=None, answer_question_first=False, rag_query=None)
    state["pending_appointment_slot"] = slot
    return replace(decision, action="ASK_FIELD", reason="confirm_appointment_slot", target_field=None)


def recap_slot(state: dict, language: str) -> str:
    from jkr_conversation.language import get_language_profile, lang_prefix
    date, time = state["pending_appointment_slot"]
    if state.get("pending_slot_iso"):
        exact = datetime.fromisoformat(state["pending_slot_iso"])
        if exact.utcoffset().total_seconds() == 19800 and state.get("timezone", "Asia/Kolkata") in ("Asia/Kolkata", "Asia/Calcutta"):
            time += " IST"
        if date not in {"today", "tomorrow"} and not date.startswith(str(exact.year)):
            time += f" ({exact:%d %B})"
    profile = get_language_profile(language)
    if profile.code == "te-en-IN":
        return f"{date}, {time}కి మీ appointment book చేయనా అండి?"
    if profile.code == "hi-en-IN":
        return f"क्या मैं {date}, {time} के लिए आपका appointment book कर दूँ?"
    return {
        "te": f"{date}, {time}కి మీ అపాయింట్‌మెంట్ ఖరారు చేయమంటారా అండి?",
        "hi": f"क्या मैं {date}, {time} के लिए आपका अपॉइंटमेंट पक्का कर दूँ?",
        "en": f"Shall I book your appointment for {date} at {time}?",
    }[lang_prefix(language)]

