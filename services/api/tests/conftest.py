"""Isolate process-local provider health across independent offline cases."""
import pytest


@pytest.fixture(autouse=True)
def isolate_speech_circuit(monkeypatch):
    from app.live_providers import sarvam_stt
    from app.live_providers.speech_deadline import SpeechCircuit
    from app.live_providers.tts_recovery import reset_tts_circuits

    monkeypatch.setattr(sarvam_stt, "_sarvam_circuit", SpeechCircuit())
    reset_tts_circuits()
