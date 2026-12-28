import io
import logging
import wave
from types import SimpleNamespace

import pytest

from app.live_providers.speech_diagnostics import log_provider_failure, pcm_to_wav
from app.live_providers.tts_recovery import try_speech_routes, synthesize_with_recovery


def test_pcm_wav_has_correct_header_and_frames():
    raw = b'\x01\x00\xff\xff' * 160
    with wave.open(io.BytesIO(pcm_to_wav(raw)), 'rb') as reader:
        assert reader.getframerate() == 24000
        assert reader.getnchannels() == 1
        assert reader.getsampwidth() == 2
        assert reader.readframes(reader.getnframes()) == raw


@pytest.mark.parametrize('pcm', [b'', b'\x01', b'abc'])
def test_invalid_pcm_rejected(pcm):
    with pytest.raises(ValueError):
        pcm_to_wav(pcm)


def test_diagnostic_does_not_log_secret(caplog):
    error = RuntimeError('secret-key-and-customer-data')
    error.response = SimpleNamespace(status_code=429)
    with caplog.at_level(logging.WARNING):
        log_provider_failure(logging.getLogger('test'), 'sarvam_stt', error)
    assert '429' in caplog.text
    assert 'secret-key-and-customer-data' not in caplog.text


@pytest.mark.asyncio
async def test_route_success_stops_fallback():
    called = []
    async def fail():
        called.append('first')
        raise RuntimeError('failed')
    async def succeed():
        called.append('second')
        return b'audio'
    async def unused():
        called.append('third')
        return b'other'
    assert await try_speech_routes([('first', fail), ('second', succeed), ('third', unused)]) == b'audio'
    assert called == ['first', 'second']


@pytest.mark.asyncio
async def test_all_routes_fail():
    async def empty():
        return None
    with pytest.raises(RuntimeError, match='All configured'):
        await try_speech_routes([('first', empty)])
    with pytest.raises(RuntimeError, match='All configured'):
        await try_speech_routes([])


@pytest.mark.asyncio
async def test_provider_fallback_preserves_language_and_drops_foreign_voice(monkeypatch):
    import app.live_providers.tts_recovery as module
    called = []
    class Cartesia:
        def __init__(self, **kwargs):
            called.append(('cartesia', kwargs))
        async def synthesize(self, **kwargs):
            called.append(('request1', kwargs))
            raise RuntimeError('primary failed')
    class Sarvam:
        def __init__(self, **kwargs):
            called.append(('sarvam', kwargs))
        async def synthesize(self, **kwargs):
            called.append(('request2', kwargs))
            return b'audio'
    monkeypatch.setattr(module, 'CartesiaTTS', Cartesia)
    monkeypatch.setattr(module, 'SarvamTTS', Sarvam)
    settings = SimpleNamespace(tts_provider='cartesia', cartesia_api_key='test', cartesia_model='sonic-3.6',
                               sarvam_tts_api_key='test', sarvam_api_key='', openai_api_key='test')
    assert await synthesize_with_recovery(text='నమస్కారం', language_code='te-IN', settings=settings,
                                          speaker='cartesia-voice') == b'audio'
    assert called[0][1]['speaker'] == 'cartesia-voice'
    assert 'speaker' not in called[2][1]
    assert called[3][1]['language_code'] == 'te-IN'
    assert called[3][1]['allow_openai_fallback'] is False
