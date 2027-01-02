"""Short live turns that need no model, sales transition or tool."""
from .business_answers import BusinessAnswer
from .language import get_language_profile

THANKS = {"thank you", "thanks", "thanks a lot", "thank you very much", "ధన్యవాదాలు", "థాంక్స్", "धन्यवाद", "शुक्रिया"}
BUSY = {"i am busy", "i'm busy", "busy now", "ఇప్పుడు బిజీగా ఉన్నాను", "मैं व्यस्त हूँ", "अभी बिजी हूँ"}
_PAUSE = {"i'll be right back", "wait, i have another question", "wait", "please wait", "one minute", "hold on", "let me think", "ఒక్క నిమిషం", "ఆగండి", "एक मिनट", "रुकिए"}
_CONFUSED = {"i am not getting why", "i'm not getting why", "i don't understand", "why are you calling", "why are you calling me",
             "what is this about", "i'm confused", "అర్థం కాలేదు", "ఎందుకు కాల్ చేశారు", "समझ नहीं आया", "क्यों फोन किया"}
_LINES = {
    "pause": ("Take your time.", "సరే అండి, ఆలోచించండి.", "जी, आराम से सोचिए।",
              "సరే అండి, time తీసుకోండి.", "जी, time लीजिए।"),
    "thanks": ("You're welcome.", "పరవాలేదండి.", "आपका स्वागत है।", "Welcome అండి.", "You're welcome जी।"),
    "repeat": ("Could you repeat that last part?", "చివరి మాట మళ్లీ చెప్తారా?", "आखिरी बात फिर से कहेंगे?",
               "Last part మళ్లీ చెప్తారా?", "Last part फिर से बताएँगे?"),
    "repeat_time": ("Could you repeat the time?", "ఎన్ని గంటలో మళ్లీ చెప్తారా?", "समय फिर से बताएँगे?",
                    "Time మళ్లీ చెప్తారా?", "Time फिर से बताएँगे?"),
    "repeat_day": ("Could you repeat the day?", "ఏ రోజో మళ్లీ చెప్తారా?", "दिन फिर से बताएँगे?",
                   "ఏ day మళ్లీ చెప్తారా?", "कौन सा day फिर से बताएँगे?"),
    "purpose": ("I'm calling to explain what we offer. You can just ask a question.",
                "మా సేవల గురించి చెప్పడానికి ఫోన్ చేశాను. ఏమైనా అడగొచ్చండి.",
                "मैं हमारी सेवाओं की जानकारी देने के लिए बोल रहा हूँ। आप सवाल पूछ सकते हैं।",
                "మా services గురించి చెప్పడానికి call చేశాను. ఏమైనా అడగొచ్చండి.",
                "हमारी services के बारे में बताने के लिए call किया है। आप सवाल पूछ सकते हैं।"),
    "choice": ("There's no need to decide today. What would you like me to explain?",
               "ఇప్పుడే నిర్ణయం తీసుకోవాల్సిన అవసరం లేదు. ఏం వివరించమంటారు?",
               "अभी फैसला ज़रूरी नहीं है। क्या समझाऊँ?", "ఇప్పుడే decide చేయక్కర్లేదు. ఏం చెప్పమంటారు?",
               "अभी decide करना ज़रूरी नहीं है। क्या समझाऊँ?"),
}


def short_reply(answer: str, state: dict, uncertain: bool) -> BusinessAnswer | None:
    if answer in _PAUSE or answer in {"hm", "hmm", "హ్మ్", "हम्म"}:
        topic = "pause"
    elif answer in THANKS:
        topic = "thanks"
    elif answer in _CONFUSED and not state.get("inbound_call") and state.get("objective") in {"qualify_lead", "book_appointment"}:
        topic = "choice" if (state.get("last_turn_debug") or {}).get("planner_reason") == "purpose" else "purpose"
    elif uncertain:
        topic = {"preferred_date": "repeat_day", "preferred_time": "repeat_time"}.get(
            state.get("awaiting_field"), "repeat"
        )
    else:
        return None
    profile = get_language_profile(state.get("language", "en-IN")).code
    index = ("en-IN", "te-IN", "hi-IN", "te-en-IN", "hi-en-IN").index(profile)
    return BusinessAnswer(topic, _LINES[topic][index])
