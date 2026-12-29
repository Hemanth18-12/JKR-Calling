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

    def available(self) -> bool:
        return time.monotonic() >= self.until

    def success(self):
        self.failures = 0
        self.until = 0.0

    def failure(self, exc: Exception):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status == 429:
            self.until = time.monotonic() + 30
        elif isinstance(exc, TimeoutError) or (status and status >= 500):
            self.failures += 1
            if self.failures >= 3:
                self.until = time.monotonic() + 15
                self.failures = 0
