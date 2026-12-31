"""Shared httpx.AsyncClient singleton for every OpenAI-facing call in this
package (llm_client.py's batch calls, streaming_llm.py's streamed calls) —
same connection-reuse fix P3.5 established (see llm_client.py's own
docstring for the measured-effect caveat), extracted into its own module
so llm_client.py and streaming_llm.py can both depend on it without either
depending on the other. Mirrors services/api/app/live_providers/
_shared_http.py's identical pattern for the Sarvam-facing clients.
"""

from __future__ import annotations

import asyncio
import weakref

import httpx

_DEFAULT_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=60.0)
_clients_by_loop: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient] = weakref.WeakKeyDictionary()
_fallback_client: httpx.AsyncClient | None = None


def _build_client(timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(connect=5.0, read=timeout, write=10.0, pool=5.0),
        limits=_DEFAULT_LIMITS,
    )


def get_shared_http_client(*, timeout: float = 15.0) -> httpx.AsyncClient:
    global _fallback_client
    loop: asyncio.AbstractEventLoop | None = None
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        pass

    if loop is None:
        if _fallback_client is None or _fallback_client.is_closed:
            _fallback_client = _build_client(timeout)
        return _fallback_client

    client = _clients_by_loop.get(loop)
    if client is None or client.is_closed:
        client = _build_client(timeout)
        _clients_by_loop[loop] = client
    return client


async def close_shared_http_client() -> None:
    """Close the pooled HTTP client for the active event loop (and fallback)."""
    global _fallback_client
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        client = _clients_by_loop.pop(loop, None)
        if client is not None and not client.is_closed:
            await client.aclose()
    if _fallback_client is not None and not _fallback_client.is_closed:
        await _fallback_client.aclose()
        _fallback_client = None
