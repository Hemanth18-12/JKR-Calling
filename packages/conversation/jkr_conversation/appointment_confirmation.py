"""Conservative live appointment confirmation gate, independent of LLM claims."""
from dataclasses import replace

from jkr_conversation.schemas import ExtractionResult, PlannerDecision

_YES = {"yes", "yes please", "yes book it", "please book it", "confirm it", "yes confirm it",
        "అవును", "అవునండి", "సరే బుక్ చేయండి", "ఖరారు చేయండి", "బుక్ చేయండి", "అవును అండి", "సరే book చేయండి", "అవును book చేయండి", "book చేయండి", "confirm చేయండి", "సరే confirm చేయండి",
        "हाँ", "हाँ जी", "हाँ कर दीजिए", "बुक कर दीजिए", "पक्का कर दीजिए"}
_NO = {"no", "no thanks", "not now", "cancel", "కాదు", "వద్దు", "లేదు", "नहीं", "अभी नहीं"}


def guard_live_booking(decision: PlannerDecision, *, state: dict, extraction: ExtractionResult, utterance: str) -> PlannerDecision:
    if state.get("objective") != "book_appointment":
        return decision
    if decision.action in {"SAFETY_STOP", "HUMAN_HANDOFF"}:
        state.pop("pending_appointment_slot", None)
        return decision
    previous = state.pop("pending_appointment_slot", None)
    if decision.reason in {"max_turns_reached", "max_duration_reached", "already_completed"}:
        return decision
    known = state.get("known_fields", {})
    slot = [known.get("preferred_date"), known.get("preferred_time")]
    answer = utterance.strip().lower().rstrip(".!।").strip()
    if previous and answer in _NO:
        state["appointment_declined"] = True
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="appointment_declined", target_field=None, answer_question_first=False, rag_query=None)
    if decision.action in {"CLARIFY", "CONFIRM_FIELD", "HANDLE_OBJECTION"}:
        return decision
    if previous == slot and all(slot) and answer in _YES and not extraction.detected_question and not extraction.objection:
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="appointment_slot_confirmed",
                       target_field=None, answer_question_first=False, rag_query=None)
    if decision.action != "COMPLETE_OBJECTIVE":
        return decision
    for key in ("preferred_date", "preferred_time"):
        if not known.get(key):
            if state.get("field_ask_counts", {}).get(key, 0) >= 2:
                return replace(decision, action="HUMAN_HANDOFF", reason="appointment_details_missing", target_field=None)
            return replace(decision, action="ASK_FIELD", reason="missing_appointment_slot", target_field=key)
    if state.get("pending_confirmation") or extraction.detected_question or extraction.objection:
        return replace(decision, action="DEFER_QUESTION", reason="appointment_question_unresolved", target_field=None)
    state["pending_appointment_slot"] = slot
    return replace(decision, action="ASK_FIELD", reason="confirm_appointment_slot", target_field="preferred_time")


def recap_slot(state: dict, language: str) -> str:
    from jkr_conversation.language import get_language_profile, lang_prefix
    date, time = state["pending_appointment_slot"]
    profile = get_language_profile(language)
    if profile.code == "te-en-IN":
        return f"{date}, {time}కి మీ appointment book చేయనా అండి?"
    if profile.code == "hi-en-IN":
        return f"क्या मैं {date}, {time} के लिए आपका appointment book कर दूँ?"
    return {
        "te": f"{date}, {time}కి మీ అపాయింట్‌మెంట్ ఖరారు చేయమంటారా?",
        "hi": f"क्या मैं {date}, {time} के लिए आपका अपॉइंटमेंट पक्का कर दूँ?",
        "en": f"Shall I book your appointment for {date} at {time}?",
    }[lang_prefix(language)]

