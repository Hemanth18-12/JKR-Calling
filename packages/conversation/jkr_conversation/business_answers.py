"""Resolve short factual questions from the current call's published business profile.

No external requests, caller-location inference, document execution, or global cache.
A question may interrupt a booking but never authorizes a booking or a message.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from jkr_conversation.language import get_language_profile

_TOPICS = {
    "location": r"\b(?:address|location|directions|map|maps|nearest branch|where (?:are you|is your|is the)|where.*located|where.*branch)\b|చిరునామా|లొకేషన్|ఎక్కడ|లోकेशन|लोकेशन|पता कहाँ|कहाँ|कहां|पता बत|address kya|ekkada",
    "offer": r"\b(?:discounts?|offers?|deals?|coupons?)\b|రాయితీ|ఆఫర్|డిస్కౌంట్|छूट|ऑफ़र|ऑफर|डिस्काउंट",
    "hours": r"\b(?:opening hours|working hours|business hours|hours|timings?|when do you open|when do you close|what time do you (?:open|close)|open (?:today|tomorrow|on \w+))\b|పని వేళలు|ఎప్పుడు తెరుస్తారు|సమయాలు|తెరిచి|ఎన్ని గంటల వరకు|कब खुल|कब बंद|खुलने का समय|कितने बजे तक",
    "prices": r"\b(?:fees?|costs?|charges?|prices?|pricing|how much)\b|ధర|ఎంత ఖర్చు|ఫీజు|రుసుము|कीमत|शुल्क|फीस|कितना खर्च",
    "services": r"\b(?:what (?:services|products|courses)|services available|services offered|what do you (?:do|sell))\b|ఏం సేవలు|ఏ సేవలు|ఏమేం సేవలు|कौन सी सेवाएँ|क्या सेवाएं",
    "Delivery charges": r"\b(?:delivery|shipping) (?:fees?|costs?|charges?)\b|డెలివరీ ఛార్జ్|डिलीवरी चार्ज",
    "Warranty": r"\bwarranty\b|వారంటీ|वारंटी",
    "Returns": r"\breturn policy\b|రిటర్న్ పాలసీ|रिटर्न पॉलिसी",
    "Admission deadlines": r"\b(?:admission deadline|last date for admission)\b|చివరి తేదీ|प्रवेश की अंतिम तिथि",
    "Service areas": r"\b(?:service areas?|areas (?:do you|you) cover)\b|ఏ ప్రాంతాల్లో|किन इलाकों",
    "Amenities": r"\bamenities\b|సౌకర్యాలు|सुविधाएं",
    "Cancellation policy": r"\bcancellation policy\b|రద్దు విధానం|रद्द करने की नीति",
    "Menu": r"\bmenu\b|మెనూ|मेन्यू",
}
_PATTERNS = {key: re.compile(value) for key, value in _TOPICS.items()}
_UNKNOWN = {
    "en-IN": "I can't verify that information right now.",
    "te-IN": "ఆ వివరాలు ఇప్పుడు నిర్ధారించలేను అండి.",
    "hi-IN": "अभी मेरे पास इसकी पक्की जानकारी नहीं है।",
    "te-en-IN": "ఆ details ఇప్పుడు confirm చేయలేను అండి.",
    "hi-en-IN": "अभी मेरे पास इसकी confirm details नहीं हैं।",
}
_AREA = {
    "en-IN": "Which area or branch would you prefer?",
    "te-IN": "మీకు ఏ ప్రాంతంలోని శాఖ కావాలి అండి?",
    "hi-IN": "आप किस इलाके की शाखा के बारे में जानना चाहेंगे?",
    "te-en-IN": "మీకు ఏ area లో branch కావాలి అండి?",
    "hi-en-IN": "आप किस area की branch के बारे में जानना चाहेंगे?",
}
_ADDRESS = {
    "en-IN": "Our {branch} address is {value}.",
    "te-IN": "మా {branch} చిరునామా {value}.",
    "hi-IN": "{branch} का पता {value} है।",
    "te-en-IN": "మా {branch} address {value} అండి.",
    "hi-en-IN": "{branch} branch का address {value} है।",
}
_FACT = {
    "en-IN": "Here's what I can confirm. {value}",
    "te-IN": "మా వద్ద ఉన్న వివరాల ప్రకారం, {value}",
    "hi-IN": "हमारी जानकारी के अनुसार, {value}",
    "te-en-IN": "మా details ప్రకారం, {value}",
    "hi-en-IN": "हमारी details के मुताबिक, {value}",
}


@dataclass(frozen=True)
class BusinessAnswer:
    topic: str
    text: str
    source: str | None = None


def _current_offer(profile: dict, now: datetime) -> bool:
    try:
        expiry = date.fromisoformat(profile["offer_expires"])
        local_date = now.astimezone(ZoneInfo(profile["timezone"])).date()
        return local_date <= expiry
    except (TypeError, KeyError, ValueError, ZoneInfoNotFoundError):
        return False


def _matches(branch: dict, text: str) -> bool:
    for field in ("name", "area", "city"):
        value = str(branch.get(field) or "").strip().casefold()
        if value and re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
            return True
    return False


def answer_question(state: dict, utterance: str, now: datetime) -> BusinessAnswer | None:
    profile = state.get("business_profile")
    if not isinstance(profile, dict) or not profile:
        return None
    text = utterance.strip().casefold()
    if not text or len(text) > 160:
        return None
    # Leave objections, urgent cases and action requests to normal contextual handling.
    if re.search(r"\b(?:emergency|pain|urgent|expensive|cancel|reschedule|book|call me|my address|not interested)\b|నొప్పి|दर्द", text):
        return None
    topics = {key for key, pattern in _PATTERNS.items() if pattern.search(text)}
    if "Delivery charges" in topics:
        topics.discard("prices")
    if "offer" in topics and re.search(r"\b(?:do you offer|you offer|what do you offer)\b", text):
        topics.discard("offer")
    branches = profile.get("branches") or []
    named = [b for b in branches if _matches(b, text)]
    pending = state.get("branch_question")
    if not topics and pending and named:
        topics.add(pending)
    if len(topics) != 1:
        return None
    topic = topics.pop()
    language = get_language_profile(state.get("language", "en-IN")).code
    unknown = BusinessAnswer(topic, _UNKNOWN[language])
    state.pop("branch_question", None)
    if topic in {"location", "hours", "services"} and branches:
        if len(named) == 1:
            branch = named[0]
        elif len(branches) == 1:
            branch = branches[0]
        elif not named and state.get("selected_branch") and "nearest" not in text:
            branch = next((b for b in branches if b.get("name") == state["selected_branch"]), None)
        else:
            branch = None
        if branch is None:
            state["branch_question"] = topic
            return BusinessAnswer(topic, _AREA[language])
        state["selected_branch"] = branch.get("name")
        if topic == "location":
            address = branch.get("address")
            if not address:
                return unknown
            value = ", ".join(v for v in (address, branch.get("landmark")) if v)
            return BusinessAnswer(topic, _ADDRESS[language].format(branch=branch.get("name", ""), value=value), "branches.address")
        if branch.get(topic):
            return BusinessAnswer(topic, _FACT[language].format(value=branch[topic]), f"branches.{topic}")
    if topic == "location":
        return unknown
    if topic == "offer" and not _current_offer(profile, now):
        return unknown
    if topic in {"offer", "prices", "hours", "services"}:
        value = profile.get(topic)
        source = topic
    else:
        value = (profile.get("facts") or {}).get(topic)
        source = f"facts.{topic}"
    if not value:
        return unknown if topic == "offer" else None  # let normal document retrieval try
    return BusinessAnswer(topic, _FACT[language].format(value=value), source)


def requests_map(text: str) -> bool:
    """Only a direct request naming both the channel and the item qualifies."""
    text = text.casefold().strip(" .?!")
    if re.search(r"\b(?:not|never|no|don.t|stop|cancel|dont)\b|వద్ద|కాదు|అక్కర్లేదు|పంపక|मत|नहीं|नही", text):
        return False
    if re.search(r"\d|\b(?:him|her|them|their|friend|someone|instead|later|if|another)\b", text):
        return False
    return bool(
        re.search(r"whats[ -]?app|వాట్సా|व्हाट्स", text)
        and re.search(r"\b(?:location|address|maps?|directions)\b|చిరునామా|లొకేషన్|पता|लोकेशन", text)
        and re.search(r"^(?:(?:can|could|would) you )?(?:please )?(?:send|share)\b|పంపండి|పంపించండి|भेजिए|भेज दो|भेजें", text)
    )


def appointment_followup(state: dict) -> str:
    return {
        "en-IN": "What day and time would suit you for an appointment?",
        "te-IN": "మీరు రావడానికి ఏ రోజు, ఏ సమయం అనుకూలం అండి?",
        "te-en-IN": "Appointment కోసం మీకు ఏ రోజు, ఏ time బాగుంటుంది అండి?",
        "hi-IN": "आप किस दिन और कितने बजे आना चाहेंगे?",
        "hi-en-IN": "Appointment के लिए कौन सा दिन और time ठीक रहेगा?",
    }[get_language_profile(state.get("language", "en-IN")).code]
