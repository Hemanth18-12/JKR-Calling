"""Deterministic opening and interest gate for live outbound sales calls."""
from __future__ import annotations
import re
from dataclasses import replace
from jkr_conversation.language import get_language_profile, lang_prefix

SALES_OBJECTIVES = {"qualify_lead", "book_appointment"}
YES = {"yes", "yes please", "i am interested", "i'm interested", "interested", "sure", "okay", "ok",
       "confirm", "confirm it", "book it", "yes book it", "అవును", "అవునండి", "అవును అండి", "ఆసక్తి ఉంది", "ఇంట్రెస్ట్ ఉంది", "నాకు ఇంట్రెస్ట్ ఉంది", "interest ఉంది", "సరే", "हाँ", "हां", "हाँ जी", "जी हाँ", "रुचि है", "ठीक है"}
NO = {"no", "no thanks", "not interested", "i am not interested", "i'm not interested", "not now",
      "వద్దు", "ఆసక్తి లేదు", "లేదు", "కాదు", "నాకు ఆసక్తి లేదు", "ఇంట్రెస్ట్ లేదు", "interest లేదు", "నాకు ఇంట్రెస్ట్ లేదు", "వద్దండి", "नहीं", "नही", "रुचि नहीं है", "अभी नहीं"}

# Interest in learning about a product is not acceptance of an
# appointment. Keep these responses in the interest gate only.
_INTEREST_ONLY = {"i am interested", "i'm interested", "interested", "ఆసక్తి ఉంది", "ఇంట్రెస్ట్ ఉంది",
                  "నాకు ఇంట్రెస్ట్ ఉంది", "interest ఉంది", "रुचि है"}


def product_label(description: str | None) -> str | None:
    # Do not treat the entire description or a promotional script as a product name.
    match = re.search(r"(?im)^\s*(?:product|service)(?: name)?\s*:\s*([^\r\n]+)", description or "")
    if not match:
        return None
    label = match.group(1).strip()
    return label if 0 < len(label) <= 100 and not re.search(r"[%{}]|\.\.|\bdiscount\b", label, re.I) else None

def sales_opening(business: str, product: str | None, language: str) -> str:
    profile = get_language_profile(language)
    if profile.code == "te-en-IN":
        subject = product or "మా products and services"
        return f"హాయ్ అండి, నేను {business} నుంచి మాట్లాడుతున్న AI assistant ని. {subject} గురించి తెలుసుకోవాలనే interest ఉందా అండి?"
    if profile.code == "hi-en-IN":
        subject = product or "हमारे products और services"
        return f"नमस्ते जी, मैं {business} से AI assistant हूँ। क्या आपको {subject} के बारे में जानने में interest है?"
    prefix = profile.base_language
    if product:
        return {
            "en": f"Hello, I'm an AI assistant from {business}, calling about {product}. Would you be interested?",
            "te": f"నమస్కారం అండి, నేను {business} తరఫున మాట్లాడుతున్న ఏఐ సహాయకుడిని. {product} గురించి తెలుసుకోవడానికి మీకు ఆసక్తి ఉందా?",
            "hi": f"नमस्कार, मैं {business} का एआई सहायक हूँ। क्या आप {product} के बारे में जानना चाहेंगे?",
        }[prefix]
    return {
        "en": f"Hello, I'm an AI assistant from {business}. Would you be interested in learning about our products or services?",
        "te": f"నమస్కారం అండి, నేను {business} తరఫున మాట్లాడుతున్న ఏఐ సహాయకుడిని. మా ఉత్పత్తులు లేదా సేవల గురించి తెలుసుకోవడానికి ఆసక్తి ఉందా?",
        "hi": f"नमस्कार, मैं {business} का एआई सहायक हूँ। क्या आप हमारे उत्पादों या सेवाओं के बारे में जानना चाहेंगे?",
    }[prefix]

def stage_question(stage: str, language: str) -> str:
    profile = get_language_profile(language)
    if profile.code == "te-en-IN":
        return {
            "interest": "మీకు interest ఉందా అండి?",
            "offer": "మీ కోసం ఒక appointment schedule చేయనా అండి?",
            "date": "మీకు ఏ date సూట్ అవుతుంది అండి?",
            "declined": "సరే అండి, no problem. మీ time ఇచ్చినందుకు thanks!",
        }[stage]
    if profile.code == "hi-en-IN":
        return {
            "interest": "क्या आपको इसमें interest है जी?",
            "offer": "क्या आपके लिए एक appointment schedule कर दूँ?",
            "date": "आपके लिए कौन सी date सही रहेगी?",
            "declined": "ठीक है जी, कोई बात नहीं। आपके time के लिए धन्यवाद!",
        }[stage]
    return {
        "interest": {"en": "Would you be interested?", "te": "మీకు ఆసక్తి ఉందా అండి?", "hi": "क्या आपको इसमें रुचि है?"},
        "offer": {"en": "Would you like to schedule an appointment?", "te": "మీకు ఒక అపాయింట్‌మెంట్ ఏర్పాటు చేయమంటారా?", "hi": "क्या आप अपॉइंटमेंट लेना चाहेंगे?"},
        "date": {"en": "Which date works for you?", "te": "మీకు ఏ రోజు వీలుగా ఉంటుంది అండి?", "hi": "आपके लिए कौन सी तारीख ठीक रहेगी?"},
        "declined": {"en": "Of course, no problem. Thank you for your time.", "te": "సరే అండి, పర్వాలేదు. మీ సమయానికి ధన్యవాదాలు.", "hi": "ठीक है, कोई बात नहीं। आपके समय के लिए धन्यवाद।"},
    }[stage][lang_prefix(language)]

def guard_sales(decision, *, state: dict, extraction, utterance: str):
    stage = state.get("sales_stage")
    if stage not in {"interest", "offer"}:
        return decision
    if decision.action in {"SAFETY_STOP", "HUMAN_HANDOFF"} or decision.reason in {"max_turns_reached", "max_duration_reached"}:
        return decision
    answer = utterance.strip().casefold().rstrip(".!।").strip()
    if not extraction.detected_question and answer in NO:
        state["sales_stage"] = "declined"
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="sales_declined", target_field=None, rag_query=None, answer_question_first=False)
    if (not extraction.detected_question and not extraction.objection and answer in YES
            and (stage == "interest" or answer not in _INTEREST_ONLY)):
        if stage == "interest":
            state["sales_stage"] = "offer"
            state["product_interest"] = "interested"
            return replace(decision, action="ASK_FIELD", reason="sales_offer", target_field=None, rag_query=None, answer_question_first=False)
        state["sales_stage"] = "booking"
        state["objective"] = "book_appointment"
        state["known_fields"] = {"reason_for_visit": state.get("product_label") or "Product or service consultation"}
        state["field_confidence"] = {"reason_for_visit": 1.0}
        state["field_ask_counts"] = {}
        state["pending_confirmation"] = None
        state["uncertain_fields"] = []
        state["missing_fields"] = ["preferred_date", "preferred_time"]
        return replace(decision, action="ASK_FIELD", reason="sales_date", target_field="preferred_date", rag_query=None, answer_question_first=False)
    # Questions and concerns remain eligible for grounded answers, never booking.
    return replace(decision, action="ASK_FIELD", reason="sales_wait_" + stage, target_field=None)

