"""Provider failure diagnostics, classification, and PCM conversion without exposing secrets."""
from __future__ import annotations

import io
import logging
import wave


def classify_http_status(status_code: int | None) -> tuple[str, bool, str]:
    """Return (category, retryable, safe_summary) for a provider HTTP status."""
    if status_code == 402:
        return "payment_required", False, "credits or billing required"
    if status_code in (401, 403):
        return "auth_failed", False, "API key or permission rejected"
    if status_code == 404:
        return "endpoint_or_model_missing", False, "model or endpoint unavailable"
    if status_code == 400:
        return "invalid_request", False, "invalid request parameters"
    if status_code == 429:
        return "rate_limited", True, "quota or rate limit exceeded"
    if status_code is not None and status_code >= 500:
        return "server_error", True, "provider server error"
    return "provider_error", True, "provider request failed"


class ProviderSpeechError(RuntimeError):
    """Structured, secret-safe error preserving HTTP status and retry classification."""

    def __init__(
        self,
        provider: str,
        *,
        status_code: int | None = None,
        category: str | None = None,
        retryable: bool | None = None,
        retry_after_seconds: int | None = None,
        summary: str | None = None,
    ) -> None:
        auto_cat, auto_retryable, auto_summary = classify_http_status(status_code)
        self.provider = provider
        self.status_code = status_code
        self.category = category or auto_cat
        self.retryable = auto_retryable if retryable is None else retryable
        self.retry_after_seconds = retry_after_seconds
        self.summary = summary or auto_summary
        status_part = f"HTTP {status_code}" if status_code is not None else self.category
        super().__init__(f"{provider}: {status_part} ({self.summary})")


class TTSAllRoutesFailedError(RuntimeError):
    """Raised when every configured TTS route failed or is cooling down."""

    def __init__(self, failures: list[ProviderSpeechError] | tuple[ProviderSpeechError, ...]) -> None:
        self.failures = tuple(failures)
        details = "; ".join(str(err) for err in self.failures) if self.failures else "no TTS provider configured"
        self.user_message = (
            "All configured speech synthesis routes failed. "
            f"{details}. "
            "Check provider credits/quotas or enable an approved fallback."
        )
        super().__init__(self.user_message)


def _parse_retry_after(exc: Exception) -> int | None:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        val = int(str(raw).strip())
        return max(1, min(val, 120))
    except ValueError:
        return None


def provider_error_from_exception(provider: str, exc: Exception) -> ProviderSpeechError:
    if isinstance(exc, ProviderSpeechError):
        return exc
    response = getattr(exc, "response", None)
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(response, "status_code", None)
    if isinstance(status, str) and status.isdigit():
        status = int(status)
    elif not isinstance(status, int):
        status = None
    if status is not None:
        return ProviderSpeechError(
            provider,
            status_code=status,
            retry_after_seconds=_parse_retry_after(exc),
        )
    if isinstance(exc, TimeoutError) or "Timeout" in type(exc).__name__:
        return ProviderSpeechError(
            provider,
            category="timeout",
            retryable=True,
            summary="request timed out",
        )
    if isinstance(exc, ValueError):
        return ProviderSpeechError(
            provider,
            category="invalid_audio",
            retryable=False,
            summary="invalid or empty audio response",
        )
    return ProviderSpeechError(
        provider,
        category="provider_error",
        retryable=True,
        summary=type(exc).__name__,
    )


def log_provider_failure(logger: logging.Logger, provider: str, exc: Exception) -> None:
    # Do not log bodies, headers, URLs, API keys, or customer text.
    err = provider_error_from_exception(provider, exc)
    logger.warning(
        "Speech provider=%s error=%s http_status=%s category=%s retryable=%s",
        provider,
        type(exc).__name__,
        err.status_code,
        err.category,
        err.retryable,
    )


def pcm_to_wav(pcm: bytes, *, sample_rate: int = 24000) -> bytes:
    """OpenAI PCM output is signed 16-bit little-endian mono at 24 kHz."""
    if not pcm or len(pcm) % 2 or sample_rate <= 0:
        raise ValueError("Invalid PCM speech response")
    output = io.BytesIO()
    with wave.open(output, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm)
    return output.getvalue()
