"""Inworld AI bidirectional WebSocket streaming TTS client.

Official contract:
- URL: wss://api.inworld.ai/tts/v1/voice:streamBidirectional
- Auth: Authorization: Basic <BASE64_STANDARD_API_KEY>
- Multi-context protocol identified by contextId
- Models: inworld-tts-2-flash (default) / inworld-tts-2
- Output: raw headerless MULAW at 8000 Hz for Twilio Media Streams.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from collections.abc import AsyncIterator

import websockets
from websockets.asyncio.client import ClientConnection

from app.live_providers._speech_common import basic_auth_header, clean_text_for_tts
from app.live_providers.streaming_tts import (
    StreamingTTSConfig,
    TTSAudioChunk,
    TTSCallContext,
    TTSCapabilities,
    TTSFailureClass,
    TTSFirstAudio,
    TTSGenerationCompleted,
    TTSStreamCancelled,
    TTSStreamEvent,
    TTSStreamFailed,
)

logger = logging.getLogger(__name__)

INWORLD_TTS_WS_URL = "wss://api.inworld.ai/tts/v1/voice:streamBidirectional"
DEFAULT_INWORLD_TTS_MODEL = "inworld-tts-2-flash"
DEFAULT_INWORLD_TTS_VOICE = "Riya"

CAPABILITIES = TTSCapabilities(
    supports_streaming_input=True,
    supports_streaming_audio=True,
    supports_flush=True,
    supports_completion_event=True,
    supports_live_reconfiguration=False,
    supports_pronunciation_dictionary=False,
    supports_direct_mulaw_8k=True,
    supports_cancel=True,
)

_ERROR_CODE_PREFIX = re.compile(r"^(\d{3}):\s*")


class NotConfiguredError(RuntimeError):
    """Raised when INWORLD_API_KEY is absent."""


class InworldStreamingTTSError(RuntimeError):
    """Raised for a send/receive attempted before connect(), or after close()."""


def _coerce_status_code(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _classify_error(message: str, *, status_code: object = None) -> TTSFailureClass:
    parsed_code = _coerce_status_code(status_code)
    if parsed_code is None:
        match = _ERROR_CODE_PREFIX.match(message)
        parsed_code = int(match.group(1)) if match else None
    if parsed_code in (401, 403):
        return TTSFailureClass.AUTH_ERROR
    if parsed_code == 402:
        return TTSFailureClass.PAYMENT_REQUIRED
    if parsed_code == 429:
        return TTSFailureClass.RATE_LIMIT
    if parsed_code is not None and parsed_code >= 500:
        return TTSFailureClass.PROVIDER_INTERNAL
    if parsed_code is not None and parsed_code >= 400:
        return TTSFailureClass.INVALID_REQUEST
    lower = message.lower()
    if "timeout" in lower or "timed out" in lower:
        return TTSFailureClass.TIMEOUT
    if "auth" in lower or "unauthorized" in lower or "forbidden" in lower:
        return TTSFailureClass.AUTH_ERROR
    if "payment required" in lower or "insufficient credit" in lower or "quota" in lower or "billing" in lower:
        return TTSFailureClass.PAYMENT_REQUIRED
    if "rate limit" in lower:
        return TTSFailureClass.RATE_LIMIT
    return TTSFailureClass.UNKNOWN


class InworldStreamingTTS:
    """Persistent WebSocket streaming TTS provider for Inworld AI."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        ws_url: str = INWORLD_TTS_WS_URL,
        model: str = DEFAULT_INWORLD_TTS_MODEL,
        default_voice_id: str = DEFAULT_INWORLD_TTS_VOICE,
    ) -> None:
        key = (api_key or os.getenv("INWORLD_API_KEY", "")).strip()
        if not key:
            raise NotConfiguredError("INWORLD_API_KEY is not set")
        self._api_key = key
        self._ws_url = ws_url
        self._model = model or DEFAULT_INWORLD_TTS_MODEL
        self._default_voice_id = default_voice_id or DEFAULT_INWORLD_TTS_VOICE
        self._ws: ClientConnection | None = None
        self._closed = False
        self._config: StreamingTTSConfig | None = None
        self._active_response_id: str | None = None
        self._created_contexts: set[str] = set()
        self._audio_chunk_index_by_response: dict[str, int] = {}
        self._first_audio_seen: set[str] = set()
        self._cancelled_response_ids: set[str] = set()

    @property
    def capabilities(self) -> TTSCapabilities:
        return CAPABILITIES

    async def connect(self, *, config: StreamingTTSConfig, context: TTSCallContext) -> None:
        self._config = config
        if config.model and config.model.startswith("inworld-"):
            self._model = config.model
        self._ws = await websockets.connect(
            self._ws_url,
            additional_headers={"Authorization": basic_auth_header(self._api_key)},
            open_timeout=10.0,
        )
        logger.info(
            "Connected Inworld streaming TTS WebSocket (model=%s, lang=%s)",
            self._model,
            config.target_language_code,
        )

    def _get_voice_id(self) -> str:
        if self._config and self._config.voice_id:
            return self._config.voice_id
        return os.getenv("INWORLD_TTS_VOICE_ID") or self._default_voice_id

    def _get_language(self) -> str:
        return self._config.target_language_code if self._config else "en-IN"

    async def _ensure_context(self, response_id: str) -> None:
        if self._ws is None or response_id in self._created_contexts:
            return
        audio_config: dict[str, object] = {
            "audioEncoding": "MULAW",
            "sampleRateHertz": 8000,
        }
        if self._config and self._config.pace != 1.0:
            audio_config["speakingRate"] = max(0.5, min(1.5, self._config.pace))
        await self._ws.send(
            json.dumps(
                {
                    "contextId": response_id,
                    "create": {
                        "voiceId": self._get_voice_id(),
                        "language": self._get_language().split("-")[0].lower(),
                        "modelId": self._model,
                        "audioConfig": audio_config,
                    },
                }
            )
        )
        self._created_contexts.add(response_id)

    async def send_text(self, *, text: str, response_id: str, chunk_index: int) -> None:
        if self._ws is None:
            raise InworldStreamingTTSError("send_text() called before connect()")
        if response_id in self._cancelled_response_ids:
            return
        spoken = clean_text_for_tts(text, self._get_language())
        if not spoken.strip():
            return
        await self._ensure_context(response_id)
        self._active_response_id = response_id
        self._audio_chunk_index_by_response.setdefault(response_id, 0)
        await self._ws.send(
            json.dumps(
                {
                    "contextId": response_id,
                    "send_text": {"text": spoken},
                }
            )
        )

    async def flush(self, *, response_id: str) -> None:
        if self._ws is None:
            raise InworldStreamingTTSError("flush() called before connect()")
        if response_id not in self._created_contexts:
            return
        self._active_response_id = response_id
        await self._ws.send(
            json.dumps(
                {
                    "contextId": response_id,
                    "flush_context": {},
                }
            )
        )

    async def cancel(self, response_id: str) -> None:
        self._cancelled_response_ids.add(response_id)
        if self._ws is not None and response_id in self._created_contexts:
            try:
                await self._ws.send(
                    json.dumps(
                        {
                            "contextId": response_id,
                            "cancel_context": {},
                        }
                    )
                )
            except Exception:
                pass

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._ws is None:
            return
        try:
            await self._ws.close()
        except Exception:
            pass

    async def events(self) -> AsyncIterator[TTSStreamEvent]:
        if self._ws is None:
            raise InworldStreamingTTSError("events() called before connect()")
        async for raw_message in self._ws:
            try:
                msg = json.loads(raw_message)
            except (TypeError, ValueError):
                continue
            for event in self._parse_event(msg):
                yield event
                if isinstance(event, TTSGenerationCompleted) and event.response_id in self._created_contexts:
                    self._created_contexts.discard(event.response_id)
                    if "flushCompleted" in (msg.get("result") or msg):
                        await self._ws.send(json.dumps({"contextId": event.response_id, "close_context": {}}))

    def _parse_event(self, msg: dict) -> list[TTSStreamEvent]:
        result = msg.get("result") if isinstance(msg.get("result"), dict) else msg
        response_id = msg.get("contextId") or result.get("contextId") or self._active_response_id

        error = msg.get("error") or (result.get("error") if isinstance(result, dict) else None)
        if error:
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("error") or "unknown Inworld error")
                status_code = error.get("code") or error.get("status_code") or error.get("httpStatus")
            else:
                message = str(error)
                status_code = msg.get("code") or msg.get("status_code")
            return [
                TTSStreamFailed(
                    response_id=response_id,
                    failure_class=_classify_error(message, status_code=status_code),
                    message=message,
                )
            ]

        if not isinstance(result, dict):
            return []

        status = result.get("status")
        if isinstance(status, dict) and status.get("code") not in (None, 0, "0", "OK"):
            message = str(status.get("message", "Inworld context failed"))
            return [TTSStreamFailed(
                response_id=response_id, failure_class=_classify_error(message, status_code=status.get("code")),
                message=message,
            )]
        # Inworld may send an empty protobuf object as the completion signal.
        if status == "CONTEXT_CLOSED" or result.get("contextClosed") not in (None, False):
            if response_id is None:
                return []
            if response_id in self._cancelled_response_ids:
                return [TTSStreamCancelled(response_id=response_id)]
            return [TTSGenerationCompleted(response_id=response_id)]

        events: list[TTSStreamEvent] = []
        audio_chunk = result.get("audioChunk") if isinstance(result.get("audioChunk"), dict) else result
        audio_b64 = audio_chunk.get("audioContent") if isinstance(audio_chunk, dict) else None
        if isinstance(audio_b64, str) and audio_b64 and response_id is not None:
            if response_id not in self._cancelled_response_ids:
                decoded = base64.b64decode(audio_b64)
                if decoded:
                    idx = self._audio_chunk_index_by_response.get(response_id, 0)
                    self._audio_chunk_index_by_response[response_id] = idx + 1
                    if response_id not in self._first_audio_seen:
                        self._first_audio_seen.add(response_id)
                        events.append(TTSFirstAudio(response_id=response_id))
                    events.append(
                        TTSAudioChunk(
                            response_id=response_id,
                            audio_chunk_index=idx,
                            data=decoded,
                            content_type="audio/basic",
                            codec="mulaw",
                            sample_rate=8000,
                        )
                    )

        if result.get("flushCompleted") not in (None, False) or status == "FLUSH_COMPLETED":
            if response_id is not None:
                if response_id in self._cancelled_response_ids:
                    events.append(TTSStreamCancelled(response_id=response_id))
                else:
                    events.append(TTSGenerationCompleted(response_id=response_id))

        return events
