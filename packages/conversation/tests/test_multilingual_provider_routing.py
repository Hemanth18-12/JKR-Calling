"""Regression tests for multi-provider LLM routing, reasoning suppression, and streaming failover."""
from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from jkr_conversation.llm_client import (
    MultiProviderLLMClient,
    get_default_client,
    llm_circuit_status,
    reset_llm_circuits,
)
from jkr_conversation.streaming_llm import (
    LLMFailureClass,
    LLMResponseCompleted,
    LLMResponseFailed,
    LLMResponseStarted,
    LLMStreamRoute,
    TextDelta,
    build_chat_payload,
    provider_endpoint_and_headers,
    stream_openai_chat_completion,
    stream_with_failover,
    strip_reasoning_markup,
)


class _FakeStreamResponse:
    def __init__(self, status_code: int, lines: list[str]):
        self.status_code = status_code
        self._lines = lines

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def aiter_lines(self):
        for line in self._lines:
            yield line


def test_groq_payload_and_inworld_basic_auth():
    payload = build_chat_payload(
        provider="groq",
        model="openai/gpt-oss-20b",
        system="sys",
        user="hi",
        max_tokens=150,
        temperature=0.5,
        stream=True,
    )
    assert payload["reasoning_effort"] == "low"
    assert payload["include_reasoning"] is False
    assert payload["max_completion_tokens"] >= 512
    assert "max_tokens" not in payload

    url, headers = provider_endpoint_and_headers("inworld", "b64_key==")
    assert url == "https://api.inworld.ai/v1/chat/completions"
    assert headers["Authorization"] == "Basic b64_key=="
    assert "Bearer" not in headers["Authorization"]

    # Should not double-prefix Basic
    _, headers2 = provider_endpoint_and_headers("inworld", "Basic b64_key==")
    assert headers2["Authorization"] == "Basic b64_key=="


def test_strip_reasoning_markup_handles_closed_and_unclosed():
    cleaned, saw = strip_reasoning_markup("<think>secret plan</think>Hi అండి!")
    assert cleaned == "Hi అండి!"
    assert saw is True

    cleaned2, saw2 = strip_reasoning_markup("Hello <think>never finish")
    assert cleaned2 == "Hello "
    assert saw2 is True


@pytest.mark.asyncio
async def test_stream_suppresses_delta_reasoning_and_split_think_tags():
    lines = [
        "data: " + json.dumps({"id": "c1", "choices": [{"delta": {"reasoning": "internal chain", "content": "<thi"}}]}),
        "data: " + json.dumps({"id": "c1", "choices": [{"delta": {"content": "nk>hidden</th"}}]}),
        "data: " + json.dumps({"id": "c1", "choices": [{"delta": {"content": "ink>Sure, I can book that."}}]}),
        "data: [DONE]",
    ]
    fake_client = MagicMock()
    fake_client.stream = MagicMock(return_value=_FakeStreamResponse(200, lines))
    with patch("jkr_conversation.streaming_llm.get_shared_http_client", return_value=fake_client):
        events = [
            ev async for ev in stream_openai_chat_completion(
                api_key="gsk_test",
                model="openai/gpt-oss-20b",
                system="s",
                user="u",
                max_tokens=120,
                provider="groq",
            )
        ]

    text = "".join(ev.text for ev in events if isinstance(ev, TextDelta))
    assert "internal chain" not in text
    assert "hidden" not in text
    assert "<think" not in text
    assert text == "Sure, I can book that."
    assert any(isinstance(ev, LLMResponseCompleted) for ev in events)


@pytest.mark.asyncio
async def test_openai_403_fails_over_to_inworld_with_basic_auth():
    reset_llm_circuits()
    seen_calls: list[tuple[str, str]] = []

    async def fake_post(url, headers=None, json=None):
        seen_calls.append((url, headers["Authorization"]))
        req = httpx.Request("POST", url)
        if "api.openai.com" in url:
            return httpx.Response(403, request=req)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Hello from Inworld", "reasoning": "SECRET"}}]},
            request=req,
        )

    fake_client = MagicMock()
    fake_client.post = AsyncMock(side_effect=fake_post)
    client = MultiProviderLLMClient(
        openai_api_key="sk_openai",
        inworld_api_key="iw_b64==",
        provider_order=("openai", "inworld"),
        inworld_enabled=True,
    )
    with patch("jkr_conversation.llm_client._get_http_client", return_value=fake_client):
        out = await client.complete_text(system="s", user="u")

    assert out == "Hello from Inworld"
    assert client.last_provider_used == "inworld"
    assert seen_calls[0][0].startswith("https://api.openai.com")
    assert seen_calls[1] == ("https://api.inworld.ai/v1/chat/completions", "Basic iw_b64==")
    assert llm_circuit_status()["openai"]["state"] == "open"
    reset_llm_circuits()


@pytest.mark.asyncio
async def test_groq_429_fails_over_to_openai_and_opens_circuit():
    reset_llm_circuits()

    async def fake_post(url, headers=None, json=None):
        req = httpx.Request("POST", url)
        if "api.groq.com" in url:
            return httpx.Response(429, request=req)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Fallback reply"}}]},
            request=req,
        )

    fake_client = MagicMock()
    fake_client.post = AsyncMock(side_effect=fake_post)
    client = MultiProviderLLMClient(
        groq_api_key="gsk_key",
        openai_api_key="sk_key",
        provider_order=("groq", "openai"),
        groq_enabled=True,
    )
    with patch("jkr_conversation.llm_client._get_http_client", return_value=fake_client):
        assert await client.complete_text(system="s", user="u") == "Fallback reply"
        assert llm_circuit_status()["groq"]["state"] == "open"
        fake_client.post.reset_mock()
        # Second call skips Groq immediately because circuit is open.
        assert await client.complete_text(system="s", user="u") == "Fallback reply"
        assert fake_client.post.call_count == 1
        assert "openai.com" in fake_client.post.call_args.args[0]
    reset_llm_circuits()


@pytest.mark.asyncio
async def test_stream_with_failover_never_switches_after_emitting_text():
    routes = [
        LLMStreamRoute(provider="groq", api_key="g", model="m1"),
        LLMStreamRoute(provider="openai", api_key="o", model="m2"),
    ]
    calls: list[str] = []

    async def fake_factory(*, provider, **kwargs):
        calls.append(provider)
        yield LLMResponseStarted(request_id="r1", provider=provider, model="m")
        yield TextDelta(text="Partial ")
        yield LLMResponseFailed(failure_class=LLMFailureClass.STREAM_INTERRUPTED, message="dropped")

    events = [
        ev async for ev in stream_with_failover(
            routes, system="s", user="u", max_tokens=100, stream_factory=fake_factory
        )
    ]
    assert calls == ["groq"]
    assert any(isinstance(ev, LLMResponseFailed) for ev in events)


def test_get_default_client_supports_groq_only_and_inworld_only(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_STREAMING_LLM_ENABLED", raising=False)
    monkeypatch.delenv("INWORLD_API_KEY", raising=False)
    monkeypatch.delenv("INWORLD_LLM_ENABLED", raising=False)

    monkeypatch.setenv("GROQ_API_KEY", "gsk_only")
    monkeypatch.setenv("GROQ_STREAMING_LLM_ENABLED", "true")
    client = get_default_client()
    assert isinstance(client, MultiProviderLLMClient)

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_STREAMING_LLM_ENABLED", raising=False)
    monkeypatch.setenv("INWORLD_API_KEY", "iw_only==")
    monkeypatch.setenv("INWORLD_LLM_ENABLED", "true")
    client2 = get_default_client()
    assert isinstance(client2, MultiProviderLLMClient)
