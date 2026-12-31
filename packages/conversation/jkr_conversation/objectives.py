"""Objective definitions — what a call is trying to accomplish, and which
facts it needs along the way. Ported verbatim (same field keys, same
multilingual question wording) from services/voice-worker/app/providers/mock.py's
MOCK_SCRIPTS/CLOSING_BY_OBJECTIVE, which is the pre-existing, authored source
of truth for this content — not rewritten. The `objective` id values here
match AgentVersion.primary_objective exactly (a bare string on that model
today, used as this dict's key both before and after this refactor).

The key behavioral change from the old MOCK_SCRIPTS: previously
`MockLLM.next_question(asked_count)` walked `fields` strictly in list order
via a script cursor. Here, `fields` is a set of candidates for planner.py to
choose from based on what's still missing — order in the list below is only
a *priority tiebreak* (ask earlier-listed fields first when multiple are
equally missing), not a mandatory sequence.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FieldDefinition:
    key: str
    question: dict[str, str]  # base language keys, plus optional exact mixed profiles
    extraction_hint: str  # short English description for the extractor LLM prompt
    required: bool = True


@dataclass(frozen=True)
class ObjectiveDefinition:
    id: str
    fields: list[FieldDefinition]
    # Canned, per-language — this is the text ALWAYS used to close a call
    # once the objective completes (see jkr_conversation.closing), not just
    # a fallback. Every string here must contain an explicit finality
    # phrase (see closing.has_finality_marker) — this is what fixes the
    # abrupt-hangup bug: a free-form LLM closing could sound like the
    # conversation was continuing right before the call hung up.
    closing_text: dict[str, str]
    tool_on_completion: str | None = None


DEFAULT_CLOSING = {
    "te": "ధన్యవాదాలు అండి, మీ వివరాలు నోట్ చేసుకున్నాను. మా టీమ్ మిమ్మల్ని త్వరలో సంప్రదిస్తుంది. శుభదినం అండి, ఉంటాను!",
    "te-en-IN": "సరే అండి, మీ details note చేసుకున్నాను. మా team మీతో త్వరలో follow up చేస్తుంది. Thanks అండి, ఉంటాను!",
    "hi-en-IN": "ठीक है जी, आपकी details note कर ली हैं। हमारी team जल्द follow up करेगी। धन्यवाद!",
    "hi": "धन्यवाद, मैंने आपकी जानकारी नोट कर ली है। हमारी टीम जल्द ही आपसे संपर्क करेगी। आपका दिन शुभ हो, नमस्ते!",
    "en": "Thank you, I've noted that down. Our team will follow up with you shortly. Have a good day, goodbye!",
}

OBJECTIVES: dict[str, ObjectiveDefinition] = {
    "qualify_and_route": ObjectiveDefinition(
        id="qualify_and_route",
        fields=[
            FieldDefinition(
                key="topic",
                question={
                    "te": "ప్రస్తుతం ఏ విషయంలో సహాయం కావాలి అండి?",
                    "te-en-IN": "మీకు ఏ విషయం లో help కావాలి అండి?",
                    "hi-en-IN": "आपको किस बारे में help चाहिए?",
                    "hi": "आपको किस बारे में मदद चाहिए?",
                    "en": "What can I help you with today?",
                },
                extraction_hint="what the customer needs help with, in their own words",
            ),
            FieldDefinition(
                key="preferred_callback_time",
                question={
                    "te": "మీకు ఎప్పుడు కాల్ చేస్తే వీలుగా ఉంటుంది అండి?",
                    "te-en-IN": "మీకు ఏ timeకి call చేస్తే సూట్ అవుతుంది అండి?",
                    "hi-en-IN": "आपको किस time पर call करूँ?",
                    "hi": "आपको कब कॉल करना सही रहेगा?",
                    "en": "When would be a good time to call you back?",
                },
                extraction_hint="when it's convenient to call the customer back",
            ),
        ],
        closing_text=DEFAULT_CLOSING,
    ),
    "qualify_lead": ObjectiveDefinition(
        id="qualify_lead",
        fields=[
            FieldDefinition(
                key="interest_detail",
                question={
                    "te": "మీరు దేని గురించి అడిగారో, కొంచెం చెప్పగలరా అండి?",
                    "te-en-IN": "మీకు ఏ product మీద interest ఉంది అండి?",
                    "hi-en-IN": "आपको किस product में interest है जी?",
                    "hi": "आपने किस बारे में पूछताछ की थी?",
                    "en": "Could you tell me a bit more about what you're looking for?",
                },
                extraction_hint="more detail about what the customer originally enquired about or is interested in",
            ),
            FieldDefinition(
                key="timeline",
                question={
                    "te": "మీరు ఎప్పటికల్లా నిర్ణయం తీసుకోవాలని అనుకుంటున్నారు?",
                    "te-en-IN": "మీరు ఎప్పటిలోపు decision తీసుకోవాలి అనుకుంటున్నారు అండి?",
                    "hi-en-IN": "आप कब तक decision लेना चाहेंगे जी?",
                    "hi": "आप कब तक निर्णय लेना चाहते हैं?",
                    "en": "What's your timeline for making a decision?",
                },
                extraction_hint="when the customer wants to make a decision or move forward",
            ),
        ],
        closing_text=DEFAULT_CLOSING,
    ),
    "book_appointment": ObjectiveDefinition(
        id="book_appointment",
        fields=[
            FieldDefinition(
                key="reason_for_visit",
                question={
                    "te": "మీకు ఏ సమస్య కోసం అపాయింట్‌మెంట్ కావాలి అండి?",
                    "te-en-IN": "మీకు ఏ service కోసం appointment కావాలి అండి?",
                    "hi-en-IN": "आपको किस service के लिए appointment चाहिए?",
                    "hi": "आपको अपॉइंटमेंट किस लिए चाहिए?",
                    "en": "What's this appointment for?",
                },
                extraction_hint="what the appointment/visit is for — the treatment, service, or reason",
            ),
            FieldDefinition(
                key="preferred_date",
                question={
                    "te": "మీకు ఏ రోజు వీలుగా ఉంటుంది అండి?",
                    "te-en-IN": "మీకు ఏ date సూట్ అవుతుంది అండి?",
                    "hi-en-IN": "आपके लिए कौन सी date सही रहेगी?",
                    "hi": "आपको कौन सा दिन सही रहेगा?",
                    "en": "Which day works best for you?",
                },
                extraction_hint="which day the customer wants the appointment on",
            ),
            FieldDefinition(
                key="preferred_time",
                question={
                    "te": "ఏ సమయం మీకు వీలుగా ఉంటుంది?",
                    "te-en-IN": "ఏ time ఓకే అండి మీకు?",
                    "hi-en-IN": "आपके लिए कौन सा time सही रहेगा?",
                    "hi": "कौन सा समय ठीक रहेगा?",
                    "en": "What time works for you?",
                },
                extraction_hint="what time of day the customer wants the appointment",
            ),
        ],
        closing_text={
            "te": "సరే అండి, మీ అపాయింట్‌మెంట్ వివరాలు నోట్ చేసుకున్నాను. మా టీమ్ ఖరారు చేసి మీకు తెలియజేస్తుంది. ధన్యవాదాలు, శుభదినం!",
            "te-en-IN": "సరే అండి, మీ appointment details note చేసుకున్నాను. మా team confirm చేసి మీకు చెప్తుంది. Thanks అండి, ఉంటాను!",
            "hi-en-IN": "ठीक है जी, आपके appointment की details note कर ली हैं। हमारी team confirm करके बताएगी। धन्यवाद!",
            "hi": "ठीक है, मैंने आपकी अपॉइंटमेंट की जानकारी नोट कर ली है। हमारी टीम कन्फर्म करके आपको बताएगी। धन्यवाद, आपका दिन शुभ हो!",
            "en": "Great, I've noted your appointment details. Our team will confirm and follow up with you. Thank you, have a good day!",
        },
        tool_on_completion="book_appointment",
    ),
    "renewal_reminder": ObjectiveDefinition(
        id="renewal_reminder",
        fields=[
            FieldDefinition(
                key="renewal_interest",
                question={
                    "te": "మీ ప్లాన్ కొనసాగించడం గురించి ఆలోచించారా అండి?",
                    "te-en-IN": "మీరు renewal చేసుకోవాలి అనుకుంటున్నారా అండి?",
                    "hi-en-IN": "क्या आप renewal करना चाहेंगे जी?",
                    "hi": "क्या आपने रिन्यूअल के बारे में सोचा है?",
                    "en": "Have you had a chance to think about renewing?",
                },
                extraction_hint="whether the customer wants to renew, or is still deciding",
            ),
            FieldDefinition(
                key="preferred_callback_time",
                question={
                    "te": "మీకు ఎప్పుడు కాల్ చేస్తే వీలుగా ఉంటుంది?",
                    "te-en-IN": "మీకు ఏ timeకి call చేయాలి అండి?",
                    "hi-en-IN": "आपको किस time पर call करूँ?",
                    "hi": "आपको कब कॉल करना ठीक रहेगा?",
                    "en": "When's a good time to follow up with you?",
                },
                extraction_hint="when it's convenient to follow up with the customer",
            ),
        ],
        closing_text=DEFAULT_CLOSING,
    ),
    "collect_feedback": ObjectiveDefinition(
        id="collect_feedback",
        fields=[
            FieldDefinition(
                key="satisfaction",
                question={
                    "te": "మీ అనుభవం ఎలా ఉంది అండి?",
                    "te-en-IN": "మీ experience ఎలా ఉంది అండి?",
                    "hi-en-IN": "आपका experience कैसा रहा जी?",
                    "hi": "आपका अनुभव कैसा रहा?",
                    "en": "How was your experience with us?",
                },
                extraction_hint="how satisfied the customer was with their experience",
            ),
            FieldDefinition(
                key="improvement_area",
                question={
                    "te": "మేము ఇంకా ఏమి మెరుగుపరచాలి అంటారు?",
                    "te-en-IN": "మేము ఇంకా ఏమి improve చేయాలి అనుకుంటున్నారు అండి?",
                    "hi-en-IN": "हमें और क्या improve करना चाहिए जी?",
                    "hi": "हमें और क्या सुधारना चाहिए?",
                    "en": "Is there anything we could improve?",
                },
                extraction_hint="anything the customer thinks could be improved",
                required=False,
            ),
        ],
        closing_text=DEFAULT_CLOSING,
    ),
}

DEFAULT_OBJECTIVE_ID = "qualify_and_route"


def get_objective(objective_id: str) -> ObjectiveDefinition:
    return OBJECTIVES.get(objective_id, OBJECTIVES[DEFAULT_OBJECTIVE_ID])


def required_field_keys(objective_id: str) -> list[str]:
    return [f.key for f in get_objective(objective_id).fields if f.required]


def all_field_keys(objective_id: str) -> list[str]:
    return [f.key for f in get_objective(objective_id).fields]

