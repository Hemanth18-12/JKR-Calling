"""Structured objection-handling and conversational trust engine.

Supports dynamic intent and objection detection across multilingual
(English, Telugu, Hindi, Indian English, and code-mixed) dialogues.
Categorizes objections, supports multiple simultaneous concerns (e.g. Trust + Price),
and supplies empathetic, conversational guidance and counter-framing.
"""

from __future__ import annotations

import re
from jkr_conversation.language import get_language_profile, lang_prefix

# Primary objection & concern categories
CAT_PRICE = "price"
CAT_TRUST = "trust"
CAT_NEED_VALUE = "need_value"
CAT_COMPETITOR = "competitor"
CAT_TIMING_BUSY = "timing_busy"
CAT_DISCUSS_TEAM = "discuss_team"
CAT_SEND_DETAILS = "send_details"
CAT_NOT_INTERESTED = "not_interested"
CAT_HOW_IT_WORKS = "how_it_works"
CAT_APPOINTMENT_DOUBTS = "appointment_doubts"
CAT_HUMAN_REQUEST = "human_request"
CAT_HESITATION = "hesitation"
CAT_RESCHEDULE = "reschedule"
CAT_CANCEL = "cancellation"

ALL_OBJECTION_CATEGORIES = [
    CAT_PRICE,
    CAT_TRUST,
    CAT_NEED_VALUE,
    CAT_COMPETITOR,
    CAT_TIMING_BUSY,
    CAT_DISCUSS_TEAM,
    CAT_SEND_DETAILS,
    CAT_NOT_INTERESTED,
    CAT_HOW_IT_WORKS,
    CAT_APPOINTMENT_DOUBTS,
    CAT_HUMAN_REQUEST,
    CAT_HESITATION,
    CAT_RESCHEDULE,
    CAT_CANCEL,
]

# Multilingual trigger patterns (Telugu, Hindi, English, and Romanized code-mixing)
_TRIGGERS: dict[str, list[str]] = {
    CAT_PRICE: [
        "price", "cost", "expensive", "how much", "rate", "fee", "discount", "offer", "budget", "affordable", "charges",
        "special deal", "deal", "concession", "cheaper", "lower price", "reduce", "bargain",
        "ధర", "ఎంత", "ఖరీదు", "కాస్ట్", "డిస్కౌంట్", "ఎక్కువ", "dhara", "entha", "kharidu", "cost ekkuva", "chala cost",
        "कीमत", "कितना", "दाम", "महंगा", "डिस्काउंट", "खर्चा", "daam", "mehenga", "kitna kharcha", "paisa", "kitne ka hai", "kam karo",
    ],
    CAT_TRUST: [
        "trust", "genuine", "fraud", "fake", "guarantee", "proof", "reliable", "scam", "how do i know", "believe",
        "real ai", "legit", "is this real", "who are you really",
        "నమ్మకం", "నమ్మవచ్చా", "జెన్యూన్", "నిజమేనా", "nammakam", "nammavacha", "genuine aa", "nijamena", "real aa",
        "भरोसा", "विश्वास", "गारंटी", "असली", "धोखा", "bharosa", "vishwas", "asli hai ya nakli", "kaise vishwas kare",
    ],
    CAT_NEED_VALUE: [
        "why should i", "why use", "how does this help", "what is the benefit", "not needed", "don't need", "why this",
        "నాకు ఎందుకు", "నాకేం ఉపయోగం", "ఉపయోగం", "ఎందుకు వాడాలి", "naaku enduku", "upayogam enti", "enduku vadali",
        "मुझे क्यों चाहिए", "क्या फायदा", "क्या लाभ", "kya fayda", "kyun lu", "kya benefit hai",
    ],
    CAT_COMPETITOR: [
        "already have", "already using", "other solution", "another company", "another vendor", "competitor", "different doctor",
        "choose you over", "better than", "other clinic", "other doctor", "apollo", "clove", "versus", "vs", "compared to",
        "వేరే ఉంది", "ఇప్పటికే", "వాడుతున్నాము", "వాడుతున్నాం", "వేరే సాఫ్ట్‌వేర్", "వేరే కంపెనీ", "వేరే హాస్పిటల్", "vere undi", "ippatike", "ippatike vaduthunnamu", "vere clinic",
        "पहले से है", "पहले से", "दूसरा इस्तेमाल", "दूसरी कंपनी", "pehle se hai", "doosra use kar rahe hai", "doosra vendor hai",
    ],
    CAT_TIMING_BUSY: [
        "busy", "driving", "meeting", "call later", "call tomorrow", "not a good time", "call back", "in a rush",
        "different time", "different day", "busy that day", "not free then", "another time",
        "బిజీ", "ఇప్పుడు కుదరదు", "డ్రైవింగ్", "తర్వాత చేయండి", "తర్వాత మాట్లాడదాం", "ippudu kudaradu", "tharuvatha call cheyyandi",
        "व्यस्त", "बिजी", "मीटिंग", "बाद में कॉल", "अभी समय नहीं है", "drive kar raha hu", "baad me call karna", "abhi busy hu",
    ],
    CAT_HESITATION: [
        "let me think", "thinking about it", "not sure", "not sure right now", "confused", "give me time", "need some time",
        "आలోచించి", "ఆలోచించుకుంటా", "alochinchi", "alochinchukuntanu",
        "सोच कर", "सोचता हूँ", "soch ke", "samay chahiye",
    ],
    CAT_RESCHEDULE: [
        "reschedule", "change appointment", "move my appointment", "postpone", "postponed", "change the date", "change time",
        "వేరే రోజు", "మరో రోజు మార్చండి", "మార్చండి", "reschedule cheyyandi",
        "रीशेड्यूल", "तारीख बदल", "समय बदलो", "बाद के लिए कर दो",
    ],
    CAT_CANCEL: [
        "cancel", "cancellation", "cancel appointment", "cancel my appointment", "cancel the visit", "don't want to come",
        "రద్దు", "క్యాన్సిల్", "వద్దు అపాయింట్‌మెంట్", "cancel cheyyandi",
        "रद्द", "कैंसिल", "अपॉइंटमेंट रद्द", "नहीं आ पाऊँगा",
    ],
    CAT_DISCUSS_TEAM: [
        "discuss with", "husband", "wife", "family", "team", "partner", "boss", "parents", "colleague", "talk to my",
        "భర్త", "భార్య", "కుటుంబం", "మాట్లాడి చెప్తాను", "మా టీమ్", "family tho matladali", "matladi cheptha", "adigi cheptha",
        "पति", "पत्नी", "परिवार", "टीम", "पूछ कर बताऊंगा", "baat karke batata hu", "ghar pe baat karni hai", "team se discuss",
    ],
    CAT_SEND_DETAILS: [
        "send details", "send me the details", "send me details", "send the details", "send on whatsapp", "send over whatsapp", "details on whatsapp", "whatsapp", "send brochure", "brochure", "send info", "share details", "email me", "message me",
        "వాట్సాప్", "వివరాలు పంపండి", "మెసేజ్ చేయండి", "whatsapp lo pampandi", "details pampandi", "message cheyyandi",
        "व्हाट्सऐप", "डिटेल्स भेज दो", "जानकारी भेजो", "whatsapp pe bhej do", "details bhejiye", "brochure bhej do",
    ],
    CAT_NOT_INTERESTED: [
        "not interested", "no interest", "don't want", "no thanks", "not looking", "not interested at all", "really not interested", "leave me alone",
        "వద్దు", "నాకు ఇష్టం లేదు", "ఆసక్తి లేదు", "vaddu", "naaku vaddu", "asakti ledu", "interest ledu",
        "रुचि नहीं है", "नहीं चाहिए", "मत करो", "nahi chahiye", "interest nahi hai", "manaa kar raha hu",
    ],
    CAT_HOW_IT_WORKS: [
        "how does it work", "how it works", "tell me how", "explain the process", "what is the procedure",
        "ఎలా పనిచేస్తుంది", "ఎలా వర్క్ అవుతుంది", "విధానం ఏమిటి", "ela work avutundi", "ela panichesthundi", "process enti",
        "कैसे काम करता है", "तरीका क्या है", "समझाओ", "kaise kaam karta hai", "process kya hai", "kaise hota hai",
    ],
    CAT_APPOINTMENT_DOUBTS: [
        "what happens in appointment", "during appointment", "why appointment", "is consultation free", "what will doctor do",
        "అపాయింట్‌మెంట్‌లో ఏం జరుగుతుంది", "కన్సల్టేషన్ ఫ్రీ నా", "appointment lo em jaruguthundi", "consultation ela untundi",
        "अपॉइंटमेंट में क्या होगा", "कंसल्टेशन में क्या होगा", "appointment me kya hoga", "doctor kya karenge",
    ],
    CAT_HUMAN_REQUEST: [
        "human", "real person", "talk to someone", "representative", "manager", "operator", "agent",
        "మనిషితో మాట్లాడాలి", "మనిషి", "manishitho matladali", "person tho matladali", "agent tho matladali",
        "इंसान से बात", "किसी आदमी से", "इंसान", "insan se baat", "kisi representative se baat karao",
    ],
}

_SPOKEN_COUNTER_FRAMING: dict[str, dict[str, str]] = {
    CAT_PRICE: {
        "te": "ఏ సేవ ధర తెలుసుకోవాలనుకుంటున్నారు అండి?",
        "te-en-IN": "ఏ service ధర తెలుసుకోవాలి అండి?",
        "hi": "आप किस सेवा की कीमत जानना चाहते हैं?",
        "hi-en-IN": "आप किस service की price जानना चाहते हैं?",
        "en": "Which service would you like a price for?",
    },
    CAT_TRUST: {
        "te": "మీ సందేహం అర్థమైంది అండి. నేను ఏఐ సహాయకుడిని. ఏ వివరాలు నిర్ధారించుకోవాలి అండి?",
        "te-en-IN": "మీ doubt అర్థమైంది అండి. నేను AI assistant ని. ఏ details verify చేయాలి?",
        "hi": "मैं समझता हूँ, कई ग्राहक पहले यही पूछते हैं। मैं एक एआई सहायक हूँ। आप किस बात की पुष्टि करना चाहते हैं?",
        "hi-en-IN": "मैं समझता हूँ, कई ग्राहक पहले यही पूछते हैं। मैं एक AI assistant हूँ। आप क्या verify करना चाहते हैं?",
        "en": "I’m an AI assistant. What would you like to verify?",
    },
    CAT_NEED_VALUE: {
        "te": "ముఖ్యమైన విషయం ఏంటంటే, ఇది మీ సమయాన్ని ఆదా చేస్తుంది, పని కూడా సులభంగా అవుతుంది అండి.",
        "te-en-IN": "ఇది మీ time ఆదా చేస్తుంది, process కూడా easyగా ఉంటుంది అండి.",
        "hi": "सबसे मुख्य बात यह है कि यह आपका समय बचाता है और काम को आसान बना देता है।",
        "hi-en-IN": "इससे आपका time बचता है और काम भी काफी easy हो जाता है।",
        "en": "The main benefit is that it saves you valuable time and provides a smooth, reliable solution to your exact problem.",
    },
    CAT_COMPETITOR: {
        "te": "మీకు ఏ అంశాల గురించి తెలుసుకోవాలని ఉంది అండి?",
        "te-en-IN": "మీకు ఏ details compare చేయాలి అండి?",
        "hi": "आप किन बातों की तुलना करना चाहते हैं?",
        "hi-en-IN": "आप किन बातों को compare करना चाहते हैं?",
        "en": "What would you like to compare?",
    },
    CAT_TIMING_BUSY: {
        "te": "సరే అండి, మీరు బిజీగా ఉన్నారని అర్థమైంది. మీకు ఎప్పుడు కాల్ చేస్తే వీలుగా ఉంటుంది అండి?",
        "te-en-IN": "No problem అండి, మీరు busyగా ఉన్నారని అర్థమైంది. మీకు ఎప్పుడు call చేయమంటారు?",
        "hi": "बिल्कुल, मैं समझता हूँ आप अभी व्यस्त हैं। आपको किस समय कॉल करना ठीक रहेगा?",
        "hi-en-IN": "कोई बात नहीं जी, मैं समझता हूँ आप busy हैं। आपको बाद में किस time call करूँ?",
        "en": "I completely understand you're busy. When would be a better time for our team to call you back?",
    },
    CAT_HESITATION: {
        "te": "సరే అండి, ఆలోచించుకోండి. మీకు ఏదైనా సందేహం ఉంటే అడగండి, లేదా మా టీమ్‌ను తర్వాత కాల్ చేయమంటారా?",
        "te-en-IN": "సరే అండి, ఆలోచించుకోండి. ఏదైనా doubt ఉంటే అడగండి, లేదంటే తర్వాత call చేయమంటారా?",
        "hi": "बिल्कुल, आराम से सोच लीजिए। कोई सवाल हो तो पूछ सकते हैं, या बाद में कॉल करवा दूँ?",
        "hi-en-IN": "बिल्कुल, आराम से सोच लीजिए। कोई doubt हो तो पूछ लीजिए, या बाद में call करवा दूँ?",
        "en": "Take all the time you need! Feel free to ask any questions, or I can note a callback for later.",
    },
    CAT_RESCHEDULE: {
        "te": "ఖచ్చితంగా అండి, అపాయింట్‌మెంట్ మార్చుకోవచ్చు. మీకు ఏ రోజు, ఏ సమయం వీలుగా ఉంటుంది అండి?",
        "te-en-IN": "Sure అండి, appointment reschedule చేయవచ్చు. మీకు ఏ date, time సూట్ అవుతుంది?",
        "hi": "बिल्कुल, अपॉइंटमेंट बदल सकते हैं। आपके लिए कौन सा दिन और समय ठीक रहेगा?",
        "hi-en-IN": "Sure जी, appointment reschedule कर सकते हैं। आपके लिए कौन सी date और time सही रहेगा?",
        "en": "No problem at all! What new day and time would suit you best? Our team will confirm the change.",
    },
    CAT_CANCEL: {
        "te": "సరే అండి, మీ అపాయింట్‌మెంట్ రద్దు అభ్యర్థనను నోట్ చేసుకున్నాను. మా టీమ్ దాన్ని నిర్ధారిస్తుంది.",
        "te-en-IN": "సరే అండి, మీ appointment cancel request note చేసుకున్నాను. మా team confirm చేస్తుంది.",
        "hi": "ठीक है, मैंने आपका अपॉइंटमेंट रद्द करने का अनुरोध नोट कर लिया है। हमारी टीम इसकी पुष्टि करेगी।",
        "hi-en-IN": "ठीक है जी, आपकी appointment cancel request note कर ली है। हमारी team confirm कर देगी।",
        "en": "I understand completely, and I have noted your cancellation request. Our team will confirm it.",
    },
    CAT_DISCUSS_TEAM: {
        "te": "ఖచ్చితంగా అండి, కుటుంబంతో లేదా టీమ్‌తో మాట్లాడుకోండి. మీకు తర్వాత ఎప్పుడు కాల్ చేస్తే బాగుంటుంది?",
        "te-en-IN": "Sure అండి, family లేదా teamతో discuss చేసుకోండి. తర్వాత ఎప్పుడు call చేయమంటారు?",
        "hi": "बिल्कुल, परिवार या टीम से बात कर लीजिए। फिर आपको कब कॉल करना ठीक रहेगा?",
        "hi-en-IN": "बिल्कुल, family या team से discuss कर लीजिए। बाद में किस time call करूँ?",
        "en": "Of course, discussing with your family or team makes sense. When would you like us to follow up?",
    },
    CAT_SEND_DETAILS: {
        "te": "సరే అండి, మీకు వాట్సాప్‌లో వివరాలు పంపాలన్న అభ్యర్థనను నోట్ చేసుకున్నాను. మా టీమ్ నిర్ధారించిన వివరాలు పంపుతుంది.",
        "te-en-IN": "సరే అండి, మీకు WhatsApp లో details పంపాలన్న request note చేసుకున్నాను. మా team verified details పంపుతుంది.",
        "hi": "ठीक है, व्हाट्सऐप पर जानकारी भेजने का आपका अनुरोध नोट कर लिया है। हमारी टीम पुष्टि की हुई जानकारी भेजेगी।",
        "hi-en-IN": "ठीक है जी, WhatsApp पर details भेजने की request note कर ली है। हमारी team verified details भेज देगी।",
        "en": "Sure, I've noted your request to share verified details on WhatsApp. Our team will follow up.",
    },
    CAT_NOT_INTERESTED: {
        "te": "సరే అండి, ఏమీ పర్వాలేదు. మీ సమయానికి చాలా ధన్యవాదాలు, ఉంటాను!",
        "te-en-IN": "సరే అండి, no problem. మీ time ఇచ్చినందుకు thanks, ఉంటాను!",
        "hi": "ठीक है, कोई बात नहीं। आपके समय के लिए धन्यवाद!",
        "hi-en-IN": "ठीक है जी, कोई बात नहीं। आपके time के लिए thanks!",
        "en": "Understood, I completely respect that. Thank you for your time, have a great day!",
    },
    CAT_HOW_IT_WORKS: {
        "te": "విధానం చాలా సులభం అండి. ముందుగా మీ అవసరం తెలుసుకుని, దానికి సరిపోయే ఎంపికలను వివరిస్తాము.",
        "te-en-IN": "Process చాలా simple అండి. ముందుగా మీ need తెలుసుకుని, సరైన options explain చేస్తాము.",
        "hi": "प्रक्रिया बहुत सीधी है। पहले हम आपकी ज़रूरत समझते हैं, और फिर सही विकल्प बताते हैं।",
        "hi-en-IN": "Process बहुत simple है। पहले आपकी ज़रूरत समझते हैं, फिर सही options बताते हैं।",
        "en": "The process is very simple. First, we understand your exact requirements, and then guide you through the right options.",
    },
    CAT_APPOINTMENT_DOUBTS: {
        "te": "మీకు అపాయింట్‌మెంట్ గురించి ఏ వివరాలు కావాలి అండి?",
        "te-en-IN": "మీకు appointment గురించి ఏ details కావాలి అండి?",
        "hi": "आप अपॉइंटमेंट के बारे में क्या जानना चाहते हैं?",
        "hi-en-IN": "आप appointment के बारे में क्या जानना चाहते हैं?",
        "en": "What would you like to know about the appointment?",
    },
    CAT_HUMAN_REQUEST: {
        "te": "సరే అండి, మా సిబ్బందితో మాట్లాడాలనుకుంటున్నారని అర్థమైంది.",
        "te-en-IN": "సరే అండి, మీరు మా team తో మాట్లాడాలని అర్థమైంది.",
        "hi": "जी, आप हमारी टीम के किसी सदस्य से बात करना चाहते हैं।",
        "hi-en-IN": "ठीक है जी, आप हमारी team से बात करना चाहते हैं।",
        "en": "I understand you'd like to speak with a member of our team.",
    },
}


def _compile_trigger(trigger: str) -> re.Pattern[str]:
    if trigger == "agent":
        return re.compile(r"(?<!ai\s)(?<!\w)agent(?!\w)")
    if trigger.isascii():
        return re.compile(rf"(?<!\w){re.escape(trigger)}(?!\w)")
    return re.compile(re.escape(trigger))


_COMPILED_TRIGGERS: dict[str, tuple[re.Pattern[str], ...]] = {
    category: tuple(_compile_trigger(trig) for trig in triggers)
    for category, triggers in _TRIGGERS.items()
}


def detect_objections(text: str) -> list[str]:
    """Detects all matching objection and concern categories in customer utterance.
    ASCII triggers use word boundaries so words like 'accurate', 'feedback',
    'ideal', 'waterproof', or 'ai agent' do not trigger false objections."""
    if not text or not text.strip():
        return []

    lowered = text.lower()
    matches: list[str] = []

    for category, patterns in _COMPILED_TRIGGERS.items():
        if any(p.search(lowered) for p in patterns):
            matches.append(category)

    return matches


def build_objection_guidance(categories: list[str], language: str = "en") -> str:
    """Builds LLM prompt instruction guidance tailored to the detected objections."""
    if not categories:
        return ""

    lp = lang_prefix(language)
    guidance_parts: list[str] = []

    for cat in categories:
        if cat == CAT_PRICE:
            guidance_parts.append(
                "Address the customer's price inquiry or concern empathetically. Clarify value and transparency from approved knowledge. Do not invent discounts or fake pricing."
            )
        elif cat == CAT_TRUST:
            guidance_parts.append(
                "Reassure the customer with factual credibility and verified track record from approved knowledge. Never sound defensive."
            )
        elif cat == CAT_NEED_VALUE:
            guidance_parts.append(
                "Explain the concrete, practical benefits clearly and simply. Focus on how it solves their problem."
            )
        elif cat == CAT_COMPETITOR:
            guidance_parts.append(
                "Acknowledge their existing solution respectfully. Highlight our speed, dedicated care, and unique strengths without speaking ill of competitors."
            )
        elif cat == CAT_TIMING_BUSY:
            guidance_parts.append(
                "Respect the customer's time immediately. Offer a callback at their convenience or offer to send details on WhatsApp."
            )
        elif cat == CAT_DISCUSS_TEAM:
            guidance_parts.append(
                "Validate discussing with family or team members. Offer to send a summary over WhatsApp to share with them."
            )
        elif cat == CAT_SEND_DETAILS:
            guidance_parts.append(
                "Affirm that information and brochure can be shared via WhatsApp, and politely suggest an appointment as the natural next step to review them."
            )
        elif cat == CAT_NOT_INTERESTED:
            guidance_parts.append(
                "Never pressure or aggressively argue. Politely acknowledge, give at most one concise helpful insight, and if they decline, end politely."
            )
        elif cat == CAT_HOW_IT_WORKS:
            guidance_parts.append(
                "Explain the step-by-step process in one or two simple spoken sentences."
            )
        elif cat == CAT_APPOINTMENT_DOUBTS:
            guidance_parts.append(
                "Explain what happens during the appointment: a brief, friendly, obligation-free consultation where questions are answered."
            )
        elif cat == CAT_HESITATION:
            guidance_parts.append(
                "Acknowledge their hesitation warmly without pressuring them. Offer to send a summary or pricing over WhatsApp so they can review in their own time, or offer a callback later."
            )
        elif cat == CAT_RESCHEDULE:
            guidance_parts.append(
                "Acknowledge the reschedule request warmly and helpfully. Reassure the customer that changing the appointment is completely fine, and ask for their preferred new day or time."
            )
        elif cat == CAT_CANCEL:
            guidance_parts.append(
                "Accept the cancellation gracefully and politely. Do not argue or guilt-trip them. Note their cancellation request clearly and state that the team will confirm — never claim the cancellation already succeeded without a tool receipt."
            )
        elif cat == CAT_HUMAN_REQUEST:
            guidance_parts.append(
                "Acknowledge politely that they would like to speak with a human team member and note that a callback request can be recorded."
            )

    return " ".join(guidance_parts)


def get_spoken_objection_fallback(category: str, language: str = "en") -> str:
    """Returns spoken, natural objection fallback text for mock/fast mode."""
    profile = get_language_profile(language)
    lp = lang_prefix(language)
    cat_dict = _SPOKEN_COUNTER_FRAMING.get(category)
    if not cat_dict:
        return ""
    return cat_dict.get(profile.code, cat_dict.get(lp, cat_dict.get("en", "")))
