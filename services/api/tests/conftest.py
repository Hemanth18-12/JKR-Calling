"""Isolate process-local provider health across independent offline cases."""
import pytest


@pytest.fixture(autouse=True)
def isolate_speech_circuit(monkeypatch):
    from app.live_providers import sarvam_stt
    from app.live_providers.speech_deadline import SpeechCircuit

    monkeypatch.setattr(sarvam_stt, "_sarvam_circuit", SpeechCircuit())
