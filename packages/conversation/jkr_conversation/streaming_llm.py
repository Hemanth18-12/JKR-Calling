"""P5 — provider-neutral streaming LLM response generation. Lives alongside
llm_client.py (not in services/api) because response generation is a
jkr_conversation concern, shared by both the real-call path and Test Lab —
same reasoning `OpenAILLMClient` itself already follows.

No `openai` SDK dependency — checked before writing this (see
docs/P5_STREAMING_LLM_AUDIT.md): none is installed anywhere in this
workspace, and every existing provider integration in this codebase
(Sarvam STT/TTS/streaming-STT, OpenAI batch chat/embeddings) hand-rolls raw
`httpx` calls. `stream_openai_chat_completion` continues that pattern
rather than introducing a new one, parsing OpenAI's SSE format exactly as
verified against the live API (not guessed) in the audit doc.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from jkr_conversation._shared_http import get_shared_http_client

OPENAI_CHAT_COMPLETIONS_URL = "https://api.openai.com/v1/chat/completions"
GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
INWORLD_CHAT_COMPLETIONS_URL = "https://api.inworld.ai/v1/chat/completions"

_THINK_BLOCK_RE = re.compile(r"<think(?:\s[^>]*)?>.*?</think\s*>", re.IGNORECASE | re.DOTALL)
_UNCLOSED_THINK_RE = re.compile(r"<think(?:\s[^>]*)?>.*$|<think(?:\s.*)?$", re.IGNORECASE | re.DOTALL)
_STRAY_CLOSE_THINK_RE = re.compile(r"</think\s*>", re.IGNORECASE)
_OPEN_OR_CLOSE_THINK_RE = re.compile(r"<think(?:\s[^>]*)?>|</think\s*>", re.IGNORECASE)
_CLOSE_THINK_RE = re.compile(r"</think\s*>", re.IGNORECASE)
_PARTIAL_OPEN_RE = re.compile(r"^<think(?:\s.*)?$", re.IGNORECASE | re.DOTALL)
_PARTIAL_CLOSE_RE = re.compile(r"^</think\s*$", re.IGNORECASE | re.DOTALL)


def _is_partial_tag_prefix(tail_lower: str, *, in_think: bool) -> bool:
    if in_think:
        return "</think".startswith(tail_lower) or bool(_PARTIAL_CLOSE_RE.match(tail_lower))
    return (
        "<think".startswith(tail_lower)
        or "</think".startswith(tail_lower)
        or bool(_PARTIAL_OPEN_RE.match(tail_lower))
        or bool(_PARTIAL_CLOSE_RE.match(tail_lower))
    )


def strip_reasoning_markup(text: str) -> tuple[str, bool]:
    """Strip <think>...</think> blocks, unclosed trailing <think> sections,
    and stray </think> tags. Returns (cleaned_text, saw_reasoning_markup)."""
    if not text:
        return "", False
    saw_markup = False
    cleaned, n1 = _THINK_BLOCK_RE.subn("", text)
    saw_markup = saw_markup or n1 > 0
    cleaned, n2 = _UNCLOSED_THINK_RE.subn("", cleaned)
    saw_markup = saw_markup or n2 > 0
    cleaned, n3 = _STRAY_CLOSE_THINK_RE.subn("", cleaned)
    saw_markup = saw_markup or n3 > 0
    return cleaned, saw_markup


class _StreamingThinkStripper:
    """Stateful filter that strips <think>...</think> (including unclosed
    trailing blocks and tags split across SSE deltas) before TextDelta is
    emitted to callers."""

    def __init__(self) -> None:
        self._in_think = False
        self._pending = ""
        self.saw_think_tag = False

    def feed(self, chunk: str) -> str:
        if not chunk:
            return ""
        self._pending += chunk
        emitted: list[str] = []

        while self._pending:
            if self._in_think:
                close_match = _CLOSE_THINK_RE.search(self._pending)
                if close_match is not None:
                    self._pending = self._pending[close_match.end():]
                    self._in_think = False
                    continue
                lt_idx = self._pending.rfind("<")
                if lt_idx != -1 and _is_partial_tag_prefix(self._pending[lt_idx:].lower(), in_think=True):
                    self._pending = self._pending[lt_idx:]
                else:
                    self._pending = ""
                break

            tag_match = _OPEN_OR_CLOSE_THINK_RE.search(self._pending)
            if tag_match is not None:
                if tag_match.start() > 0:
                    emitted.append(self._pending[:tag_match.start()])
                self.saw_think_tag = True
                if tag_match.group(0).lower().startswith("<think"):
                    self._in_think = True
                self._pending = self._pending[tag_match.end():]
                continue

            lt_idx = self._pending.rfind("<")
            if lt_idx != -1 and _is_partial_tag_prefix(self._pending[lt_idx:].lower(), in_think=False):
                if lt_idx > 0:
                    emitted.append(self._pending[:lt_idx])
                self._pending = self._pending[lt_idx:]
                break

            emitted.append(self._pending)
            self._pending = ""

        return "".join(emitted)

    def flush(self) -> str:
        if self._in_think:
            self._pending = ""
            return ""
        if self._pending and _PARTIAL_OPEN_RE.match(self._pending):
            self.saw_think_tag = True
            self._pending = ""
            return ""
        if self._pending and _PARTIAL_CLOSE_RE.match(self._pending):
            self.saw_think_tag = True
            self._pending = ""
            return ""
        leftover = self._pending
        self._pending = ""
        return leftover


def provider_endpoint_and_headers(provider: str, api_key: str) -> tuple[str, dict[str, str]]:
    """Return (chat_completions_url, auth_headers) for openai | groq | inworld.
    Inworld Standard API keys are already Base64-encoded and use Basic auth
    (never Bearer, never double-encoded)."""
    normalized = provider.strip().lower()
    if normalized == "groq":
        return GROQ_CHAT_COMPLETIONS_URL, {"Authorization": f"Bearer {api_key}"}
    if normalized == "inworld":
        raw_key = api_key.removeprefix("Basic ").strip()
        return INWORLD_CHAT_COMPLETIONS_URL, {"Authorization": f"Basic {raw_key}"}
    return OPENAI_CHAT_COMPLETIONS_URL, {"Authorization": f"Bearer {api_key}"}


def build_chat_payload(
    *,
    provider: str,
    model: str,
    system: str,
    user: str,
    max_tokens: int,
    temperature: float,
    stream: bool = False,
    json_mode: bool = False,
) -> dict:
    payload: dict = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
    }
    if provider.strip().lower() == "groq":
        payload["reasoning_effort"] = "low"
        payload["include_reasoning"] = False
        payload["max_completion_tokens"] = max(max_tokens, 512)
    else:
        payload["max_tokens"] = max_tokens
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
    return payload


@dataclass(frozen=True)
class LLMStreamRoute:
    provider: str  # "openai" | "groq" | "inworld"
    api_key: str
    model: str
    temperature: float = 0.6


@dataclass(frozen=True)
class LLMResponseStarted:
    request_id: str | None
    provider: str | None = None
    model: str | None = None


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class LLMUsage:
    input_tokens: int | None
    output_tokens: int | None


@dataclass(frozen=True)
class LLMResponseCompleted:
    full_text: str


class LLMFailureClass(StrEnum):
    AUTH_ERROR = "auth_error"
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"
    PROVIDER_INTERNAL = "provider_internal"
    INVALID_REQUEST = "invalid_request"
    STREAM_INTERRUPTED = "stream_interrupted"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LLMResponseFailed:
    failure_class: LLMFailureClass
    message: str


LLMStreamEvent = LLMResponseStarted | TextDelta | LLMUsage | LLMResponseCompleted | LLMResponseFailed


class StreamingLLMProvider(Protocol):
    def stream_response(self, *, system: str, user: str, max_tokens: int) -> AsyncIterator[LLMStreamEvent]: ...


async def stream_openai_chat_completion(
    *, api_key: str, model: str, system: str, user: str, max_tokens: int, temperature: float = 0.6,
    groq: bool = False, provider: str | None = None,
) -> AsyncIterator[LLMStreamEvent]:
    """Yields LLMResponseStarted once, then TextDelta per content fragment,
    then LLMUsage (if the provider supplies it — requested via
    stream_options.include_usage, only ever arrives once, after the final
    content chunk, per the verified contract), then exactly one of
    LLMResponseCompleted or LLMResponseFailed. Never raises — every failure
    mode becomes an LLMResponseFailed event, matching this package's
    established "never propagate a provider exception into a live call"
    contract (see llm_client.py's own docstring)."""
    import httpx

    resolved_provider = (provider or ("groq" if groq else "openai")).strip().lower()
    url, headers = provider_endpoint_and_headers(resolved_provider, api_key)
    payload_body = build_chat_payload(
        provider=resolved_provider,
        model=model,
        system=system,
        user=user,
        max_tokens=max_tokens,
        temperature=temperature,
        stream=True,
    )

    full_text_parts: list[str] = []
    think_stripper = _StreamingThinkStripper()
    try:
        client = get_shared_http_client()
        async with client.stream(
            "POST", url,
            headers=headers,
            json=payload_body,
        ) as response:
            if response.status_code in (401, 402, 403):
                yield LLMResponseFailed(failure_class=LLMFailureClass.AUTH_ERROR, message=f"HTTP {response.status_code}")
                return
            if response.status_code == 429:
                yield LLMResponseFailed(failure_class=LLMFailureClass.RATE_LIMIT, message=f"HTTP {response.status_code}")
                return
            if response.status_code >= 500:
                yield LLMResponseFailed(failure_class=LLMFailureClass.PROVIDER_INTERNAL, message=f"HTTP {response.status_code}")
                return
            if response.status_code >= 400:
                yield LLMResponseFailed(failure_class=LLMFailureClass.INVALID_REQUEST, message=f"HTTP {response.status_code}")
                return

            started = False
            done = False
            finish_reason: str | None = None
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[len("data:"):].lstrip()
                if payload == "[DONE]":
                    done = True
                    break
                try:
                    data = json.loads(payload)
                except (TypeError, ValueError):
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("error"):
                    yield LLMResponseFailed(failure_class=LLMFailureClass.PROVIDER_INTERNAL, message="Provider returned a streaming error")
                    return
                if not started:
                    started = True
                    yield LLMResponseStarted(request_id=data.get("id"), provider=resolved_provider, model=model)
                choices = data.get("choices") or []
                if choices:
                    choice = choices[0]
                    if choice.get("finish_reason") is not None:
                        finish_reason = choice.get("finish_reason")
                    delta = choice.get("delta") or {}
                    # NEVER read delta.reasoning or delta.reasoning_content.
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        cleaned = think_stripper.feed(content)
                        if cleaned:
                            full_text_parts.append(cleaned)
                            yield TextDelta(text=cleaned)
                usage = data.get("usage")
                if usage:
                    yield LLMUsage(input_tokens=usage.get("prompt_tokens"), output_tokens=usage.get("completion_tokens"))
            if not done:
                yield LLMResponseFailed(
                    failure_class=LLMFailureClass.STREAM_INTERRUPTED,
                    message="Provider stream ended before the completion marker",
                )
                return
            trailing = think_stripper.flush()
            if trailing:
                full_text_parts.append(trailing)
                yield TextDelta(text=trailing)
            full_text = "".join(full_text_parts)
            if think_stripper.saw_think_tag and not full_text.strip():
                yield LLMResponseFailed(
                    failure_class=LLMFailureClass.INVALID_REQUEST,
                    message="Unexpected reasoning markup",
                )
                return
            if finish_reason == "length" and not full_text_parts:
                yield LLMResponseFailed(
                    failure_class=LLMFailureClass.PROVIDER_INTERNAL,
                    message="Provider exhausted token limit before emitting content",
                )
                return
            yield LLMResponseCompleted(full_text=full_text)
    except httpx.TimeoutException as exc:
        yield LLMResponseFailed(failure_class=LLMFailureClass.TIMEOUT, message=type(exc).__name__)
    except httpx.ConnectError as exc:
        yield LLMResponseFailed(failure_class=LLMFailureClass.CONNECTION_ERROR, message=type(exc).__name__)
    except Exception as exc:  # noqa: BLE001 — must never raise into a live call, same contract as complete_text()
        yield LLMResponseFailed(failure_class=LLMFailureClass.UNKNOWN, message=type(exc).__name__)


# Bound provider wait only. Time spent by the consumer playing audio should
# never cancel its task or start a second provider.
_FIRST_TEXT_SECONDS = 2.5
_ALL_FIRST_TEXT_SECONDS = 5.0
_NEXT_EVENT_SECONDS = 5.0


async def stream_with_failover(
    routes: Sequence[LLMStreamRoute],
    *,
    system: str,
    user: str,
    max_tokens: int,
    on_failure: Callable[[LLMStreamRoute, LLMResponseFailed], None] | None = None,
    on_success: Callable[[LLMStreamRoute], None] | None = None,
    stream_factory: Callable[..., AsyncIterator[LLMStreamEvent]] | None = None,
) -> AsyncIterator[LLMStreamEvent]:
    """Stream from routes in order, failing over to the next route ONLY if
    the current route fails before emitting any non-empty TextDelta. Once
    any TextDelta has been yielded, a mid-stream failure terminates the
    stream instead of stitching two partial responses together."""
    if not routes:
        yield LLMResponseFailed(
            failure_class=LLMFailureClass.PROVIDER_INTERNAL,
            message="No healthy LLM stream route configured",
        )
        return

    factory = stream_factory or stream_openai_chat_completion
    last_failure: LLMResponseFailed | None = None

    clock = asyncio.get_running_loop().time
    deadline = clock() + _ALL_FIRST_TEXT_SECONDS
    for route in routes:
        if clock() >= deadline:
            break
        first_deadline = min(deadline, clock() + _FIRST_TEXT_SECONDS)
        emitted_text = False
        pending_started: LLMResponseStarted | None = None
        pending_usage: LLMUsage | None = None
        stream_iter = None
        try:
            stream_obj = factory(
                api_key=route.api_key,
                model=route.model,
                system=system,
                user=user,
                max_tokens=max_tokens,
                temperature=route.temperature,
                provider=route.provider,
            )
            stream_iter = stream_obj.__aiter__()
            while True:
                until = clock() + _NEXT_EVENT_SECONDS if emitted_text else first_deadline
                try:
                    if until <= clock():
                        raise TimeoutError
                    async with asyncio.timeout_at(until):
                        event = await anext(stream_iter)
                except TimeoutError:
                    event = LLMResponseFailed(LLMFailureClass.TIMEOUT, "Provider response deadline exceeded")
                except StopAsyncIteration:
                    event = LLMResponseFailed(LLMFailureClass.STREAM_INTERRUPTED, "Provider stream ended early")
                if isinstance(event, LLMResponseStarted):
                    pending_started = LLMResponseStarted(
                        request_id=event.request_id,
                        provider=event.provider or route.provider,
                        model=event.model or route.model,
                    )
                    continue
                if isinstance(event, LLMUsage):
                    if emitted_text:
                        yield event
                    else:
                        pending_usage = event
                    continue
                if isinstance(event, TextDelta):
                    if not event.text:
                        continue
                    if pending_started is not None:
                        yield pending_started
                        pending_started = None
                    emitted_text = True
                    yield event
                    continue
                if isinstance(event, LLMResponseCompleted):
                    if pending_started is not None:
                        yield pending_started
                        pending_started = None
                    if pending_usage is not None:
                        yield pending_usage
                        pending_usage = None
                    if on_success is not None:
                        on_success(route)
                    yield event
                    return
                if isinstance(event, LLMResponseFailed):
                    if on_failure is not None:
                        on_failure(route, event)
                    last_failure = event
                    if emitted_text:
                        if pending_usage is not None:
                            yield pending_usage
                        yield event
                        return
                    break
        except Exception as exc:  # noqa: BLE001 — never propagate into a live call
            failure = LLMResponseFailed(failure_class=LLMFailureClass.UNKNOWN, message=type(exc).__name__)
            if on_failure is not None:
                on_failure(route, failure)
            last_failure = failure
            if emitted_text:
                yield failure
                return
        finally:
            if stream_iter is not None:
                aclose = getattr(stream_iter, "aclose", None)
                if aclose is not None:
                    await aclose()

    yield last_failure or LLMResponseFailed(
        failure_class=LLMFailureClass.UNKNOWN,
        message="All LLM providers failed",
    )
