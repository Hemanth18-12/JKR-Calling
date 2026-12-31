"""Multi-provider LLM client (Groq / OpenAI / Inworld) with in-process
circuit cooldowns, reasoning suppression, and secret-safe failover.

Every LLM-touching module in this package (extractor.py, prompt_builder.py)
depends only on the small `LLMClient` Protocol here, never on `httpx`/provider
specifics directly — preserving mock mode (no credentials, no network calls,
no cost) and letting tests inject a fake implementation with no network.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

import httpx

from jkr_conversation._shared_http import get_shared_http_client as _get_http_client

if TYPE_CHECKING:
    from jkr_conversation.streaming_llm import LLMResponseFailed, LLMStreamEvent, LLMStreamRoute

logger = logging.getLogger(__name__)

_DEFAULT_PROVIDER_ORDER = ("groq", "openai", "inworld")
_KNOWN_PROVIDERS = frozenset(_DEFAULT_PROVIDER_ORDER)
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_GROQ_FALLBACK_MODEL = "openai/gpt-oss-120b"
DEFAULT_INWORLD_MODEL = "inworld/models/gemma-4-26b-a4b-it"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

_AUTH_COOLDOWN_SECONDS = 300.0
_RATE_LIMIT_COOLDOWN_SECONDS = 30.0
_TRANSIENT_COOLDOWN_SECONDS = 15.0
_TRANSIENT_FAILURE_THRESHOLD = 3


@dataclass
class _CircuitState:
    open_until: float = 0.0
    consecutive_failures: int = 0
    last_error: str | None = None


_circuits: dict[str, _CircuitState] = {}


def _circuit_for(provider: str) -> _CircuitState:
    key = provider.strip().lower()
    state = _circuits.get(key)
    if state is None:
        state = _CircuitState()
        _circuits[key] = state
    return state


def _is_circuit_open(provider: str) -> bool:
    state = _circuit_for(provider)
    return state.open_until > time.monotonic()


def _record_provider_success(provider: str) -> None:
    state = _circuit_for(provider)
    state.open_until = 0.0
    state.consecutive_failures = 0
    state.last_error = None


def _record_provider_http_failure(provider: str, status_code: int) -> None:
    state = _circuit_for(provider)
    now = time.monotonic()
    state.last_error = f"http_{status_code}"
    if status_code in (401, 402, 403):
        state.consecutive_failures += 1
        state.open_until = max(state.open_until, now + _AUTH_COOLDOWN_SECONDS)
    elif status_code == 429:
        state.consecutive_failures += 1
        state.open_until = max(state.open_until, now + _RATE_LIMIT_COOLDOWN_SECONDS)
    elif status_code >= 500:
        state.consecutive_failures += 1
        if state.consecutive_failures >= _TRANSIENT_FAILURE_THRESHOLD:
            state.open_until = max(state.open_until, now + _TRANSIENT_COOLDOWN_SECONDS)


def _record_provider_transient_failure(provider: str, reason: str) -> None:
    state = _circuit_for(provider)
    now = time.monotonic()
    state.last_error = reason
    state.consecutive_failures += 1
    if state.consecutive_failures >= _TRANSIENT_FAILURE_THRESHOLD:
        state.open_until = max(state.open_until, now + _TRANSIENT_COOLDOWN_SECONDS)


def _record_stream_failure(provider: str, failure: LLMResponseFailed) -> None:
    from jkr_conversation.streaming_llm import LLMFailureClass

    fc = failure.failure_class
    if fc == LLMFailureClass.AUTH_ERROR:
        status = 403
        for code in (401, 402, 403):
            if str(code) in failure.message:
                status = code
                break
        _record_provider_http_failure(provider, status)
    elif fc == LLMFailureClass.RATE_LIMIT:
        _record_provider_http_failure(provider, 429)
    elif fc in (LLMFailureClass.TIMEOUT, LLMFailureClass.CONNECTION_ERROR, LLMFailureClass.PROVIDER_INTERNAL):
        _record_provider_transient_failure(provider, fc.value)


def llm_circuit_status() -> dict[str, dict[str, object]]:
    """Secret-safe snapshot of per-provider circuit breaker state."""
    now = time.monotonic()
    snapshot: dict[str, dict[str, object]] = {}
    for provider in _DEFAULT_PROVIDER_ORDER:
        state = _circuits.get(provider)
        if state is None:
            snapshot[provider] = {
                "state": "closed",
                "cooldown_remaining_s": 0.0,
                "consecutive_failures": 0,
                "last_error": None,
            }
            continue
        remaining = max(0.0, state.open_until - now)
        snapshot[provider] = {
            "state": "open" if remaining > 0.0 else "closed",
            "cooldown_remaining_s": round(remaining, 2),
            "consecutive_failures": state.consecutive_failures,
            "last_error": state.last_error,
        }
    return snapshot


def reset_llm_circuits() -> None:
    """Clear all in-process provider circuit cooldowns (primarily for tests)."""
    _circuits.clear()


def _parse_provider_order(raw: str | None = None) -> tuple[str, ...]:
    value = os.environ.get("LLM_PROVIDER_ORDER") if raw is None else raw
    if not value or not value.strip():
        return _DEFAULT_PROVIDER_ORDER
    seen: list[str] = []
    for item in value.split(","):
        name = item.strip().lower()
        if name in _KNOWN_PROVIDERS and name not in seen:
            seen.append(name)
    return tuple(seen) if seen else _DEFAULT_PROVIDER_ORDER


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() == "true"


class LLMClient(Protocol):
    async def complete_json(self, *, system: str, user: str, max_tokens: int = 300) -> dict | None: ...
    async def complete_text(self, *, system: str, user: str, max_tokens: int = 150) -> str | None: ...


@dataclass
class MultiProviderLLMClient:
    openai_api_key: str = ""
    groq_api_key: str = ""
    inworld_api_key: str = ""
    openai_model: str = DEFAULT_OPENAI_MODEL
    openai_response_model: str = DEFAULT_OPENAI_MODEL
    groq_model: str = DEFAULT_GROQ_MODEL
    groq_streaming_model: str = DEFAULT_GROQ_MODEL
    groq_fallback_model: str = DEFAULT_GROQ_FALLBACK_MODEL
    inworld_model: str = DEFAULT_INWORLD_MODEL
    provider_order: tuple[str, ...] | None = None
    groq_enabled: bool | None = None
    inworld_enabled: bool | None = None
    last_provider_used: str | None = field(default=None, init=False)
    last_model_used: str | None = field(default=None, init=False)

    def _effective_order(self) -> tuple[str, ...]:
        return self.provider_order if self.provider_order is not None else _parse_provider_order()

    def _routes(self, *, purpose: str, complex: bool = False, temperature: float = 0.6) -> list[LLMStreamRoute]:
        from jkr_conversation.streaming_llm import LLMStreamRoute

        groq_on = self.groq_enabled if self.groq_enabled is not None else _env_flag("GROQ_STREAMING_LLM_ENABLED")
        inworld_on = self.inworld_enabled if self.inworld_enabled is not None else _env_flag("INWORLD_LLM_ENABLED")

        routes: list[LLMStreamRoute] = []
        for provider in self._effective_order():
            if provider == "groq":
                key = self.groq_api_key.strip()
                if not key or not groq_on or _is_circuit_open("groq"):
                    continue
                if complex:
                    model = self.groq_fallback_model
                elif purpose == "stream":
                    model = self.groq_streaming_model
                else:
                    model = self.groq_model
                routes.append(LLMStreamRoute(provider="groq", api_key=key, model=model, temperature=temperature))
            elif provider == "openai":
                key = self.openai_api_key.strip()
                if not key or _is_circuit_open("openai"):
                    continue
                model = self.openai_model if purpose == "json" else self.openai_response_model
                routes.append(LLMStreamRoute(provider="openai", api_key=key, model=model, temperature=temperature))
            elif provider == "inworld":
                key = self.inworld_api_key.strip()
                if not key or not inworld_on or _is_circuit_open("inworld"):
                    continue
                routes.append(LLMStreamRoute(provider="inworld", api_key=key, model=self.inworld_model, temperature=temperature))
        return routes

    async def _post_completion(
        self, *, route: LLMStreamRoute, system: str, user: str, max_tokens: int, json_mode: bool, op: str,
    ) -> str | None:
        from jkr_conversation.streaming_llm import (
            build_chat_payload,
            provider_endpoint_and_headers,
            strip_reasoning_markup,
        )

        url, headers = provider_endpoint_and_headers(route.provider, route.api_key)
        payload = build_chat_payload(
            provider=route.provider,
            model=route.model,
            system=system,
            user=user,
            max_tokens=max_tokens,
            temperature=route.temperature,
            json_mode=json_mode,
        )
        try:
            client = _get_http_client()
            async with asyncio.timeout(4.0):
                response = await client.post(url, headers=headers, json=payload)
            status_code = response.status_code
            if status_code >= 400:
                _record_provider_http_failure(route.provider, status_code)
                logger.warning(
                    "LLM %s failed provider=%s model=%s status=%d", op, route.provider, route.model, status_code
                )
                return None
            body = response.json()
            message = body["choices"][0]["message"]
            # NEVER read message.reasoning or message.reasoning_content.
            raw_content = message.get("content")
            if not isinstance(raw_content, str):
                return None
            cleaned, _ = strip_reasoning_markup(raw_content)
            cleaned = cleaned.strip()
            if not cleaned:
                return None
            _record_provider_success(route.provider)
            return cleaned
        except (TimeoutError, httpx.TimeoutException, httpx.ConnectError) as exc:
            _record_provider_transient_failure(route.provider, type(exc).__name__)
            logger.warning(
                "LLM %s failed provider=%s model=%s error=%s", op, route.provider, route.model, type(exc).__name__
            )
            return None
        except Exception as exc:  # noqa: BLE001 — must never propagate into a live phone call
            logger.warning(
                "LLM %s failed provider=%s model=%s error=%s", op, route.provider, route.model, type(exc).__name__
            )
            return None

    async def complete_json(
        self, *, system: str, user: str, max_tokens: int = 300, complex: bool = False
    ) -> dict | None:
        """Returns None on any failure — callers treat None like "no LLM
        configured" and fall back to their heuristic, never raising."""
        self.last_provider_used = None
        self.last_model_used = None
        for route in self._routes(purpose="json", complex=complex, temperature=0.2):
            cleaned = await self._post_completion(
                route=route, system=system, user=user, max_tokens=max_tokens, json_mode=True, op="complete_json"
            )
            if cleaned is None:
                continue
            try:
                parsed = json.loads(cleaned)
            except (TypeError, ValueError):
                logger.warning("LLM complete_json invalid JSON provider=%s model=%s", route.provider, route.model)
                continue
            if isinstance(parsed, dict):
                self.last_provider_used = route.provider
                self.last_model_used = route.model
                return parsed
        return None

    async def complete_text(
        self, *, system: str, user: str, max_tokens: int = 150, complex: bool = False
    ) -> str | None:
        self.last_provider_used = None
        self.last_model_used = None
        for route in self._routes(purpose="text", complex=complex, temperature=0.6):
            cleaned = await self._post_completion(
                route=route, system=system, user=user, max_tokens=max_tokens, json_mode=False, op="complete_text"
            )
            if cleaned is not None:
                self.last_provider_used = route.provider
                self.last_model_used = route.model
                return cleaned
        return None

    def stream_text(
        self, *, system: str, user: str, max_tokens: int = 150, complex: bool = False
    ) -> AsyncIterator[LLMStreamEvent]:
        """Streaming counterpart to complete_text(), failing over across
        healthy routes ONLY before any TextDelta is emitted."""
        from jkr_conversation.streaming_llm import stream_with_failover

        self.last_provider_used = None
        self.last_model_used = None
        routes = self._routes(purpose="stream", complex=complex, temperature=0.6)

        def _on_failure(route: LLMStreamRoute, failure: LLMResponseFailed) -> None:
            _record_stream_failure(route.provider, failure)
            logger.warning(
                "LLM stream_text failed provider=%s model=%s class=%s",
                route.provider,
                route.model,
                failure.failure_class.value,
            )

        def _on_success(route: LLMStreamRoute) -> None:
            _record_provider_success(route.provider)
            self.last_provider_used = route.provider
            self.last_model_used = route.model

        return self._tracked_stream(
            stream_with_failover(
                routes,
                system=system,
                user=user,
                max_tokens=max_tokens,
                on_failure=_on_failure,
                on_success=_on_success,
            )
        )

    async def _tracked_stream(self, inner: AsyncIterator[LLMStreamEvent]) -> AsyncIterator[LLMStreamEvent]:
        from jkr_conversation.streaming_llm import LLMResponseStarted

        async for event in inner:
            if isinstance(event, LLMResponseStarted):
                if event.provider is not None:
                    self.last_provider_used = event.provider
                if event.model is not None:
                    self.last_model_used = event.model
            yield event


@dataclass
class OpenAILLMClient:
    api_key: str
    # Backwards-compatible wrapper that keeps direct OpenAILLMClient(api_key=...)
    # construction working while transparently routing through
    # MultiProviderLLMClient with Groq/Inworld failover when configured.
    model: str = DEFAULT_OPENAI_MODEL
    response_model: str = DEFAULT_OPENAI_MODEL
    last_provider_used: str | None = field(default=None, init=False)
    last_model_used: str | None = field(default=None, init=False)

    def _delegate(self) -> MultiProviderLLMClient:
        groq_streaming_model = os.environ.get("GROQ_STREAMING_MODEL") or DEFAULT_GROQ_MODEL
        groq_model = os.environ.get("GROQ_LLM_MODEL") or groq_streaming_model
        return MultiProviderLLMClient(
            openai_api_key=self.api_key,
            groq_api_key=os.environ.get("GROQ_API_KEY") or "",
            inworld_api_key=os.environ.get("INWORLD_API_KEY") or "",
            openai_model=self.model,
            openai_response_model=self.response_model,
            groq_model=groq_model,
            groq_streaming_model=groq_streaming_model,
            groq_fallback_model=os.environ.get("GROQ_FALLBACK_LLM_MODEL") or DEFAULT_GROQ_FALLBACK_MODEL,
            inworld_model=os.environ.get("INWORLD_LLM_MODEL") or DEFAULT_INWORLD_MODEL,
        )

    async def complete_json(
        self, *, system: str, user: str, max_tokens: int = 300, complex: bool = False
    ) -> dict | None:
        delegate = self._delegate()
        result = await delegate.complete_json(system=system, user=user, max_tokens=max_tokens, complex=complex)
        self.last_provider_used = delegate.last_provider_used
        self.last_model_used = delegate.last_model_used
        return result

    async def complete_text(
        self, *, system: str, user: str, max_tokens: int = 150, complex: bool = False
    ) -> str | None:
        delegate = self._delegate()
        result = await delegate.complete_text(system=system, user=user, max_tokens=max_tokens, complex=complex)
        self.last_provider_used = delegate.last_provider_used
        self.last_model_used = delegate.last_model_used
        return result

    def stream_text(
        self, *, system: str, user: str, max_tokens: int = 150, complex: bool = False
    ) -> AsyncIterator[LLMStreamEvent]:
        delegate = self._delegate()
        return self._proxy_stream(delegate, delegate.stream_text(system=system, user=user, max_tokens=max_tokens, complex=complex))

    async def _proxy_stream(
        self, delegate: MultiProviderLLMClient, inner: AsyncIterator[LLMStreamEvent]
    ) -> AsyncIterator[LLMStreamEvent]:
        try:
            async for event in inner:
                self.last_provider_used = delegate.last_provider_used
                self.last_model_used = delegate.last_model_used
                yield event
        finally:
            self.last_provider_used = delegate.last_provider_used
            self.last_model_used = delegate.last_model_used


def _has_configured_provider() -> tuple[str, str, str]:
    openai_key = (os.environ.get("OPENAI_API_KEY") or os.environ.get("OPENAI_KEY") or "").strip()
    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip() if _env_flag("GROQ_STREAMING_LLM_ENABLED") else ""
    inworld_key = (os.environ.get("INWORLD_API_KEY") or "").strip() if _env_flag("INWORLD_LLM_ENABLED") else ""
    return openai_key, groq_key, inworld_key


def get_default_client() -> LLMClient | None:
    """None means "no real LLM configured" — every caller in this package
    must treat that as a first-class, expected mode, not an error path."""
    openai_key, groq_key, inworld_key = _has_configured_provider()
    if not (openai_key or groq_key or inworld_key):
        try:
            from dotenv import find_dotenv, load_dotenv

            dotenv_path = find_dotenv(usecwd=True)
            if dotenv_path:
                load_dotenv(dotenv_path)
            openai_key, groq_key, inworld_key = _has_configured_provider()
        except Exception:
            pass
    if not (openai_key or groq_key or inworld_key):
        return None
    groq_streaming_model = os.environ.get("GROQ_STREAMING_MODEL") or DEFAULT_GROQ_MODEL
    groq_model = os.environ.get("GROQ_LLM_MODEL") or groq_streaming_model
    return MultiProviderLLMClient(
        openai_api_key=openai_key,
        groq_api_key=groq_key,
        inworld_api_key=inworld_key,
        openai_model=os.environ.get("TURN_UNDERSTANDING_MODEL", DEFAULT_OPENAI_MODEL),
        openai_response_model=os.environ.get("CONVERSATION_RESPONSE_MODEL", DEFAULT_OPENAI_MODEL),
        groq_model=groq_model,
        groq_streaming_model=groq_streaming_model,
        groq_fallback_model=os.environ.get("GROQ_FALLBACK_LLM_MODEL") or DEFAULT_GROQ_FALLBACK_MODEL,
        inworld_model=os.environ.get("INWORLD_LLM_MODEL") or DEFAULT_INWORLD_MODEL,
        provider_order=_parse_provider_order(),
        groq_enabled=bool(groq_key),
        inworld_enabled=bool(inworld_key),
    )
