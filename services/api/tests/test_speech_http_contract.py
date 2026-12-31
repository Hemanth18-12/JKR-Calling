"""Exercise real provider HTTP clients against synthetic HTTP responses, no network."""
import json

import httpx
import pytest

from app.live_providers import cartesia_tts, sarvam_stt, sarvam_tts
from app.live_providers.speech_diagnostics import pcm_to_wav
from app.live_providers.preflight import similarity


@pytest.mark.parametrize("language,expected", [
    ("en-IN", "5 January 2027, 1250 rupees and 50 paise."),
    ("hi-IN", "5 जनवरी 2027, 1250 रुपये और 50 पैसे।"),
    ("hi-en-IN", "5 जनवरी 2027, 1250 रुपये और 50 पैसे।"),
    ("te-IN", "5 జనవరి 2027, 1250 రూపాయలు మరియు 50 పైసలు."),
    ("te-en-IN", "5 జనవరి 2027, 1250 రూపాయలు మరియు 50 పైసలు."),
])
def test_tts_date_and_currency(language, expected):
    from app.live_providers._speech_common import clean_text_for_tts

    prefix = {"te-en-IN": "మీ fee ", "hi-en-IN": "आपकी fee "}.get(language, "")
    text = prefix + "2027-01-05, ₹1,250.50" + expected[-1]
    assert clean_text_for_tts(text, language) == prefix + expected
    assert clean_text_for_tts(prefix + expected, language) == prefix + expected


def test_tts_preserves_invalid_dates_and_ambiguous_amounts():
    from app.live_providers._speech_common import clean_text_for_tts

    text = "2027-02-29, 02/03/2027, ₹50.125, 08:30, 0123456789"
    assert clean_text_for_tts(text, "hi-IN") == text


@pytest.mark.asyncio
@pytest.mark.parametrize("language,phrase", [("hi", "नमस्ते"), ("te", "నమస్కారం")])
async def test_cartesia_openai_pcm_fallback(monkeypatch, language, phrase):
    requests = []
    pcm = b"\x01\x00" * 240
    async def handler(request):
        requests.append(request)
        if request.url.host == "api.cartesia.ai":
            return httpx.Response(403)
        assert request.url.host == "api.openai.com"
        assert json.loads(request.content)["response_format"] == "pcm"
        return httpx.Response(200, content=pcm)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(cartesia_tts, "get_shared_http_client", lambda: client)
        monkeypatch.setattr(cartesia_tts, "openai_speech_key", lambda: "synthetic")
        provider = cartesia_tts.CartesiaTTS(api_key="synthetic")
        if language == "te":
            # Unsupported fallback must not generate a second charge.
            with pytest.raises(RuntimeError, match="403"):
                await provider.synthesize(text=phrase, language_code="te-IN")
            assert len(requests) == 1
        else:
            result = await provider.synthesize(text=phrase, language_code="hi-IN")
            assert result == pcm_to_wav(pcm)
            assert len(requests) == 2
    body = json.loads(requests[0].content)
    assert body["language"] == language
    assert body["output_format"]["container"] == "wav"


@pytest.mark.asyncio
async def test_sarvam_tts_wav_contract(monkeypatch):
    import base64
    wav = pcm_to_wav(b"\x00\x01" * 120)
    async def handler(request):
        body = json.loads(request.content)
        assert body["model"] == "bulbul:v3"
        assert body["language_code"] == "hi-IN"
        assert body["output_audio_codec"] == "wav"
        return httpx.Response(200, json={"audios": [base64.b64encode(wav).decode()]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(sarvam_tts, "get_shared_http_client", lambda: client)
        result = await sarvam_tts.SarvamTTS(api_key="synthetic").synthesize(
            text="नमस्कार", language_code="hi-IN", allow_openai_fallback=False)
    assert result == wav


@pytest.mark.asyncio
async def test_stt_primary_failure_does_not_hide_in_preflight(monkeypatch):
    requests = []
    async def handler(request):
        requests.append(request.url.host)
        return httpx.Response(429)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(sarvam_stt, "get_shared_http_client", lambda: client)
        monkeypatch.setattr(sarvam_stt, "openai_speech_key", lambda: "synthetic")
        with pytest.raises(RuntimeError, match="primary"):
            await sarvam_stt.SarvamSTT(api_key="synthetic").transcribe(
                audio_bytes=pcm_to_wav(b"\x00\x01"*120), language_code="te-IN",
                allow_openai_fallback=False)
    assert requests == ["api.sarvam.ai"]


@pytest.mark.asyncio
async def test_stt_fallback_preserves_telugu(monkeypatch):
    requests = []
    async def handler(request):
        requests.append(request.url.host)
        body = await request.aread()
        if request.url.host == "api.sarvam.ai":
            assert b"saaras:v4" in body and b"te-IN" in body
            return httpx.Response(200, json={"transcript": ""})
        assert b"whisper-1" in body and b'name="language"\r\n\r\nte' in body
        return httpx.Response(200, json={"text": "నమస్కారం"})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        monkeypatch.setattr(sarvam_stt, "get_shared_http_client", lambda: client)
        monkeypatch.setattr(sarvam_stt, "openai_speech_key", lambda: "synthetic")
        result = await sarvam_stt.SarvamSTT(api_key="synthetic").transcribe(
            audio_bytes=pcm_to_wav(b"\x00\x01"*120), language_code="te-IN")
    assert requests == ["api.sarvam.ai", "api.openai.com"]
    assert result.text == "నమస్కారం"


@pytest.mark.parametrize("sample", ["నమస్కారం", "नमस्कार", "Hello"])
def test_preflight_similarity_ignores_punctuation_not_script(sample):
    assert similarity(sample + ".", sample + "!") == 1
    assert similarity(sample, "") == 0
