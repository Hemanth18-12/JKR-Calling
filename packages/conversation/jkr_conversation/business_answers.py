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
    "description": r"\b(?:what is your company|who are you|tell me about (?:your|the) (?:business|company|clinic|store))\b|మీ కంపెనీ|आपकी कंपनी",
    "Doctor availability": r"(?:doctors?.{0,25}availab|available doctors|డాక్టర్.*అందుబాటు|डॉक्टर.*उपलब्ध)",
    "Departments": r"\bdepartments?\b|విభాగాలు|विभाग",
    "Packages": r"\bpackages?\b|ప్యాకేజీ|पैकेज",
    "Appointment duration": r"appointment duration|how long (?:is|does) (?:an |the )?appointment",
    "location": r"\b(?:address|location|directions|map|maps|nearest branch|where (?:are you|is your|is the)|where.*located|where.*branch)\b|చిరునామా|లొకేషన్|ఎక్కడ|లోकेशन|लोकेशन|पता कहाँ|कहाँ|कहां|पता बत|address kya|ekkada",
    "offer": r"\b(?:discounts?|offers?|deals?|coupons?)\b|రాయితీ|ఆఫర్|డిస్కౌంట్|छूट|ऑफ़र|ऑफर|डिस्काउंट",
    "hours": r"\b(?:opening hours|working hours|business hours|hours|timings?|when do you open|when do you close|what time do you (?:open|close)|open (?:today|tomorrow|on \w+))\b|పని వేళలు|ఎప్పుడు తెరుస్తారు|సమయాలు|తెరిచి|ఎన్ని గంటల వరకు|कब खुल|कब बंद|खुलने का समय|कितने बजे तक",
    "prices": r"\b(?:fees?|costs?|charges?|prices?|pricing|how much)\b|ధర|ఎంత ఖర్చు|ఫీజు|రుసుము|कीमत|शुल्क|फीस|कितना खर्च",
    "services": (
        r"\b(?:(?:which|what(?: are)?|list|about|explain|details of) (?:the |your |all )?(?:dental )?"
        r"(?:services|products|courses)|what do you offer|services available|services offered|what do you (?:do|sell))\b"
        r"|మీ services|आपकी services|సేవలు|ఉత్పత్తులు|సర్వీసులు|ఏ సేవలు|ఏమేం సేవలు|सेवाएँ|सेवाएं|सर्विस|उत्पाद|क्या सेवाएं"
    ),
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


def approved_context(state: dict, question: str, now: datetime) -> str:
    """Select complete facts from the pinned call snapshot. Never clip prices or conditions."""
    import json

    profile = state.get("business_profile")
    if not isinstance(profile, dict) or not profile:
        return ""
    rows = [(k, profile.get(k)) for k in (
        "category", "description", "services", "prices", "hours", "channels", "phone", "email", "website",
    )]
    if profile.get("offer") and _current_offer(profile, now):
        rows.append(("current offer", f'{profile["offer"]} through {profile["offer_expires"]}'))
    rows.extend((f"facts.{k}", v) for k, v in (profile.get("facts") or {}).items())
    text = question.casefold()
    branches = profile.get("branches") or []
    named = [b for b in branches if _matches(b, text)]
    for branch in named or branches:
        if named or len(branches) == 1 or branch.get("name") == state.get("selected_branch"):
            rows.append(("branch", {k: v for k, v in branch.items() if k != "maps_url"}))
        elif not named:
            rows.append(("branch option", branch.get("name")))
    words = set(re.findall(r"\w{3,}", text)) - {"what", "which", "you", "the", "are", "your", "have"}
    def score(row):
        return len(words.intersection(re.findall(r"\w+", str(row).casefold())))

    lines = []
    remaining = 3200
    for key, value in sorted(rows, key=score, reverse=True):
        if value:
            line = json.dumps([key, value], ensure_ascii=False)
            if len(line) + 1 <= remaining:
                lines.append(line)
                remaining -= len(line) + 1
    return "\n".join(lines)


def overview(state: dict, now: datetime) -> str:
    profile = state.get("business_profile") or {}
    catalog = profile.get("services") or profile.get("description")
    if not catalog:
        return ""
    language = get_language_profile(state.get("language", "en-IN")).code
    name = state.get("business_identity") or profile.get("category", "")
    offer = profile.get("offer") if _current_offer(profile, now) else ""
    detail = catalog.rstrip(".")
    if profile.get("services"):
        items = re.split(r"[,;]\s+|\n+", detail)
        if len(items) > 3 and all(len(item.split()) <= 6 for item in items):
            detail = ", ".join(items[:3])
    if offer and len(detail) + len(offer) < 220:
        detail += f" — {offer.rstrip('.')}"
    english = f"at {name}, we offer {detail}" if profile.get("services") else f"{name} — {detail}"
    return {
        "en-IN": f"Thank you, {english}. What would you like to know more about?",
        "te-IN": f"ధన్యవాదాలు అండి, {name}లో {detail} అందుబాటులో ఉన్నాయి. దేని గురించి మరింత తెలుసుకోవాలనుకుంటున్నారు?",
        "te-en-IN": f"థాంక్స్ అండి, {name}లో {detail} available అండి. మీకు దేని గురించి details కావాలి?",
        "hi-IN": f"धन्यवाद, {name} में {detail} उपलब्ध हैं। आप किसके बारे में और जानना चाहेंगे?",
        "hi-en-IN": f"थैंक्स, {name} में {detail} available हैं। आपको किसकी details चाहिए?",
    }[language]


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
    # A named published fact can answer a direct definition question. Never
    # infer a treatment, price or diagnosis from a partial catalogue match.
    if not topics:
        definition = re.fullmatch(
            r"(?:(?:can you )?explain what (?:a |an )?(.+?) is|what is (?:a |an )?(.+?)|"
            r"(.+?) (?:అంటే ఏమిటి|అంటే ఏంటి|क्या है))[?.!।]*", text,
        )
        if definition:
            subject = next(part for part in definition.groups() if part)
            for key, value in (profile.get("facts") or {}).items():
                if key.casefold() == subject and value:
                    return BusinessAnswer(key, value, f"facts.{key}")
    if not topics and re.search(r"\b(?:which|what|who) doctors?\b", text):
        topics.add("Doctors")
    if not topics and re.search(r"\b(?:explain|repeat|say|tell).*(?:in telugu|in hindi)\b", text):
        if state.get("last_business_topic"):
            topics.add(state["last_business_topic"])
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
    use_branch = topic == "location" or named or state.get("selected_branch") or not profile.get(topic)
    if topic in {"location", "hours", "services"} and branches and use_branch:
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
    if topic in {"offer", "prices", "hours", "services", "description"}:
        value = profile.get(topic)
        source = topic
    else:
        value = (profile.get("facts") or {}).get(topic)
        source = f"facts.{topic}"
    if not value:
        return unknown if topic == "offer" else None  # let normal document retrieval try
    if topic == "services":
        catalog = value.rstrip(".")
        items = re.split(r"[,;]\s+|\n+", catalog)
        if (len(items) > 3 and all(len(item.split()) <= 6 for item in items)
                and not re.search(r"\b(?:all|list|every|full)\b|అన్నీ|सभी", text)):
            catalog = ", ".join(items[:3])
        return BusinessAnswer(topic, {
            "en-IN": f"We offer {catalog}.",
            "te-IN": f"మా దగ్గర {catalog} అందుబాటులో ఉన్నాయి అండి.",
            "te-en-IN": f"మా దగ్గర {catalog} available అండి.",
            "hi-IN": f"हमारे यहाँ {catalog} उपलब्ध हैं।",
            "hi-en-IN": f"हमारे यहाँ {catalog} available हैं।",
        }[language], source)
    if topic == "prices":
        # Keep comma-formatted numbers and offer conditions intact.
        entries = re.split(r"[;\n]", value)
        specific = re.search(r"how much (?:does|is) (.+?)(?: cost)?[?.!]*$", text)
        if specific:
            terms = set(re.findall(r"\w+", specific[1])) - {"the", "a", "an", "your", "it", "that"}
            if terms and not terms.issubset(re.findall(r"\w+", value.casefold())):
                return None  # Let document retrieval check before quoting unrelated rates.
        # Python's word class splits Indic vowel marks. Prefer a complete
        # published label before the amount over partial word matching.
        matches = []
        for entry in entries:
            label = re.split(r"[₹0-9]", entry, maxsplit=1)[0].strip(" :-").casefold()
            if label and re.search(r"(?<!\w)" + re.escape(label) + r"(?!\w)", text):
                matches.append(entry.strip())
        if not matches:
            matches = [entry.strip() for entry in entries if any(
                word in re.findall(r"\w+", text) for word in re.findall(r"\w{4,}", entry.casefold())
            )]
        if len(matches) == 1 and all(re.search(r"\d", entry) for entry in entries):
            value = matches[0]
    if topic == "description":
        value = f'{state.get("business_identity", "")} — {value}'
    if topic == "Doctor availability":
        # A posted schedule is not proof of an open appointment today.
        schedule = {"en-IN": "Published schedule", "te-IN": "ప్రకటించిన సమయాలు",
                    "hi-IN": "निर्धारित समय", "te-en-IN": "Doctor timings", "hi-en-IN": "Doctor timings"}
        value = f"{schedule[language]} — {value}"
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
