"""Deterministic opening and interest gate for live outbound sales calls."""
from __future__ import annotations
import re
from dataclasses import replace
from jkr_conversation.language import get_language_profile, lang_prefix

SALES_OBJECTIVES = {"qualify_lead", "book_appointment"}
YES = {
    "yes", "yes please", "i am interested", "i'm interested", "interested", "sure", "okay", "ok",
    "yeah", "yep", "yup", "confirm", "confirm it", "book it", "yes book it",
    "avunu", "avunandi", "sari", "sare", "ha", "haan",
    "అవును", "అవునండి", "అవును అండి", "హా", "హాం", "ఆసక్తి ఉంది", "ఇంట్రెస్ట్ ఉంది", "నాకు ఇంట్రెస్ట్ ఉంది", "interest ఉంది", "సరే", "సరే అండి",
    "हाँ", "हां", "हाँ जी", "जी हाँ", "रुचि है", "ठीक है",
}
NO = {
    "no", "no thanks", "no thank you", "nope", "not interested", "i am not interested", "i'm not interested", "not now",
    "ledu", "kaadu", "nahi", "nahin", "vaddu",
    "వద్దు", "వద్దండి", "ఆసక్తి లేదు", "లేదు", "లేదండి", "లేదు అండి", "కాదు", "కాదండి", "నహి",
    "నాకు ఆసక్తి లేదు", "ఇంట్రెస్ట్ లేదు", "interest లేదు", "నాకు ఇంట్రెస్ట్ లేదు",
    "नहीं", "नही", "रुचि नहीं है", "अभी नहीं",
}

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
        return f"హాయ్ అండి, నేను {business} నుంచి మాట్లాడుతున్న AI assistant ని. {subject} గురించి చెప్పడానికి call చేశాను. ఇప్పుడు మాట్లాడటానికి time ఉందా అండి?"
    if profile.code == "hi-en-IN":
        subject = product or "हमारे products और services"
        return f"नमस्ते जी, मैं {business} से AI assistant हूँ। {subject} के बारे में बताने के लिए call किया है। अभी बात करने का time है?"
    prefix = profile.base_language
    if product:
        return {
            "en": f"Hello, I'm an AI assistant from {business}, calling about {product}. Is now a good time to talk?",
            "te": f"నమస్కారం అండి, నేను {business} నుంచి మాట్లాడుతున్న ఏఐ సహాయకుడిని. {product} గురించి మాట్లాడదామని ఫోన్ చేశాను. ఇప్పుడు మాట్లాడవచ్చా?",
            "hi": f"नमस्ते, मैं {business} से एआई सहायक बोल रहा हूँ। {product} के बारे में बात करने के लिए फ़ोन किया है। क्या अभी बात कर सकते हैं?",
        }[prefix]
    return {
        "en": f"Hello, I'm an AI assistant from {business}. I’m calling about our services. Is now a good time to talk?",
        "te": f"నమస్కారం అండి, నేను {business} నుంచి మాట్లాడుతున్న ఏఐ సహాయకుడిని. మా సేవల గురించి మాట్లాడదామని ఫోన్ చేశాను. ఇప్పుడు మాట్లాడవచ్చా?",
        "hi": f"नमस्ते, मैं {business} से एआई सहायक बोल रहा हूँ। हमारी सेवाओं के बारे में बात करने के लिए फ़ोन किया है। क्या अभी बात कर सकते हैं?",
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
    if stage not in {"permission", "interest", "offer"}:
        return decision
    if decision.action in {"SAFETY_STOP", "HUMAN_HANDOFF"} or decision.reason in {"max_turns_reached", "max_duration_reached"}:
        return decision
    answer = utterance.strip().casefold().rstrip(".!।").strip()
    if not extraction.detected_question and answer in NO:
        state["sales_stage"] = "declined"
        return replace(decision, action="COMPLETE_OBJECTIVE", reason="sales_declined", target_field=None, rag_query=None, answer_question_first=False)
    if (not extraction.detected_question and not extraction.objection and answer in YES
            and (stage == "interest" or answer not in _INTEREST_ONLY)):
        if stage == "permission" and answer not in _INTEREST_ONLY:
            state["sales_stage"] = "interest"
            return replace(decision, action="ASK_FIELD", reason="sales_interest", target_field=None, rag_query=None, answer_question_first=False)
        if stage in {"permission", "interest"}:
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
    if stage == "permission":
        state["sales_stage"] = "interest"
        stage = "interest"
    # Questions and concerns remain eligible for grounded answers, never booking.
    return replace(decision, action="ASK_FIELD", reason="sales_wait_" + stage, target_field=None)



def outbound_opening(business: str, objective: str, product: str | None, language: str) -> str:
    """Use only public, stable speech in greetings. Save personal context for verified callers."""
    if objective in SALES_OBJECTIVES:
        return sales_opening(business, product, language)
    subjects = {
        "collect_feedback": ("your feedback", "మీ అభిప్రాయం", "आपकी राय", "మీ feedback", "आपके feedback"),
        "renewal_reminder": ("renewal options", "మీ ప్లాన్ పునరుద్ధరణ", "नवीनीकरण के विकल्प", "మీ renewal options", "आपके renewal options"),
        "callback": ("your callback request", "మీరు కోరిన కాల్ బ్యాక్", "आपके callback अनुरोध", "మీ callback request", "आपकी callback request"),
    }
    en, te, hi, te_mix, hi_mix = subjects.get(
        objective, ("our support services", "మా సహాయ సేవలు", "हमारी सहायता सेवाओं", "మా support services", "हमारी support services")
    )
    return {
        "en-IN": f"Hi, I'm an AI assistant from {business}. I'm calling about {en}. Is this a good time?",
        "te-IN": f"నమస్కారం అండి, నేను {business} నుంచి మాట్లాడుతున్న ఏఐ సహాయకుడిని. {te} గురించి మాట్లాడాలని ఫోన్ చేశాను. ఇప్పుడు మాట్లాడవచ్చా?",
        "hi-IN": f"नमस्ते, मैं {business} से एआई सहायक बोल रहा हूँ। {hi} के बारे में फ़ोन किया है। क्या अभी बात कर सकते हैं?",
        "te-en-IN": f"హాయ్ అండి, నేను {business} నుంచి మాట్లాడుతున్న AI assistant ని. {te_mix} గురించి call చేశాను. ఇప్పుడు మాట్లాడటానికి time ఉందా?",
        "hi-en-IN": f"नमस्ते जी, मैं {business} से AI assistant हूँ। {hi_mix} के बारे में call किया है। क्या अभी बात करना convenient है?",
    }[get_language_profile(language).code]
