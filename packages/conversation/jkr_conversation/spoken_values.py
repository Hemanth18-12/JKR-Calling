"""Expand unambiguous dates and rupee amounts for speech synthesis."""

import re
from datetime import date


_MONTHS = {
    "en": "January February March April May June July August September October November December",
    "hi": "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
    "te": "జనవరి ఫిబ్రవరి మార్చి ఏప్రిల్ మే జూన్ జూలై ఆగస్టు సెప్టెంబర్ అక్టోబర్ నవంబర్ డిసెంబర్",
}
_UNITS = {
    "en": ("rupees", "paise", "and"),
    "hi": ("रुपये", "पैसे", "और"),
    "te": ("రూపాయలు", "పైసలు", "మరియు"),
}


def spoken_values(text: str, language_code: str) -> str:
    """Expand unambiguous values for synthesis only. Leave digit reading to the voice."""
    language = language_code.lower().split("-")[0]
    # In a mixed profile, an entirely English answer can still contain ₹.
    if "-en-" in language_code.lower() and text.replace("₹", "").isascii():
        language = "en"
    if language not in _MONTHS:
        return text
    months = _MONTHS[language].split()
    rupees, paise, conjunction = _UNITS[language]

    def expand_date(match: re.Match[str]) -> str:
        try:
            day = date.fromisoformat(match[0])
        except ValueError:
            return match[0]
        return f"{day.day} {months[day.month - 1]} {day.year}"

    def expand_amount(match: re.Match[str]) -> str:
        whole = match[1].replace(",", "")
        fraction = int((match[2] or "").ljust(2, "0"))
        amount = f"{whole} {rupees}"
        return f"{amount} {conjunction} {fraction} {paise}" if fraction else amount

    text = re.sub(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)", expand_date, text)
    return re.sub(
        r"(?:₹|(?<!\w)(?:rs\.?|inr))\s*(\d+(?:,\d{2,3})*)(?:\.(\d{1,2}))?(?!\d|[.,]\d)",
        expand_amount,
        text,
        flags=re.IGNORECASE,
    )
