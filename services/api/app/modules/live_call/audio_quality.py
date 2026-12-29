"""Conservative PCM preparation for telephone speech recognition."""
from __future__ import annotations

import audioop
import io
import re
import wave


def prepare_recording(audio_bytes: bytes) -> tuple[bytes, float]:
    """Return mono 16-bit 16kHz WAV and maximum 20ms RMS (not whole-call RMS)."""
    with wave.open(io.BytesIO(audio_bytes), "rb") as source:
        width = source.getsampwidth()
        channels = source.getnchannels()
        rate = source.getframerate()
        count = source.getnframes()
        data = source.readframes(count)
    if width not in (1, 2, 3, 4) or channels not in (1, 2) or rate <= 0:
        raise ValueError("Unsupported recording format")
    if not data or len(data) != count * width * channels:
        raise ValueError("Empty or truncated recording")
    if width == 1:
        data = audioop.bias(data, 1, -128)
    if width != 2:
        data = audioop.lin2lin(data, width, 2)
    if channels == 2:
        data = audioop.tomono(data, 2, 0.5, 0.5)
    window = max(2, (rate // 50) * 2)
    peak_rms = float(max(audioop.rms(data[i:i + window], 2) for i in range(0, len(data), window)))
    # Retain the original RMS for diagnostics. Lift quiet speech within a
    # bounded gain and leave headroom for the loudest sample in the turn.
    if 8 <= peak_rms < 1000:
        gain = min(8.0, 1000 / peak_rms, 28000 / audioop.max(data, 2))
        if gain > 1.0:
            data = audioop.mul(data, 2, gain)
    if rate != 16000:
        data, _ = audioop.ratecv(data, 2, 1, rate, 16000, None)
    if not data:
        raise ValueError("No samples after conversion")
    target = io.BytesIO()
    with wave.open(target, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(data)
    return target.getvalue(), peak_rms


def unusable_transcript(text: str) -> bool:
    """Do not discard legitimate short answers such as yes, no, thanks, or bye."""
    words = re.findall(r"[^\W_]+", (text or "").casefold())
    return not words or (len(words) > 1 and all(w == "dot" for w in words))


def support_opening(business: str, language: str) -> str:
    """One disclosure and one question, without duplicated stored greetings."""
    from jkr_conversation.language import get_language_profile

    profile = get_language_profile(language)
    if profile.code == "te-en-IN":
        return f"హాయ్ అండి, నేను {business} నుంచి మాట్లాడుతున్న AI assistant ని. మీకు ఎలా help చేయగలను?"
    if profile.code == "hi-en-IN":
        return f"नमस्ते जी, मैं {business} से AI assistant हूँ। बताइए, आपकी कैसे help करूँ?"
    if profile.base_language == "te":
        return f"నమస్కారం అండి. నేను {business} తరఫున మాట్లాడుతున్న AI సహాయకుడిని. మీకు ఎలా సహాయపడగలను?"
    if profile.base_language == "hi":
        return f"नमस्कार। मैं {business} का AI सहायक हूँ। मैं आपकी क्या मदद कर सकता हूँ?"
    return f"Hello, I am an AI assistant from {business}. How can I help you today?"

