"""Real Twilio client for the live real-call path: placing the outbound call
and validating that inbound webhook requests actually came from Twilio.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac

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

    async def create_call(self, *, to: str, webhook_url: str, status_callback_url: str) -> str:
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


async def fetch_recording(*, account_sid: str, auth_token: str, recording_url: str) -> bytes:
    """Downloads a completed <Record> recording's audio bytes — Twilio's
    recording resource requires the same Basic Auth as every other REST call,
    and the plain RecordingUrl Twilio posts back needs a format suffix
    appended to fetch actual audio rather than the resource's JSON metadata."""
    url = recording_url if recording_url.endswith(".wav") else f"{recording_url}.wav"
    # The Record callback can arrive before the audio resource is ready.
    async with httpx.AsyncClient(timeout=5.0, auth=(account_sid, auth_token), follow_redirects=True) as client:
        for attempt in range(3):
            try:
                response = await client.get(url)
            except (httpx.TimeoutException, httpx.TransportError):
                if attempt == 2:
                    raise
            else:
                if response.status_code not in {404, 409, 425, 429, 500, 502, 503, 504} or attempt == 2:
                    response.raise_for_status()
                    return response.content
            await asyncio.sleep(0.2 * (attempt + 1))
    raise RuntimeError("Recording download failed")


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
