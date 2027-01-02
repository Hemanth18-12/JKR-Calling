"""High-confidence, local boundaries for calls representing one business.

Ambiguous topics go to the existing grounded generator, including definitions of
services. Caller ID is never authority to view or edit an existing appointment.
"""
from __future__ import annotations

import re

from jkr_conversation.business_answers import BusinessAnswer
from jkr_conversation.language import get_language_profile

# A task unrelated to a clinic could be relevant to a training or service business.
# Only redirect these high-confidence cases when the public offering has no match.
_PATTERNS = (
    (r"\bprime minister\b|ప్రధానమంత్రి|प्रधानमंत्री", r"government|civics|politics|prime minister|ప్రధానమంత్రి|प्रधानमंत्री"),
    (r"\b(?:java|python|javascript|c\+\+|coding|programming)\b.{0,40}(?:question|problem|code|program|help|solve|debug|సమస్య|प्रश्न|सवाल)"
     r"|(?:write|solve|debug|generate).{0,40}\b(?:code|java|python|javascript|program)\b"
     r"|ప్రోగ్రామింగ్|కోడింగ్|प्रोग्रामिंग|कोडिंग",
     r"\b(?:coding|code|software|java|python|programming|computer science|javascript)\b|ప్రోగ్రామింగ్|प्रोग्रामिंग"),
    (r"\b(?:weather forecast|tomorrow.s weather|weather today|what.s the weather|will it rain)\b|వాతావరణం|मौसम",
     r"weather|forecast|meteorology|outdoor|वातावरण|मौसम|వాతావరణం"),
    (r"\b(?:cricket score|who won the match|football score|ipl score)\b|మ్యాచ్ స్కోర్|मैच का स्कोर",
     r"sports?|cricket|football|match|screening|स्पोर्ट्स|క్రికెట్"),
    (r"\b(?:tell me (?:a |another )?joke|write (?:a |me a )?poem|sing (?:me )?a song)\b|జోక్ చెప్ప|चुटकुला सुन",
     r"entertainment|music|poetry|comedy|performing arts|संगीत|సంగీతం"),
)
_TOPICS = tuple((re.compile(query), re.compile(domain)) for query, domain in _PATTERNS)
_SWITCH = re.compile(
    r"\b(?:switch|transfer|connect|route|take) (?:me |us )?(?:back )?to\b|"
    r"(?:వేరే|మరో).{0,20}(?:కలప|మార్చ)|दूसर.{0,24}(?:जोड़|मिला)"
)
_APPOINTMENT = re.compile(r"appointment|booking|reservation|అపాయింట్|బుకింగ్|अपॉइंट|अपोइंट|बुकिंग")
_CHANGE = re.compile(r"\b(?:cancel|reschedule|rebook|move|change|postpone|shift)\b|రద్దు|మార్చ|బదులు|रद्द|बदल|कैंसिल")
_POLICY = re.compile(r"policy|charge|fees?|terms|how (?:can|do)|విధానం|నియమ|नियम|नीति")
_CALLBACK = {
    "en-IN": "Only staff can verify and change an existing booking. Would you like a callback?",
    "te-IN": "పాత అపాయింట్‌మెంట్ మార్చాలంటే మా సిబ్బంది వివరాలు నిర్ధారించాలి. మీకు తిరిగి ఫోన్ చేయమంటారా?",
    "te-en-IN": "Existing booking మార్చాలంటే మా team verify చేయాలి అండి. Callback కావాలా?",
    "hi-IN": "पहले से तय समय में बदलाव के लिए हमारी टीम को जाँच करनी होगी। क्या हम आपको फ़ोन करें?",
    "hi-en-IN": "Existing booking में बदलाव के लिए हमारी team को verify करना होगा। Callback चाहिए?",
}
_DIRECT = {
    "en-IN": "Please contact the business directly so staff can verify your request. I haven't made any changes.",
    "te-IN": "వివరాల నిర్ధారణ కోసం మా సిబ్బందిని నేరుగా సంప్రదించండి అండి. నేను ఏ మార్పూ చేయలేదు.",
    "te-en-IN": "Verification కోసం మా team ని direct గా contact చేయండి అండి. నేను ఏ change చేయలేదు.",
    "hi-IN": "कृपया जाँच के लिए हमारी टीम से सीधे संपर्क करें। मैंने कोई बदलाव नहीं किया है।",
    "hi-en-IN": "Verification के लिए हमारी team से directly contact करें। मैंने कोई change नहीं किया है।",
}
_REDIRECT = {
    "en-IN": "I'm here to help with {name}.",
    "te-IN": "నేను {name} గురించి మీకు సహాయం చేయగలను అండి.",
    "te-en-IN": "నేను {name} గురించి మీకు help చేయగలను అండి.",
    "hi-IN": "मैं {name} से जुड़े सवालों में आपकी मदद कर सकता हूँ।",
    "hi-en-IN": "मैं {name} से जुड़े सवालों में आपकी help कर सकता हूँ।",
}
_NEXT = {
    "en-IN": "What would you like to know about our services or prices?",
    "te-IN": "మా సేవలు లేదా ధరల గురించి ఏమైనా తెలుసుకోవాలా?",
    "te-en-IN": "మా services లేదా prices గురించి తెలుసుకోవాలా?",
    "hi-IN": "हमारी सेवाओं या कीमतों के बारे में क्या जानना चाहेंगे?",
    "hi-en-IN": "हमारी services या prices के बारे में कुछ जानना चाहेंगे?",
}


def _unrelated(state: dict, text: str) -> bool:
    for query, domain in _TOPICS:
        if query.search(text):
            profile = state.get("business_profile") or {}
            fields = (state.get("business_identity"), state.get("service_name"), state.get("product_label"),
                      profile.get("category"), profile.get("description"), profile.get("services"),
                      profile.get("facts"))
            return not any(domain.search(str(value).casefold()) for value in fields if value)
    return False


def boundary(state: dict, text: str, *, business: str, allow_callback: bool) -> BusinessAnswer | None:
    lang = get_language_profile(state.get("language", "en-IN")).code
    inbound = state.get("inbound_call")
    if inbound and _CHANGE.search(text) and not _POLICY.search(text):
        # A caller can correct a proposal before consent. Existing visits require staff verification.
        proposed = bool(state.get("pending_appointment_slot")) and not re.search(
            r"already|existing|confirmed|previous|reschedule|rebook|పాత|ముందే|पहले|पुरानी", text
        )
        if not proposed and (_APPOINTMENT.search(text) or "reschedule" in text):
            return BusinessAnswer("staff_change", (_CALLBACK if allow_callback else _DIRECT)[lang])
    switch = inbound and _SWITCH.search(text) and not re.search(
        r"english|telugu|hindi|తెలుగు|हिंदी|department|doctor|branch|team|staff", text
    )
    if not switch and not _unrelated(state, text):
        return None
    return redirect(state, business)


def redirect(state: dict, business: str) -> BusinessAnswer:
    lang = get_language_profile(state.get("language", "en-IN")).code
    name = state.get("business_identity") or business
    prefix = _REDIRECT[lang].format(name=name) + " " if name else ""
    followup = _NEXT[lang]
    if state.get("sales_stage") == "booking" or state.get("pending_appointment_slot"):
        from jkr_conversation.objectives import get_objective

        known = state.get("known_fields", {})
        for field in get_objective("book_appointment").fields:
            if field.key not in known:
                followup = field.question.get(lang) or field.question[get_language_profile(lang).base_language]
                break
        else:
            followup = {
                "en-IN": "Shall we review your proposed appointment time?",
                "te-IN": "మీరు కోరిన సమయం మళ్లీ చూద్దామా?",
                "te-en-IN": "మీ appointment time మళ్లీ చూద్దామా అండి?",
                "hi-IN": "आपका चुना हुआ समय फिर से देख लें?",
                "hi-en-IN": "आपका appointment time फिर से देख लें?",
            }[lang]
    return BusinessAnswer("business_redirect", prefix + followup)


def no_callback(state: dict) -> BusinessAnswer:
    return BusinessAnswer("callback_disabled", _DIRECT[get_language_profile(state.get("language", "en-IN")).code])
