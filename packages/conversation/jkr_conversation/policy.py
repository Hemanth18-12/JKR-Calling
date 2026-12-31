"""Deterministic business-rule backstop — the mechanism that makes "the LLM
cannot override do-not-call" literally true rather than a hopeful prompt
instruction. Consolidates three keyword lists that were previously
independent and could drift: services/voice-worker/app/conversation_engine.py's
HUMAN_HANDOFF_TRIGGERS/NO_MATCH_FALLBACK/HUMAN_HANDOFF_ACK, and
services/intelligence-worker/app/pipeline.py's _DNC_WORDS (which conflated
do-not-call and wrong-number into one signal — split apart here since
jkr_conversation.schemas.ExtractionResult tracks them separately).
"""

from __future__ import annotations

import re
from dataclasses import replace

from jkr_conversation.language import get_language_profile, lang_prefix
from jkr_conversation.schemas import ExtractionResult

DO_NOT_CALL_TRIGGERS = [
    "do not call", "don't call", "don’t call", "stop contacting", "do not call again", "stop calling", "never call",
    "remove my number", "delete my number", "remove number", "take me off", "take off your list",
    "remove me from", "unsubscribe", "dnc", "do not contact",
    "నాకు వద్దు", "call చేయకండి", "కాల్ చేయకండి", "ఫోన్ చేయకండి", "మళ్ళీ కాల్ చేయకండి", "malli call cheyyakandi", "నంబర్ తీసేయండి", "నెంబర్ తీసేయండి",
    "मत करो कॉल", "फोन मत करो", "कॉल मत करो", "कॉल न करें", "दोबारा कॉल मत करना", "कॉल मत करना", "नंबर हटा दो", "लिस्ट से हटाओ", "नंबर डिलीट करो",
]

WRONG_NUMBER_TRIGGERS = [
    "wrong number", "తప్పు నంబర్", "tappu number", "गलत नंबर", "galat number",
]

HUMAN_HANDOFF_TRIGGERS = [
    "speak to a person", "speak to someone", "talk to a human", "speak to a human", "talk to a person", "talk to someone", "real person", "human agent", "speak to a manager",
    "మనిషితో మాట్లాడాలి", "మనిషిని కలపండి", "इंसान से बात", "किसी आदमी से बात करनी है",
]

APPOINTMENT_CONFIRMATION_TRIGGERS = [
    "appointment confirmed",
    "appointment is confirmed",
    "confirm appointment",
    "confirm the appointment",
    "confirm my appointment",
    "confirmed appointment",
    "book the appointment",
    "book my appointment",
    "confirm it",
    "please confirm",
    "appointment confirm",
    "confirm cheyyandi",
    "appointment confirm cheyyandi",
    "అపాయింట్‌మెంట్ కన్ఫర్మ్",
    "అపాయింట్మెంట్ కన్ఫర్మ్",
    "అపాయింట్‌మెంట్ కంఫర్మ్",
    "అపాయింట్మెంట్ కంఫర్మ్",
    "అపాయింట్మెంట్ కంఫర్మ్ చేయండి",
    "అపాయింట్మెంట్ కన్ఫర్మ్ చేయండి",
    "అపాయింట్‌మెంట్ కంఫర్మ్ చేయండి",
    "అపాయింట్‌మెంట్ కన్ఫర్మ్ చేయండి",
    "కన్ఫర్మ్ చేయండి",
    "కంఫర్మ్ చేయండి",
    "బుక్ చేయండి",
    "అపాయింట్మెంట్ బుక్ చేయండి",
    "ఖరారు చేయండి",
    "अपॉइंटमेंट कन्फर्म",
    "अपॉइंटमेंट पक्का",
    "कन्फर्म कर दीजिए",
    "बुक कर दीजिए",
]


# Used when a field's candidate correction is pending confirmation — a short
# yes/no reply resolves it without needing a full extraction call in mock
# mode. Real mode also uses these as a hint alongside the LLM's own
# classification (see extractor.py's _build_prompt).
CONFIRMATION_YES_TRIGGERS = [
    "yes", "avunu", "avunandi", "అవును", "అవునండి", "correct", "ha", "haan", "హా", "హాం",
    "हाँ", "हां", "हाँ जी", "ठीक है", "sari", "sare", "సరే", "సరే అండి", "yeah", "yup", "yep",
    "ok", "okay", "sure",
]
CONFIRMATION_NO_TRIGGERS = [
    "no", "kaadu", "కాదు", "కాదండి", "ledu", "లేదు", "లేదండి", "వద్దు", "వద్దండి",
    "nahi", "nahin", "నహి", "नहीं", "नही", "not that", "wrong", "nope",
]

ACKNOWLEDGEMENT_MAX_WORDS = 3  # mirrors services/voice-worker/app/turn_manager.py's FALSE_INTERRUPTION_MAX_WORDS

DO_NOT_CALL_ACK = {
    "te": "సరే అండి, మిమ్మల్ని మళ్ళీ కాల్ చేయము. ఇబ్బంది కలిగించినందుకు క్షమించండి.",
    "te-en-IN": "సరే అండి, మీకు మళ్ళీ call చేయము. Sorry అండి.",
    "hi": "ठीक है, हम आपको दोबारा कॉल नहीं करेंगे। परेशानी के लिए माफ़ी चाहते हैं।",
    "hi-en-IN": "ठीक है जी, हम आपको दोबारा call नहीं करेंगे। Sorry इसके लिए।",
    "en": "Understood — we won't call you again. Sorry for the inconvenience.",
}

WRONG_NUMBER_ACK = {
    "te": "క్షమించండి అండి, పొరపాటున కాల్ చేశాము.",
    "te-en-IN": "Sorry అండి, wrong number అనుకుంటా.",
    "hi": "माफ़ कीजिए, हमसे गलती से कॉल हो गया।",
    "hi-en-IN": "Sorry जी, लगता है गलत number पर call लग गया।",
    "en": "Sorry about that — we must have the wrong number.",
}

HUMAN_HANDOFF_ACK = {
    "te": "సరే అండి, మా సిబ్బందితో మాట్లాడాలనుకుంటున్నారని అర్థమైంది.",
    "te-en-IN": "సరే అండి, మీరు మా team తో మాట్లాడాలని అర్థమైంది.",
    "hi": "जी, आप हमारी टीम के किसी सदस्य से बात करना चाहते हैं।",
    "hi-en-IN": "ठीक है जी, आप हमारी team से बात करना चाहते हैं।",
    "en": "I understand you'd like to speak with a member of our team.",
}

# Spec §16: never invent pricing/medical/eligibility/etc. — if the customer
# asks something knowledge-lookup-shaped and nothing approved matches well
# enough, say so and defer to a human rather than guessing.
NO_MATCH_FALLBACK = {
    "te": "ఆ విషయం గురించి ఖచ్చితంగా చెప్పలేను అండి, మా టీమ్ మీకు వివరాలు తెలియజేస్తుంది.",
    "te-en-IN": "ఆ details నా దగ్గర సరిగ్గా లేవు అండి, మా team మీకు confirm చేస్తుంది.",
    "hi": "उस बारे में अभी मेरे पास पक्की जानकारी नहीं है, हमारी टीम आपको बता देगी।",
    "hi-en-IN": "उस बारे में अभी मेरे पास confirm details नहीं हैं, हमारी team आपको बता देगी।",
    "en": "I'm not fully sure about that — our team will confirm the details with you.",
}

_FALLBACK_TABLES = {
    "do_not_call": DO_NOT_CALL_ACK,
    "wrong_number": WRONG_NUMBER_ACK,
    "human_handoff": HUMAN_HANDOFF_ACK,
    "no_knowledge_match": NO_MATCH_FALLBACK,
}


_APPT_NEGATION_RE = re.compile(
    r"\b(?:don't|don’t|do not|not|never|cancel|cancelling|canceling)\b|వద్దు|చేయకండి|రద్దు|नहीं|मत|रद्द",
    re.IGNORECASE,
)
_APPT_QUESTION_RE = re.compile(
    r"\?|\b(?:why|what|how|when|cost|price|doubt|not sure)\b|nammavacha|jaruguthundi|kya hoga|ఎంత|ఏమిటి|क्यों|क्या|कब",
    re.IGNORECASE,
)
_CONFIRM_YES_PATTERNS = tuple(
    re.compile(rf"(?<!\w){re.escape(t)}(?!\w)") if t.isascii() else re.compile(re.escape(t))
    for t in CONFIRMATION_YES_TRIGGERS
)
_CONFIRM_NO_PATTERNS = tuple(
    re.compile(rf"(?<!\w){re.escape(t)}(?!\w)") if t.isascii() else re.compile(re.escape(t))
    for t in CONFIRMATION_NO_TRIGGERS
)
_DNC_PATTERNS = tuple(
    re.compile(rf"(?<!\w){re.escape(t)}(?!\w)") if t == "dnc" else re.compile(re.escape(t))
    for t in DO_NOT_CALL_TRIGGERS
)
_STRIP_PUNCT_CHARS = " \t\r\n.!?,।॥…'\""


def detect_do_not_call(text: str) -> bool:
    lowered = text.lower()
    return any(p.search(lowered) for p in _DNC_PATTERNS)


def detect_wrong_number(text: str) -> bool:
    lowered = text.lower()
    return any(trigger in lowered for trigger in WRONG_NUMBER_TRIGGERS)


def detect_human_handoff(text: str) -> bool:
    lowered = text.lower()
    return any(trigger in lowered for trigger in HUMAN_HANDOFF_TRIGGERS)


def detect_confirmation_response(text: str) -> str | None:
    """Only meaningful when a field is actually pending confirmation —
    callers check state["pending_confirmation"] before using this. Returns
    "confirm"/"reject"/None; a genuine correction (customer says something
    else entirely) is the caller's fallback when neither matches.
    Uses word boundaries for ASCII triggers so 'ha' never matches 'what'/
    'thank' and 'no' never matches 'know'/'tomorrow'."""
    lowered = text.strip().lower()
    if not lowered:
        return None
    if any(p.search(lowered) for p in _CONFIRM_YES_PATTERNS):
        if any(p.search(lowered) for p in _CONFIRM_NO_PATTERNS):
            return None  # mixed yes+no ("yes, no wait...") — let contextual extractor handle it
        return "confirm"
    if any(p.search(lowered) for p in _CONFIRM_NO_PATTERNS):
        return "reject"
    return None


def is_acknowledgement_only(text: str, *, phrases: list[str]) -> bool:
    """A short filler ("achha achha", "hmm", "okay.") that isn't a real
    answer to whatever's pending — mirrors
    services/voice-worker/app/turn_manager.py's TurnManager._is_false_interruption
    word-count + phrase-list logic."""
    normalized = text.strip(_STRIP_PUNCT_CHARS).lower()
    if not normalized or len(normalized.split()) > ACKNOWLEDGEMENT_MAX_WORDS:
        return False
    return any(normalized == p.strip(_STRIP_PUNCT_CHARS).lower() for p in phrases)


def detect_appointment_confirmation(text: str) -> bool:
    lowered = text.strip().lower()
    # Guard against false positives: questions, doubts, or negations must never confirm.
    if _APPT_QUESTION_RE.search(lowered) or _APPT_NEGATION_RE.search(lowered):
        return False
    return any(trigger in lowered for trigger in APPOINTMENT_CONFIRMATION_TRIGGERS)


def apply_backstop(extraction: ExtractionResult, *, raw_text: str) -> ExtractionResult:
    """A real do-not-call/wrong-number/human-handoff/appointment-confirmation phrase
    in the customer's actual words always wins, regardless of what the LLM (or the mock
    heuristic) classified — called unconditionally in engine.py right after
    extraction, before the planner ever sees the result."""
    do_not_call = extraction.do_not_call or detect_do_not_call(raw_text)
    wrong_number = extraction.wrong_number or detect_wrong_number(raw_text)
    wants_human = extraction.wants_human or detect_human_handoff(raw_text)
    appointment_confirmed = extraction.appointment_confirmed or detect_appointment_confirmation(raw_text)
    if (
        do_not_call == extraction.do_not_call
        and wrong_number == extraction.wrong_number
        and wants_human == extraction.wants_human
        and appointment_confirmed == extraction.appointment_confirmed
    ):
        return extraction
    return replace(
        extraction,
        do_not_call=do_not_call,
        wrong_number=wrong_number,
        wants_human=wants_human,
        appointment_confirmed=appointment_confirmed,
    )



def fallback_text(*, kind: str, language: str) -> str:
    """kind: "do_not_call" | "wrong_number" | "human_handoff" | "no_knowledge_match" —
    used both as the mock-mode/no-LLM response and as a last-resort fallback
    if generation fails on the real-LLM path (a live call must always be able
    to say *something* safe)."""
    table = _FALLBACK_TABLES[kind]
    profile = get_language_profile(language)
    return table.get(profile.code, table.get(lang_prefix(language), table["en"]))


_CALLBACK_NEGATION_RE = re.compile(
    r"\b(?:no|not|never|don't|don’t|cancel|stop|instead of|why|if)\b|వద్దు|చేయకండి|नहीं|मत"
)
_CALLBACK_REQUEST_RE = re.compile(
    r"(?:(?:please|can you|could you|would you|can someone|could someone|please can you)\s+)?"
    r"(?:call me(?: back)?|call back|(?:i (?:need|want)|give me|schedule|arrange|request) a callback)"
    r"(?: (?:please|today|tomorrow|later|next week|in the (?:morning|afternoon|evening)|at \d{1,2}(?::\d{2})?\s*(?:am|pm)?))*"
    r"|(?:నాకు )?(?:(?:రేపు|తర్వాత|మళ్లీ|మళ్ళీ|సాయంత్రం|ఉదయం) )*(?:call|కాల్|ఫోన్) (?:చేయండి|చేయగలరా)(?: అండి)?"
    r"|(?:मुझे )?(?:(?:कल|बाद में|फिर|शाम को|सुबह) )*(?:call|कॉल|फोन|फ़ोन) (?:करें|करना|कीजिए|कर दीजिए)"
)


def requests_callback(text: str) -> bool:
    """Match affirmative requests. Never use speech as a forwarding destination."""
    words = text.casefold().strip().rstrip("?.!।")
    if _CALLBACK_NEGATION_RE.search(words):
        return False
    return bool(_CALLBACK_REQUEST_RE.fullmatch(words))
