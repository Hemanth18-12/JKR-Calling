"""Real Twilio client for the live real-call path: placing the outbound call
and validating that inbound webhook requests actually came from Twilio.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import re
from urllib.parse import urlsplit

import httpx


class NotConfiguredError(RuntimeError):
    """Raised when Twilio credentials are absent — see openai_llm.NotConfiguredError."""


class TwilioClient:
    def __init__(self, *, account_sid: str, auth_token: str, from_number: str):
        if not (account_sid and auth_token and from_number):
            raise NotConfiguredError("Twilio credentials are not fully configured")
        self._account_sid = account_sid
        self._auth_token = auth_token
        self._from_number = from_number

    async def create_call(self, *, to: str, webhook_url: str, status_callback_url: str, time_limit: int | None = None) -> str:
        async with httpx.AsyncClient(timeout=15.0, auth=(self._account_sid, self._auth_token)) as client:
            response = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{self._account_sid}/Calls.json",
                data={
                    "To": to,
                    "From": self._from_number,
                    "Url": webhook_url,
                    "Method": "POST",
                    "StatusCallback": status_callback_url,
                    "StatusCallbackMethod": "POST",
                    "StatusCallbackEvent": "completed",
                    "Timeout": "60",
                    **({"TimeLimit": str(min(time_limit, 14400))} if time_limit else {}),
                },
            )
        if response.is_error:
            try:
                err_data = response.json()
                code = err_data.get("code", response.status_code)
                msg = err_data.get("message", response.text)
                if code == 21205 or "localhost" in str(msg):
                    raise RuntimeError(
                        f"Twilio error {code}: Twilio cannot call 'localhost'. You must configure PUBLIC_WEBHOOK_BASE_URL in your .env with a public URL (e.g., using ngrok: 'ngrok http 8000') so Twilio can reach your webhook."
                    )
                raise RuntimeError(f"Twilio error {code}: {msg}")
            except (ValueError, KeyError):
                response.raise_for_status()
        return response.json()["sid"]

    async def update_call_twiml(self, *, call_sid: str, twiml: str, timeout: float = 4.0) -> None:
        """Replace an active call's TwiML (e.g. graceful audible apology on fatal TTS failure)."""
        if not call_sid or not call_sid.startswith("CA"):
            raise ValueError("Invalid Twilio CallSid")
        async with httpx.AsyncClient(timeout=timeout, auth=(self._account_sid, self._auth_token)) as client:
            response = await client.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{self._account_sid}/Calls/{call_sid}.json",
                data={"Twiml": twiml},
            )
        if response.is_error:
            try:
                err_data = response.json()
                code = err_data.get("code", response.status_code)
            except ValueError:
                code = response.status_code
            raise RuntimeError(f"Twilio call update error {code}")


def _recording_audio_url(*, account_sid: str, recording_url: str) -> str:
    """Only send Twilio credentials to the expected recording resource."""
    parsed = urlsplit(recording_url)
    host = parsed.hostname or ""
    trusted_host = host == "api.twilio.com" or re.fullmatch(
        r"api(?:\.[a-z0-9-]+){1,2}\.twilio\.com", host
    )
    expected_path = rf"/2010-04-01/Accounts/{re.escape(account_sid)}/Recordings/RE[0-9a-fA-F]{{32}}(?:\.wav)?"
    if (
        parsed.scheme != "https" or not trusted_host or parsed.port not in (None, 443)
        or parsed.username or parsed.password or parsed.query or parsed.fragment
        or not re.fullmatch(expected_path, parsed.path)
    ):
        raise ValueError("Unexpected Twilio recording URL")
    return recording_url if parsed.path.endswith(".wav") else f"{recording_url}.wav"


async def fetch_recording(*, account_sid: str, auth_token: str, recording_url: str) -> bytes:
    """Get a recording even when Twilio's action callback precedes media availability.

    A finite, shared deadline bounds all retries. Once Twilio's trusted API
    redirects to a signed media URL, HTTPX removes Basic auth on cross-origin
    redirects. Audio content is validated by the PCM preparation stage.
    """
    url = _recording_audio_url(account_sid=account_sid, recording_url=recording_url)
    retryable = {404, 409, 425, 429, 500, 502, 503, 504}
    delays = (0.25, 0.5, 1.0, 1.5, 2.0, 2.0)
    async with asyncio.timeout(10.0):
        async with httpx.AsyncClient(timeout=2.5, auth=(account_sid, auth_token), follow_redirects=True) as client:
            for attempt in range(len(delays) + 1):
                try:
                    response = await client.get(url)
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt == len(delays):
                        raise
                else:
                    if response.status_code not in retryable:
                        response.raise_for_status()
                        if response.content:
                            return response.content
                    elif attempt == len(delays):
                        response.raise_for_status()
                if attempt < len(delays):
                    await asyncio.sleep(delays[attempt])
    raise RuntimeError("Recording download returned no audio")


def validate_twilio_signature(*, auth_token: str, url: str, params: dict[str, str], signature: str) -> bool:
    """Twilio's documented request-validation algorithm: HMAC-SHA1 of the
    exact webhook URL with every POST param (sorted by key, key+value
    concatenated with no delimiter) appended, keyed by the auth token,
    base64-encoded, compared to the X-Twilio-Signature header. This is the
    only thing standing between this public, unauthenticated endpoint and
    anyone on the internet POSTing fake call turns to it."""
    data = url
    for key in sorted(params.keys()):
        data += key + params[key]
    computed = base64.b64encode(hmac.new(auth_token.encode("utf-8"), data.encode("utf-8"), hashlib.sha1).digest()).decode("utf-8")
    return hmac.compare_digest(computed, signature)
