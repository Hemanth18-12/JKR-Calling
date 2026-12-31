from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.config import Settings
from app.live_providers import preflight
from app.live_providers.readiness import assess_voice_readiness
from app.modules.live_call import service


def _settings(**overrides):
    values = dict(
        _env_file=None,
        enable_live_calls=True,
        authorized_test_numbers="+12025550123",
        public_webhook_base_url="https://example.test",
        twilio_account_sid="synthetic-account",
        twilio_auth_token="synthetic-auth-token",
        twilio_from_number="+12025550124",
        sarvam_api_key="",
        sarvam_tts_api_key="",
        cartesia_api_key="",
        openai_api_key="",
        twilio_voice_transport="media_stream",
        stt_mode="streaming",
        tts_mode="streaming",
        stt_stream_failure_policy="batch_next_turn",
    )
    values.update(overrides)
    return Settings(**values)


def test_openai_only_can_fall_back_but_is_not_native_streaming():
    report = assess_voice_readiness(_settings(openai_api_key="synthetic-openai"), "hi-IN")
    assert report.ready
    assert report.stt_routes == ("openai_whisper",)
    assert report.tts_routes == ("openai",)
    assert any("batch Whisper" in warning for warning in report.warnings)
    assert any("batch OpenAI" in warning for warning in report.warnings)


def test_fail_policy_requires_sarvam_for_streaming():
    report = assess_voice_readiness(_settings(openai_api_key="synthetic-openai", stt_stream_failure_policy="fail"), "hi-IN")
    assert not report.ready
    assert not report.stt_routes
    assert any("Streaming STT requires" in blocker for blocker in report.speech_blockers)


def test_cartesia_only_cannot_recognize_speech():
    report = assess_voice_readiness(_settings(cartesia_api_key="synthetic-cartesia"), "en-IN")
    assert not report.ready
    assert not report.stt_routes
    assert report.tts_routes == ("cartesia",)
    assert any("No speech recognition route" in blocker for blocker in report.speech_blockers)


def test_sarvam_both_routes_available_without_openai():
    report = assess_voice_readiness(_settings(sarvam_api_key="synthetic-sarvam"), "te-IN")
    assert report.ready
    assert report.stt_routes == ("sarvam_streaming", "sarvam_batch")
    assert report.tts_routes == ("sarvam",)
    assert any("deterministic templates" in warning for warning in report.warnings)


def test_record_mode_uses_batch_even_when_streaming_requested():
    report = assess_voice_readiness(_settings(sarvam_api_key="synthetic-sarvam", twilio_voice_transport="record"), "te-IN")
    assert report.ready
    assert report.stt_mode == report.tts_mode == "batch"
    assert report.stt_routes == ("sarvam_batch",)
    assert any("latency target is unverified" in warning for warning in report.warnings)


@pytest.mark.parametrize("url", ["http://example.test", "https://localhost:8443", "https://127.0.0.1", "https://10.1.2.3", "https://user:secret@example.test", "https://example.test:foo", "https://example.test?token=secret"])
def test_unusable_callbacks_block_readiness(url):
    report = assess_voice_readiness(_settings(sarvam_api_key="synthetic-sarvam", public_webhook_base_url=url), "te-IN")
    assert not report.ready
    assert any("PUBLIC_WEBHOOK_BASE_URL" in blocker for blocker in report.call_blockers)


async def test_config_preflight_never_calls_providers_and_does_not_print_values(monkeypatch, capsys):
    settings = _settings(sarvam_api_key="synthetic-provider-key")
    monkeypatch.setattr(preflight, "get_settings", lambda: settings)
    monkeypatch.setattr(preflight, "check_language", AsyncMock(side_effect=AssertionError("provider was invoked")))
    assert await preflight.main(["--check-config"]) == 0
    result = capsys.readouterr().out
    payload = json.loads(result)
    assert payload["credentials_verified"] is False
    assert set(payload["languages"]) == {"te-IN", "hi-IN", "en-IN"}
    assert all(report["configured"] for report in payload["languages"].values())
    for value in ("synthetic-auth-token", "synthetic-provider-key", "+12025550123", "example.test"):
        assert value not in result
    preflight.check_language.assert_not_called()


async def test_config_preflight_exits_nonzero_on_unconfigured_route(monkeypatch, capsys):
    monkeypatch.setattr(preflight, "get_settings", lambda: _settings())
    assert await preflight.main(["--check-config", "--language", "te-IN"]) == 1
    assert json.loads(capsys.readouterr().out)["languages"]["te-IN"]["configured"] is False


@pytest.mark.parametrize("flags", [[], ["--check-config", "--allow-billable"]])
async def test_preflight_requires_an_explicit_mode(flags):
    with pytest.raises(SystemExit) as exc:
        await preflight.main(flags)
    assert exc.value.code == 2


async def test_live_call_guard_does_not_dial_or_save_call_when_no_stt(monkeypatch):
    agent = SimpleNamespace(published_version_id=uuid.uuid4(), primary_language="te-IN")
    version = SimpleNamespace(id=agent.published_version_id)
    results = [SimpleNamespace(scalar_one_or_none=lambda item=item: item) for item in (agent, version, None, None)]
    db = Mock()
    db.execute = AsyncMock(side_effect=results)
    db.flush = AsyncMock()
    dial = AsyncMock(side_effect=AssertionError("No call should be placed"))
    monkeypatch.setattr(service, "TwilioClient", Mock(return_value=SimpleNamespace(create_call=dial)))
    with pytest.raises(HTTPException) as error:
        await service.start_live_test_call(
            db, None, settings=_settings(cartesia_api_key="synthetic-cartesia"),
            workspace_id=uuid.uuid4(), agent_id=uuid.uuid4(), to_number="+12025550123",
        )
    assert error.value.status_code == 503
    assert "No speech recognition route" in error.value.detail
    assert "no phone call was placed" in error.value.detail
    db.add.assert_not_called()
    db.flush.assert_not_called()
    dial.assert_not_called()


@pytest.mark.parametrize("bad", ["*", "+12025550123,*", "+12025550123,invalid", "12025550123"])
def test_invalid_outbound_allowlist_fails_closed(bad):
    settings = _settings(authorized_test_numbers=bad, sarvam_api_key="mock")
    assert not settings.is_authorized_test_number("+12025550123")
    assert not settings.is_authorized_test_number("+12025550199")
    report = assess_voice_readiness(settings, "en-IN")
    assert not report.ready
    assert any("E.164" in blocker for blocker in report.call_blockers)


def test_allowlist_requires_exact_e164_destination():
    settings = _settings(authorized_test_numbers=" +12025550123, +12025550124 ", sarvam_api_key="mock")
    assert settings.is_authorized_test_number("+12025550124")
    assert not settings.is_authorized_test_number("+12025550125")
    assert assess_voice_readiness(settings, "te-IN").ready

@pytest.mark.parametrize("lang", ["te-IN", "te-en-IN"])
def test_openai_only_cannot_synthesize_telugu(lang):
    report = assess_voice_readiness(_settings(openai_api_key="synthetic-openai"), lang)
    assert not report.ready
    assert report.tts_routes == ()
    assert any("Telugu" in warning for warning in report.warnings)


def test_strict_streaming_cannot_dial_with_batch_only_voice():
    report = assess_voice_readiness(_settings(openai_api_key="test", tts_stream_failure_policy="fail"), "en-IN")
    assert not report.ready
    assert any("Streaming TTS" in item for item in report.speech_blockers)
