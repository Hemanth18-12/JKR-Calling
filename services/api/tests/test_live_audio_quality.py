import io
import struct
import wave

import pytest

from app.modules.live_call.audio_quality import prepare_recording, support_opening, unusable_transcript


def wav(samples, *, channels=1, rate=8000, width=2):
    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(width)
        writer.setframerate(rate)
        writer.writeframes(samples)
    return buffer.getvalue()


def test_short_quiet_response_survives_long_silence():
    samples = [0] * 8000 + [30, -30] * 400 + [0] * 16000
    result, peak = prepare_recording(wav(struct.pack(f'<{len(samples)}h', *samples)))
    assert peak == 30
    assert peak >= 8
    with wave.open(io.BytesIO(result), 'rb') as reader:
        assert reader.getframerate() == 16000
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.getnframes() >= len(samples) * 2 - 1
        import audioop
        assert audioop.max(reader.readframes(reader.getnframes()), 2) == 240


def test_digital_silence():
    _, peak = prepare_recording(wav(b'\x00\x00' * 8000))
    assert peak == 0


def test_unsigned_8_bit_silence():
    _, peak = prepare_recording(wav(bytes([128]) * 160, width=1))
    assert peak == 0


def test_stereo_converted_to_mono():
    result, peak = prepare_recording(wav(struct.pack('<hh', 200, 100) * 160, channels=2))
    assert peak == 150
    with wave.open(io.BytesIO(result), 'rb') as reader:
        assert reader.getnchannels() == 1


@pytest.mark.parametrize('data', [b'not a WAV', wav(b''), wav(b'\x00\x00' * 160)[:-20]])
def test_invalid_audio_is_not_silence(data):
    with pytest.raises((ValueError, EOFError, wave.Error)):
        prepare_recording(data)


@pytest.mark.parametrize('text', ['yes', 'no', 'thanks', 'bye', 'అవును', 'వద్దు', 'हाँ', 'नहीं'])
def test_valid_short_answers(text):
    assert not unusable_transcript(text)


@pytest.mark.parametrize('text', ['', '...', '. . .', 'dot dot dot', '…'])
def test_punctuation_artifacts(text):
    assert unusable_transcript(text)


@pytest.mark.parametrize('language', ['te-IN', 'hi-IN', 'en-IN', 'te-en-IN', 'hi-en-IN'])
def test_single_support_greeting(language):
    opening = support_opening('FastKart Retail', language)
    assert opening.count('FastKart Retail') == 1
    assert opening.count('AI') == 1
    assert opening.count('?') == 1
    assert 'Karthikeya' not in opening



def test_live_support_opening_respects_selected_language_profile():
    telugu = support_opening("Crazy Cloths", "te-IN")
    mixed = support_opening("Crazy Cloths", "te-en-IN")
    assert "AI assistant" in mixed and "help" in mixed
    assert "నుంచి" in mixed and "తరఫున" not in mixed
    assert "AI assistant" not in telugu and "help" not in telugu
    assert "help" in support_opening("Crazy Cloths", "hi-en-IN")
    assert "help" not in support_opening("Crazy Cloths", "hi-IN")
