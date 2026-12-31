"""Small monotonic budgets for real-call speech recovery.

The HTTP client's timeouts are IO-stage timeouts, not a total latency
budget. These deadlines bound serial provider failover without racing
billable requests or swallowing task cancellation.
"""
from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")

# Batch synthesis/recognition can't guarantee the real-call 1–2 second
# target. These are failure ceilings; tune only against consenting calls.
SPEECH_TOTAL_BUDGET_SECONDS = 6.0
SPEECH_PRIMARY_BUDGET_SECONDS = 2.5

# Permanent billing/auth failures won't resolve in seconds; skip them
# immediately during cooldown instead of spamming dead API calls.
PERMANENT_FAILURE_COOLDOWN_SECONDS = 300.0
RATE_LIMIT_COOLDOWN_SECONDS = 30.0
SERVER_OUTAGE_COOLDOWN_SECONDS = 15.0


class SpeechDeadline:
    def __init__(self, *, total_seconds: float = SPEECH_TOTAL_BUDGET_SECONDS,
                 primary_seconds: float = SPEECH_PRIMARY_BUDGET_SECONDS) -> None:
        if total_seconds <= 0 or primary_seconds <= 0:
            raise ValueError("Speech deadlines must be positive")
        self._deadline = time.monotonic() + total_seconds
        self._primary_seconds = primary_seconds

    async def run(self, invoke: Callable[[], Awaitable[T]], *, has_alternate: bool) -> T:
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Speech recovery budget exhausted")
        timeout = min(remaining, self._primary_seconds) if has_alternate else remaining
        async with asyncio.timeout(timeout):
            return await invoke()


class SpeechCircuit:
    """Process-local cooldown for upstream outages. Invalid input stays call-local."""

    def __init__(self):
        self.failures = 0
        self.until = 0.0
        self.last_status_code: int | None = None
        self.last_category: str | None = None
        self.last_summary: str | None = None
        self.last_error_summary: str | None = None
        self.last_success_at: float | None = None
        self.last_failure_at: float | None = None

    def available(self) -> bool:
        return time.monotonic() >= self.until

    def cooldown_remaining(self) -> int:
        return max(0, int(self.until - time.monotonic()))

    def success(self):
        self.failures = 0
        self.until = 0.0
        self.last_status_code = None
        self.last_category = None
        self.last_summary = None
        self.last_error_summary = None
        self.last_success_at = time.time()

    def failure(self, exc: Exception):
        status = getattr(exc, "status_code", None)
        if status is None:
            status = getattr(getattr(exc, "response", None), "status_code", None)
        if isinstance(status, str) and status.isdigit():
            status = int(status)
        elif not isinstance(status, int):
            status = None
        self.last_status_code = status
        self.last_category = getattr(exc, "category", None)
        summary = getattr(exc, "summary", None)
        if summary is None:
            summary = f"HTTP {status}" if status is not None else type(exc).__name__
        self.last_summary = summary
        self.last_error_summary = summary
        self.last_failure_at = time.time()

        if status in (401, 402, 403):
            self.until = time.monotonic() + PERMANENT_FAILURE_COOLDOWN_SECONDS
            self.failures = 0
        elif status == 429:
            retry_after = getattr(exc, "retry_after_seconds", None)
            wait_s = float(retry_after) if isinstance(retry_after, int) and retry_after > 0 else RATE_LIMIT_COOLDOWN_SECONDS
            self.until = time.monotonic() + min(max(wait_s, 5.0), 120.0)
            self.failures = 0
        elif isinstance(exc, TimeoutError) or getattr(exc, "category", None) == "timeout" or (status and status >= 500):
            self.failures += 1
            if self.failures >= 3:
                self.until = time.monotonic() + SERVER_OUTAGE_COOLDOWN_SECONDS
                self.failures = 0

    def snapshot(self) -> dict[str, object]:
        available = self.available()
        return {
            "state": "closed" if available else "open",
            "available": available,
            "cooldown_seconds": self.cooldown_remaining(),
            "last_http_status": self.last_status_code,
            "last_category": self.last_category,
            "last_success_at": self.last_success_at,
            "last_failure_at": self.last_failure_at,
            "last_error_summary": self.last_error_summary,
        }
