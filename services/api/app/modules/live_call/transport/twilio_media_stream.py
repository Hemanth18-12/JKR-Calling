"""The FastAPI WebSocket endpoint Twilio's `<Connect><Stream>` connects to,
plus TwiML generation for TWILIO_VOICE_TRANSPORT=media_stream and the task
orchestration around one call's RealtimeMediaSession.

Task architecture per session (spec §17) — the receive loop never does AI
work inline (spec §16: it only decodes audio and enqueues it), all
STT/engine/TTS work happens in the processing loop, and outbound audio is
written to the socket by a single serialized send loop (spec §24, so
nothing interleaves/duplicates on the wire). All three, plus a watchdog,
are registered on the session so `session.close()` is the one place that
cancels everything regardless of which path triggered the close (spec
§34/§35/§37).

Ending the call: there is no TwiML round-trip once `<Connect><Stream>` is
active, so unlike <Record> mode there is no `<Hangup/>` to return. Closing
the WebSocket from our side is what ends the call — the TwiML response
that started the stream has nothing after `<Connect>`, so once that verb's
connection ends, Twilio's own TwiML execution naturally falls off the end
of the `<Response>` and hangs up. This is standard `<Connect><Stream>`
behavior, not a JKR-specific mechanism.
"""

from __future__ import annotations

import asyncio
import base64
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from jkr_db.models.calls import CallSession
from jkr_db.session import workspace_scoped_session
from jkr_messaging import get_redis
from sqlalchemy import select

from app.config import Settings, get_settings
from app.modules.live_call.transport.audio_codec import (
    TWILIO_SAMPLE_RATE,
    decode_twilio_media_payload,
    encode_twilio_media_payload,
)
from app.modules.live_call.transport.base import (
    AudioFrame,
    MediaSessionStatus,
    OutboundAudioChunk,
    PlaybackState,
)
from app.modules.live_call.transport.coordinator import begin_response_feed
from app.modules.live_call.transport.events import log_event
from app.modules.live_call.transport.identity import ResponseIdentity
from app.modules.live_call.transport.media_tokens import (
    InvalidMediaTokenError,
    verify_media_session_token,
)
from app.modules.live_call.transport.replay_metrics import metrics as replay_metrics
from app.modules.live_call.transport.schemas import (
    TwilioMarkEvent,
    TwilioMediaEvent,
    TwilioStartEvent,
    TwilioStopEvent,
    build_outbound_clear_message,
    build_outbound_mark_message,
    build_outbound_media_message,
    parse_twilio_event,
)
from app.modules.live_call.transport.session import DEFAULT_INITIAL_CONNECT_TIMEOUT_SECONDS, RealtimeMediaSession, registry
from app.modules.live_call.transport.transitional_bridge import (
    TurnBuffer,
    process_transitional_turn,
    speak_turn_reply,
)

router = APIRouter()

# 4000-4999 is the range RFC 6455 reserves for application use — distinct
# from any code Twilio itself would ever send us.
WS_CLOSE_INVALID_TOKEN = 4401
WS_CLOSE_CALL_NOT_FOUND = 4404
WS_CLOSE_CALL_ALREADY_ENDED = 4409

_TERMINAL_CALL_STATUSES = {"completed", "failed", "no_answer", "busy", "abandoned"}

FRAME_WAIT_TIMEOUT_SECONDS = 1.0  # how often the processing loop wakes up to re-check grace/watchdog state even with no new audio
GRACE_SECONDS = 4.0  # mirrors service.py's closing-grace window for <Record> mode
GRACE_SAFETY_MARGIN_SECONDS = 1.5  # never finalize if media arrived more recently than this — see the grace loop's own comment
STREAMING_TTS_CONNECT_TIMEOUT_SECONDS = 3.0
MARK_ACK_TIMEOUT_SECONDS = 10.0  # generous upper bound on how long a closing statement's audio could take to actually finish playing


def build_media_stream_twiml(ws_url: str) -> str:
    from app.modules.live_call.service import (
        _escape_xml,  # reuse the exact same XML-escaping <Record> mode's TwiML already uses
    )

    return f'<?xml version="1.0" encoding="UTF-8"?><Response><Connect><Stream url="{_escape_xml(ws_url)}"/></Connect></Response>'


async def _load_redis_state(redis: Any, redis_state_token: str) -> dict | None:
    import json

    from app.modules.live_call.service import _redis_key

    raw = await redis.get(_redis_key(redis_state_token))
    return json.loads(raw) if raw is not None else None


async def _save_redis_state(redis: Any, redis_state_token: str, state: dict) -> None:
    import json

    from app.modules.live_call.service import REDIS_TTL_SECONDS, _redis_key

    await redis.set(_redis_key(redis_state_token), json.dumps(state), xx=True, ex=REDIS_TTL_SECONDS)


async def _send_pcm_reply(
    session: RealtimeMediaSession, *, pcm16_bytes: bytes, sample_rate: int,
    identity: ResponseIdentity | None = None, playback_epoch: int = 0,
) -> str:
    """Splits one synthesized reply into a single OutboundAudioChunk (batch
    TTS doesn't chunk mid-sentence — see tts_bridge.py for the streaming-TTS
    equivalent) and enqueues it with a known mark_name, so the send loop
    can report when Twilio has actually finished playing it (spec §26 —
    never assume "enqueued" means "the customer heard it"). Returns the
    mark_name so a caller can await session.wait_for_mark_ack(...) instead
    of starting a fixed closing-grace timer immediately.

    P9 — `identity`/`playback_epoch` are None/0 by default (the legacy-path
    exception, spec §161: a pure TTS_MODE=batch call with no coordinator has
    nothing to attach) but ARE passed by callers that DO have a coordinator
    response to attach (the coordinator-routed greeting, and speak_turn_
    reply()'s own batch-fallback branch) — see docs/REPLAY_PROTECTION_
    ARCHITECTURE.md."""
    response_sequence_id = session.start_new_response_sequence()
    mark_name = session.next_mark_name()
    chunk = OutboundAudioChunk(
        response_sequence_id=response_sequence_id, chunk_index=session.next_chunk_index(),
        data=pcm16_bytes, sample_rate=sample_rate, mark_name=mark_name,
        identity=identity, playback_epoch=playback_epoch,
    )
    await session.enqueue_outbound_audio(chunk)
    return mark_name


async def _receive_loop(websocket: WebSocket, session: RealtimeMediaSession, streaming_started: asyncio.Event, settings: Settings) -> None:
    """Never does STT/LLM/TTS work — only decodes and hands off (spec §16).
    Raises WebSocketDisconnect on client disconnect, which the caller
    treats as an unexpected-close signal."""
    last_chunk = None
    while True:
        raw = await websocket.receive_json()
        session.touch_twilio_event()
        parsed = parse_twilio_event(raw)

        if isinstance(parsed, TwilioStartEvent):
            fmt = parsed.start.mediaFormat
            if (streaming_started.is_set() or parsed.start.callSid != session.twilio_call_sid
                    or parsed.start.streamSid != parsed.streamSid
                    or (fmt.encoding, fmt.sampleRate, fmt.channels) != ("audio/x-mulaw", 8000, 1)):
                raise ValueError("Unexpected Twilio stream identity or format")
            session.handle_twilio_start(
                stream_sid=parsed.start.streamSid,
                media_format={
                    "encoding": parsed.start.mediaFormat.encoding,
                    "sample_rate": parsed.start.mediaFormat.sampleRate,
                    "channels": parsed.start.mediaFormat.channels,
                },
            )
            streaming_started.set()
        elif isinstance(parsed, TwilioMediaEvent):
            if parsed.streamSid != session.twilio_stream_sid or parsed.media.track != "inbound":
                continue
            # sequenceNumber also counts marks. Only media.chunk tracks audio.
            if parsed.media.chunk.isdigit():
                chunk = int(parsed.media.chunk)
                if last_chunk is not None and chunk <= last_chunk:
                    continue
                if last_chunk is not None and chunk > last_chunk + 1:
                    log_event("media_gap", call_session_id=session.call_session_id, missing_frames=chunk - last_chunk - 1)
                last_chunk = chunk
            pcm16 = decode_twilio_media_payload(parsed.media.payload)
            frame = AudioFrame(
                data=pcm16, codec="pcm16", sample_rate=TWILIO_SAMPLE_RATE,  # fixed by Twilio's own contract — see audio_codec.py
                channels=1, timestamp_ms=int(parsed.media.timestamp) if parsed.media.timestamp.isdigit() else None,
                sequence_number=int(parsed.sequenceNumber) if parsed.sequenceNumber.isdigit() else None,
            )
            session.enqueue_inbound_audio(frame)
            if settings.voice_media_debug:
                log_event(
                    "media_frame_received", call_session_id=session.call_session_id, debug_only=True,
                    chunk=parsed.media.chunk, timestamp=parsed.media.timestamp,
                )
        elif isinstance(parsed, TwilioMarkEvent):
            session.record_mark_acknowledged(parsed.mark.name)
        elif isinstance(parsed, TwilioStopEvent):
            log_event("media_stream_stopping", call_session_id=session.call_session_id, reason="twilio_stop_event")
            return
        # `connected` and `dtmf` events: nothing to do in P2 beyond the
        # touch_twilio_event() already recorded above; dtmf handling is a
        # documented future extension, not needed for the current flow.


async def _connect_streaming_tts(
    session: RealtimeMediaSession, *, language_code: str, tts_speaker: str | None, tts_pace: float, settings: Settings,
) -> None:
    """P6 spec §15 — connect/prewarm as early as safely practical (right
    after Media Streams itself starts, before the greeting is even
    synthesized) so the first REAL turn's SpeakableChunk never pays
    WebSocket handshake latency. Any failure here just leaves
    session.tts_streaming_session as None. The reply bridge enforces
    TTS_STREAM_FAILURE_POLICY before any batch request.

    P7 — also creates the call's RealtimePipelineCoordinator, always
    alongside TTSStreamingSession, never on its own (spec §92-94: every
    streaming response goes through the coordinator, so a call without a
    live TTS connection has nothing for the coordinator to orchestrate)."""
    from app.live_providers._speech_common import ordered_tts_providers, select_tts_provider, tts_key_present
    from app.live_providers.streaming_tts import StreamingTTSConfig, TTSCallContext
    from app.live_providers.tts_recovery import get_tts_circuit, record_tts_failure
    from app.modules.live_call.transport.coordinator import RealtimePipelineCoordinator
    from app.modules.live_call.transport.tts_bridge import TTSStreamingSession

    candidates = [
        name
        for name in ordered_tts_providers(settings)
        if name in ("sarvam", "cartesia", "inworld")
        and tts_key_present(settings, name)
        and get_tts_circuit(f"{name}_tts").available()
    ]
    # Never retry a provider still cooling down, even if all streaming routes failed.
    primary = select_tts_provider(settings)
    connect_deadline = time.monotonic() + STREAMING_TTS_CONNECT_TIMEOUT_SECONDS
    for chosen in candidates:
        remaining = connect_deadline - time.monotonic()
        if remaining <= 0:
            break
        t0 = time.perf_counter()
        tts_session = None
        route_label = chosen
        model = ""
        try:
            if chosen == "cartesia":
                from app.live_providers.cartesia_streaming_tts import CartesiaStreamingTTS

                api_key = settings.cartesia_api_key
                model = getattr(settings, "cartesia_model", "sonic-3.6")
                provider = CartesiaStreamingTTS(api_key=api_key, model=model)
                provider_factory = lambda k=api_key, m=model: CartesiaStreamingTTS(api_key=k, model=m)
                route_label = f"cartesia {model}"
                cfg_model = model
                voice_id = (tts_speaker if primary == chosen else None) or getattr(settings, "cartesia_voice_id", None)
            elif chosen == "inworld":
                from app.live_providers.inworld_streaming_tts import InworldStreamingTTS

                api_key = settings.inworld_api_key
                model = getattr(settings, "inworld_tts_model", "inworld-tts-2-flash")
                default_voice = getattr(settings, "inworld_tts_voice_id", "Riya")
                provider = InworldStreamingTTS(api_key=api_key, model=model, default_voice_id=default_voice)
                provider_factory = lambda k=api_key, m=model, v=default_voice: InworldStreamingTTS(
                    api_key=k, model=m, default_voice_id=v
                )
                route_label = f"inworld {model}"
                cfg_model = model
                voice_id = default_voice
            else:
                from app.live_providers.sarvam_streaming_tts import SarvamStreamingTTS

                api_key = settings.sarvam_tts_api_key or settings.sarvam_api_key
                model = getattr(settings, "sarvam_tts_model", "bulbul:v3")
                provider = SarvamStreamingTTS(api_key=api_key)
                provider_factory = lambda k=api_key: SarvamStreamingTTS(api_key=k)  # P7 §82 — fresh instance per reconnect attempt
                route_label = f"sarvam {model}"
                cfg_model = model
                voice_id = tts_speaker if primary == chosen else None

            tts_session = TTSStreamingSession(
                provider=provider, media_session=session,
                provider_factory=provider_factory,
            )
            await asyncio.wait_for(tts_session.start(
                config=StreamingTTSConfig(
                    model=cfg_model, target_language_code=language_code, voice_id=voice_id, pace=tts_pace
                ),
                context=TTSCallContext(call_session_id=str(session.call_session_id), workspace_id=str(session.workspace_id)),
            ), timeout=remaining)
        except Exception as exc:  # noqa: BLE001 — see docstring; never raised past this boundary
            tts_name = f"{chosen}_tts"
            err = record_tts_failure(tts_name, exc)
            session.record_timing("tts_connect_failed", (time.perf_counter() - t0) * 1000)
            log_event(
                "tts_stream_connect_failed", call_session_id=session.call_session_id,
                error_type=type(exc).__name__, provider=tts_name,
                http_status=err.status_code, category=err.category,
            )
            if tts_session is not None:
                try:
                    await asyncio.wait_for(tts_session.close(), timeout=1.0)
                except Exception:
                    pass
            continue
        log_event(
            "tts_stream_connected", call_session_id=session.call_session_id,
            connect_ms=int((time.perf_counter() - t0) * 1000),
        )
        session.voice_routes["streaming_voice"] = route_label
        session.record_timing("tts_connect", (time.perf_counter() - t0) * 1000)
        session.tts_streaming_session = tts_session
        coordinator = RealtimePipelineCoordinator(call_session_id=session.call_session_id, media_session=session)
        coordinator.attach_tts_session(tts_session)
        session.pipeline_coordinator = coordinator
        return


async def _processing_loop(
    session: RealtimeMediaSession, streaming_started: asyncio.Event, *, workspace_id: uuid.UUID,
    call_session_id: uuid.UUID, agent_id: uuid.UUID | None, redis_state: dict, settings: Settings, redis: Any, redis_state_token: str,
) -> None:
    """The only loop allowed to do STT/engine/TTS work. Sends the greeting
    once streaming starts, then hands off to either the batch turn-buffer
    loop (process_transitional_turn) or, when settings.effective_stt_mode
    == "streaming", the persistent Sarvam streaming STT loop
    (streaming_bridge.run_streaming_turn_loop) — see transitional_bridge.py
    and streaming_bridge.py's own docstrings for why each exists."""
    from app.modules.live_call.service import (
        FALLBACK_LANGUAGE,
        _persist_turn,
    )

    await asyncio.wait_for(streaming_started.wait(), timeout=DEFAULT_INITIAL_CONNECT_TIMEOUT_SECONDS)

    language_code = redis_state.get("language_code", FALLBACK_LANGUAGE)
    tts_speaker = redis_state.get("tts_speaker")
    tts_pace = redis_state.get("tts_pace", 1.0)

    session.greeting_ready = asyncio.Event()
    listener = None
    if settings.effective_stt_mode == "streaming":
        from app.modules.live_call.transport.streaming_bridge import run_streaming_turn_loop

        listener = asyncio.create_task(run_streaming_turn_loop(
            session, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
            redis_state=redis_state, settings=settings, redis=redis, redis_state_token=redis_state_token,
            language_code=language_code, tts_speaker=tts_speaker,
        ))
        session.register_task(listener)

    warmup = None
    if settings.effective_tts_mode == "streaming":
        warmup = asyncio.create_task(_connect_streaming_tts(
            session, language_code=language_code, tts_speaker=tts_speaker, tts_pace=tts_pace, settings=settings,
        ))
        session.register_task(warmup)

    greeting = redis_state["recent_turns"][-1]["text"] if redis_state.get("recent_turns") else ""
    if redis_state.get("greeting_prepare_ms") is not None:
        session.record_timing("greeting_prepare", redis_state["greeting_prepare_ms"])
    if redis_state.get("answered_webhook_at"):
        elapsed = (datetime.now(UTC) - datetime.fromisoformat(redis_state["answered_webhook_at"])).total_seconds()
        if elapsed >= 0:
            session.answer_at = time.monotonic() - elapsed
            session.record_timing("answer_to_stream", elapsed * 1000)

    cached = None
    key = redis_state.get("greeting_cache_key")
    if greeting and key:
        from .audio_codec import wav_bytes_to_pcm16

        try:
            async with asyncio.timeout(0.3):
                data = await redis.get(key)
                while not data and await redis.get(key + ":loading"):
                    await asyncio.sleep(0.025)
                    data = await redis.get(key)
                if data:
                    pcm, rate, channels = wav_bytes_to_pcm16(base64.b64decode(data, validate=True))
                    if pcm and rate > 0 and channels == 1:
                        cached = (pcm, rate)
        except Exception as exc:
            log_event("greeting_cache_unavailable", call_session_id=call_session_id, error_type=type(exc).__name__)
    if not greeting:
        session.greeting_started_at = None

    async with workspace_scoped_session(workspace_id) as db:
        result = await db.execute(select(CallSession).where(CallSession.id == call_session_id).with_for_update())
        call_session = result.scalar_one_or_none()
        if call_session is None or call_session.status in {"completed", "failed", "no_answer", "busy", "abandoned", "canceled"}:
            session.close()
            return
        # Serialize reconnects across replicas. Never replay an existing introduction.
        from jkr_db.models.calls import CallTurn
        if await db.scalar(select(CallTurn.id).where(CallTurn.call_session_id == call_session_id).limit(1)):
            session.close()
            return
        call_session.status = "in_progress"
        call_session.answered_at = call_session.answered_at or datetime.now(UTC)
        if greeting:
            await _persist_turn(db, workspace_id=workspace_id, call_session_id=call_session_id,
                                state=redis_state, speaker="agent", text=greeting)
    if cached:
        session.voice_routes["greeting"] = "cached"
        session.cached_greeting_mark = await _send_pcm_reply(session, pcm16_bytes=cached[0], sample_rate=cached[1])
    await _save_redis_state(redis, redis_state_token, redis_state)

    if warmup:
        await warmup
    if greeting and not cached:
        feed = await begin_response_feed(session.pipeline_coordinator, turn_id="greeting")
        if settings.effective_barge_in_enabled and feed.handle:
            session.greeting_ready.set()
        spoken = await speak_turn_reply(
            reply_text=greeting, session=session, language_code=language_code, settings=settings,
            speaker=tts_speaker, pace=tts_pace, response_handle=feed.handle, callback_fired=feed.callback_fired(),
        )
        if spoken.fatal_failure:
            from app.modules.live_call.service import announce_call_failure_and_hangup
            log_event("media_stream_failed", call_session_id=call_session_id, reason="greeting_tts_failed")
            await announce_call_failure_and_hangup(
                settings=settings, call_sid=session.twilio_call_sid, language_code=language_code,
            )
            session.close(failed=True)
            return
    session.greeting_ready.set()
    if listener:
        fell_back_to_batch = await listener
        if not fell_back_to_batch:
            return
        # settings.stt_stream_failure_policy == "batch_next_turn" and the
        # streaming connection exhausted its reconnect attempts — the
        # session is still open (not closed/failed), so continue the call
        # on the proven batch path rather than dropping the customer.
        session.voice_routes["stt_fallback"] = "batch"
        log_event("media_stream_stt_fallback_to_batch", call_session_id=call_session_id)

    await _run_batch_turn_loop(
        session, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
        redis_state=redis_state, settings=settings, redis=redis, redis_state_token=redis_state_token,
        language_code=language_code, tts_speaker=tts_speaker,
    )


async def _run_batch_turn_loop(
    session: RealtimeMediaSession, *, workspace_id: uuid.UUID, call_session_id: uuid.UUID, agent_id: uuid.UUID | None,
    redis_state: dict, settings: Settings, redis: Any, redis_state_token: str, language_code: str, tts_speaker: str | None,
) -> None:
    """The trailing-silence turn-buffer loop against transitional_bridge.py
    — extracted verbatim from _processing_loop (pure code motion, no
    behavior change) so both the STT_MODE=batch path and the
    STT_MODE=streaming "batch_next_turn" fallback path can reach it."""
    from app.modules.live_call.service import _finalize_call, _reopen_conversation_state

    turn_buffer = TurnBuffer(trailing_silence_seconds=settings.batch_turn_silence_seconds)
    if settings.voice_short_turns_enabled:
        turn_buffer.min_speech_ms = 120
        turn_buffer.silence_rms_threshold = 80
        turn_buffer.trailing_silence_seconds = min(turn_buffer.trailing_silence_seconds, 0.7)
    in_grace_period = False
    grace_deadline = 0.0

    while not session.is_closed:
        language_code = redis_state.get("language_code", language_code)
        try:
            frame = await asyncio.wait_for(session.dequeue_inbound_audio(), timeout=FRAME_WAIT_TIMEOUT_SECONDS)
        except TimeoutError:
            frame = None
        if frame is not None:
            turn_buffer.add_frame(frame)

        if in_grace_period:
            if turn_buffer.is_turn_complete():
                session.reply_started_at = time.monotonic()
                feed = await begin_response_feed(session.pipeline_coordinator, turn_id=f"turn_{uuid.uuid4().hex[:8]}")
                async with workspace_scoped_session(workspace_id) as db:
                    session_result = await db.execute(select(CallSession).where(CallSession.id == call_session_id))
                    call_session = session_result.scalar_one_or_none()
                    if call_session is not None and call_session.state:
                        call_session.state = _reopen_conversation_state(dict(call_session.state))
                    turn_result = await process_transitional_turn(
                        db, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
                        wav_bytes=turn_buffer.build_wav(), redis_state=redis_state, settings=settings, language_code=language_code,
                        on_speakable_chunk=feed.on_chunk, cancellation_token=feed.cancellation_token,
                    )
                await _save_redis_state(redis, redis_state_token, redis_state)
                turn_buffer.reset()
                spoken = await speak_turn_reply(
                    reply_text=turn_result.reply_text, session=session, language_code=redis_state.get("language_code", language_code), settings=settings,
                    speaker=tts_speaker, pace=redis_state.get("tts_pace", 1.0), response_handle=feed.handle, callback_fired=feed.callback_fired(),
                )
                mark_name = spoken.mark_name
                if turn_result.force_close:
                    # customer engaged again, but this turn also closed — recurse into grace again, once THIS reply's audio actually finished
                    grace_deadline = await _grace_deadline_after_playback(session, mark_name)
                else:
                    in_grace_period = False  # genuine resume — back to normal conversation
            elif time.monotonic() >= grace_deadline:
                # Twilio sends silence continuously. Only speech can extend grace.
                if turn_buffer.has_speech() and not turn_buffer.is_over_max_duration():
                    # Media arrived very recently — never hang up while the
                    # customer might still be mid-speech (spec §93/§72).
                    grace_deadline = time.monotonic() + GRACE_SAFETY_MARGIN_SECONDS
                else:
                    async with workspace_scoped_session(workspace_id) as db:
                        end_reason = redis_state.get("pending_end_reason", "completed")
                        await _finalize_call(
                            db, workspace_id=workspace_id, call_session_id=call_session_id,
                            call_status="failed" if end_reason == "audio_input_failed" else "completed",
                            end_reason=end_reason, had_exchange=True, language_code=language_code,
                        )
                    session.close()
                    return
        else:
            if turn_buffer.is_turn_complete():
                session.reply_started_at = time.monotonic()
                feed = await begin_response_feed(session.pipeline_coordinator, turn_id=f"turn_{uuid.uuid4().hex[:8]}")
                async with workspace_scoped_session(workspace_id) as db:
                    turn_result = await process_transitional_turn(
                        db, workspace_id=workspace_id, call_session_id=call_session_id, agent_id=agent_id,
                        wav_bytes=turn_buffer.build_wav(), redis_state=redis_state, settings=settings, language_code=language_code,
                        on_speakable_chunk=feed.on_chunk, cancellation_token=feed.cancellation_token,
                    )
                await _save_redis_state(redis, redis_state_token, redis_state)
                turn_buffer.reset()
                spoken = None
                if turn_result.reply_text:
                    spoken = await speak_turn_reply(
                        reply_text=turn_result.reply_text, session=session, language_code=redis_state.get("language_code", language_code), settings=settings,
                        speaker=tts_speaker, pace=redis_state.get("tts_pace", 1.0), response_handle=feed.handle, callback_fired=feed.callback_fired(),
                    )
                    if spoken.fatal_failure:
                        from app.modules.live_call.service import announce_call_failure_and_hangup
                        log_event("media_stream_failed", call_session_id=call_session_id, reason="reply_tts_failed")
                        await announce_call_failure_and_hangup(
                            settings=settings,
                            call_sid=session.twilio_call_sid,
                            language_code=redis_state.get("language_code", language_code),
                        )
                        session.close(failed=True)
                        return
                if turn_result.force_close:
                    in_grace_period = True
                    grace_deadline = await _grace_deadline_after_playback(session, spoken.mark_name if spoken else None)
            elif turn_buffer.is_over_max_duration():
                turn_buffer.reset()  # maxed-out pure silence — discard and keep listening, never call STT on nothing


async def _grace_deadline_after_playback(session: RealtimeMediaSession, mark_name: str | None) -> float:
    """spec §59-61 — the real fix for closing grace starting before
    playback actually finished: wait for the specific mark tied to the
    closing audio's last chunk before starting the grace clock, rather
    than starting it the instant the audio was merely enqueued. A timeout
    (lost mark message — rare) falls back to starting the grace timer
    immediately rather than hanging the call; mark_name is None when there
    was nothing to wait for (e.g. TTS failed on a non-fatal reaffirm)."""
    if mark_name is not None:
        await session.wait_for_mark_ack(mark_name, timeout_seconds=MARK_ACK_TIMEOUT_SECONDS)
    return time.monotonic() + GRACE_SECONDS


async def clear_agent_audio(websocket: WebSocket, session: RealtimeMediaSession) -> None:
    """spec §27 — sends Twilio's `clear` message and drops stale queued
    outbound audio under `session.send_lock` so outbound WebSocket frames
    never interleave with `_send_loop()`."""
    async with session.send_lock:
        session.request_clear_playback()
        coordinator = session.pipeline_coordinator
        cleared_epoch = coordinator.playback_epoch if coordinator is not None else None
        if session.twilio_stream_sid:
            await websocket.send_json(build_outbound_clear_message(stream_sid=session.twilio_stream_sid))
        kept: list[OutboundAudioChunk] = []
        while not session.outbound_queue.empty():
            try:
                queued = session.outbound_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            # Preserve chunks minted for a newer playback epoch; drop legacy
            # (identity=None) and pre-clear chunks.
            if cleared_epoch is not None and queued.identity is not None and queued.playback_epoch >= cleared_epoch:
                kept.append(queued)
        for queued in kept:
            session.outbound_queue.put_nowait(queued)
        session.playback_state = PlaybackState.IDLE


_GATE_REASON_TO_METRIC = {
    "unknown_response": "unknown_response_artifact_dropped_total",
    "call_mismatch": "unknown_response_artifact_dropped_total",
    "stale_response": "stale_twilio_media_dropped_total",
    "playback_epoch_stale": "stale_twilio_media_dropped_total",
    "duplicate_media": "duplicate_twilio_media_dropped_total",
    "no_coordinator_for_identity": "stale_twilio_media_dropped_total",
}


def _record_gate_block(*, call_session_id: object, reason: str, chunk: OutboundAudioChunk) -> None:
    metric_field = _GATE_REASON_TO_METRIC.get(reason, "stale_twilio_media_dropped_total")
    replay_metrics.record_blocked(metric_field)
    log_event(
        "stale_audio_blocked", call_session_id=call_session_id, boundary="twilio_output_gate", reason=reason,
        response_id=chunk.identity.response_id if chunk.identity is not None else None,
        audio_chunk_index=chunk.chunk_index,
    )


async def _send_loop(websocket: WebSocket, session: RealtimeMediaSession, settings: Settings) -> None:
    """Single serialized sender (spec §24) — nothing else in this module
    ever calls websocket.send_json() directly, so outbound messages can
    never interleave or duplicate on the wire.

    P9 §34-36/§75-78 — the CustomerFacingOutputGate: every chunk is
    validated again HERE, immediately before send, via
    RealtimePipelineCoordinator.can_send_media() — the single final
    boundary, called from exactly this one place. This is deliberately IN
    ADDITION TO (never a replacement for) the `PlaybackState.CLEARING`
    check below and every upstream ownership check — defense in depth
    (spec §78), closing the TOCTOU race between clear_agent_audio()'s
    queue-drain and this loop already having dequeued an item (see
    docs/P9_REPLAY_PROTECTION_AUDIT.md's own analysis of that race)."""
    while True:
        chunk = await session.dequeue_outbound_audio()
        if session.playback_state == PlaybackState.CLEARING:
            continue  # a clear was requested while this chunk was queued — drop it rather than play stale audio
        if chunk.identity is not None:
            coordinator = session.pipeline_coordinator
            if coordinator is None:
                _record_gate_block(call_session_id=session.call_session_id, reason="no_coordinator_for_identity", chunk=chunk)
                continue
            decision = coordinator.can_send_media(chunk)
            if not decision.allowed:
                _record_gate_block(call_session_id=session.call_session_id, reason=decision.reason, chunk=chunk)
                continue
        if not chunk.data:
            continue
        if chunk.audio_is_mulaw_8k:
            # Sarvam's direct streaming-TTS output (docs/SARVAM_STREAMING_TTS_CONTRACT.md)
            # — already Twilio's exact wire format, base64 directly rather
            # than routing through encode_twilio_media_payload()'s PCM16
            # resample/encode path, which would corrupt already-mulaw bytes.
            payload_b64 = base64.b64encode(chunk.data).decode("ascii")
        elif chunk.sample_rate <= 0:
            log_event("media_frame_invalid_sample_rate", call_session_id=session.call_session_id, sample_rate=chunk.sample_rate)
            continue
        elif len(chunk.data) > 16000:
            payload_b64 = await asyncio.to_thread(encode_twilio_media_payload, chunk.data, sample_rate=chunk.sample_rate)
        else:
            payload_b64 = encode_twilio_media_payload(chunk.data, sample_rate=chunk.sample_rate)
        mark_name = chunk.mark_name or session.next_mark_name()
        async with session.send_lock:
            if session.playback_state == PlaybackState.CLEARING:
                continue
            await websocket.send_json(build_outbound_media_message(stream_sid=session.twilio_stream_sid or "", payload_b64=payload_b64))
            await websocket.send_json(build_outbound_mark_message(stream_sid=session.twilio_stream_sid or "", name=mark_name))
            session.record_mark_sent(mark_name)
        now = time.monotonic()
        if session.greeting_started_at is not None:
            session.record_timing("greeting_first_media", (now - session.greeting_started_at) * 1000, turn="greeting")
            if session.answer_at is not None:
                session.record_timing("answer_to_first_media", (now - session.answer_at) * 1000, turn="greeting")
            session.greeting_started_at = None
        elif session.reply_started_at is not None:
            session.record_timing("turn_to_first_media", (now - session.reply_started_at) * 1000)
            if session.speech_ended_at is not None:
                session.record_timing("speech_end_to_media", (now - session.speech_ended_at) * 1000)
            log_event("turn_to_first_media", call_session_id=session.call_session_id,
                      duration_ms=round((time.monotonic() - session.reply_started_at) * 1000, 1))
            session.reply_started_at = None
        session.metrics.outbound_frames += 1
        session.metrics.outbound_bytes += len(chunk.data)
        if settings.voice_media_debug:
            log_event("media_frame_sent", call_session_id=session.call_session_id, debug_only=True, response_sequence_id=chunk.response_sequence_id, chunk_index=chunk.chunk_index)


async def _watchdog(session: RealtimeMediaSession, *, idle_timeout_seconds: float) -> None:
    """spec §32 — detects a stream that connected but then went silent
    (no inbound media at all) for too long, distinct from normal
    trailing-silence-between-turns handled by the processing loop's own
    grace/turn-buffer logic."""
    while not session.is_closed:
        await asyncio.sleep(idle_timeout_seconds / 3)
        if session.status == MediaSessionStatus.STREAMING and session.is_media_idle(timeout_seconds=idle_timeout_seconds):
            log_event("media_stream_failed", call_session_id=session.call_session_id, reason="media_idle_timeout")
            session.close(failed=True)
            return


def _media_tasks_failed(session: RealtimeMediaSession, tasks: dict[asyncio.Task, str], done: set[asyncio.Task]) -> bool:
    failed = session.status == MediaSessionStatus.FAILED
    for task in done:
        if task.cancelled():
            failed = failed or not session.is_closed
            continue
        exc = task.exception()
        if exc is not None:
            failed = True
            log_event("media_task_failed", call_session_id=session.call_session_id,
                      task=tasks[task], error_type=type(exc).__name__)
        elif tasks[task] in {"send", "watchdog"} and not session.is_closed:
            failed = True
            log_event("media_task_stopped_unexpectedly", call_session_id=session.call_session_id, task=tasks[task])
    return failed


@router.websocket("/live-call/ws/twilio/media/{session_token}")
async def twilio_media_stream_websocket(websocket: WebSocket, session_token: str) -> None:
    settings = get_settings()
    await websocket.accept()

    try:
        token_payload = verify_media_session_token(session_token, secret=settings.session_secret)
    except InvalidMediaTokenError:
        await websocket.close(code=WS_CLOSE_INVALID_TOKEN)
        return

    workspace_id = token_payload.workspace_id
    call_session_id = token_payload.call_session_id

    async with workspace_scoped_session(workspace_id) as db:
        result = await db.execute(select(CallSession).where(CallSession.id == call_session_id, CallSession.workspace_id == workspace_id))
        call_session = result.scalar_one_or_none()

    if call_session is None:
        await websocket.close(code=WS_CLOSE_CALL_NOT_FOUND)
        return
    if call_session.status in _TERMINAL_CALL_STATUSES:
        await websocket.close(code=WS_CLOSE_CALL_ALREADY_ENDED)
        return

    redis = get_redis()
    redis_state = await _load_redis_state(redis, token_payload.redis_state_token)
    if (redis_state is None or redis_state.get("workspace_id") != str(workspace_id)
            or redis_state.get("call_session_id") != str(call_session_id)):
        await websocket.close(code=WS_CLOSE_CALL_NOT_FOUND)
        return

    session = RealtimeMediaSession(
        call_session_id=call_session_id, workspace_id=workspace_id,
        twilio_call_sid=token_payload.twilio_call_sid, agent_id=call_session.agent_id,
    )
    # P8 — the only place a WebSocket reference is in scope: wire the
    # decoupled callback (docs/P8_BARGE_IN_AUDIT.md §6) so
    # RealtimePipelineCoordinator.interrupt_active_response() can trigger a
    # real Twilio clear without needing this handler's `websocket` itself.
    session.send_twilio_clear = lambda: clear_agent_audio(websocket, session)
    if not await registry.add(session):
        await websocket.close(code=WS_CLOSE_CALL_ALREADY_ENDED)
        return
    session.transition_to(MediaSessionStatus.CONNECTING)
    session.transition_to(MediaSessionStatus.CONNECTED)
    log_event("media_stream_connected", call_session_id=call_session_id)

    streaming_started = asyncio.Event()
    failed = expired = False
    tasks: dict[asyncio.Task, str] = {}
    try:
        receive_task = asyncio.create_task(_receive_loop(websocket, session, streaming_started, settings))
        processing_task = asyncio.create_task(
            _processing_loop(
                session, streaming_started, workspace_id=workspace_id, call_session_id=call_session_id,
                agent_id=call_session.agent_id, redis_state=redis_state, settings=settings, redis=redis,
                redis_state_token=token_payload.redis_state_token,
            )
        )
        send_task = asyncio.create_task(_send_loop(websocket, session, settings))
        watchdog_task = asyncio.create_task(_watchdog(session, idle_timeout_seconds=30.0))
        for task in (receive_task, processing_task, send_task, watchdog_task):
            session.register_task(task)

        # Monitor *all* critical tasks. Previously a failed send loop was
        # unobserved while customers heard silence, and processing exceptions
        # were ignored unless they happened to be WebSocketDisconnect.
        tasks = {receive_task: "receive", processing_task: "process", send_task: "send", watchdog_task: "watchdog"}
        timeout = None
        if redis_state.get("inbound_expires_at"):
            expiry = datetime.fromisoformat(redis_state["inbound_expires_at"])
            timeout = max(0, (expiry - datetime.now(UTC)).total_seconds())
        done, _pending = await asyncio.wait(tasks, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        expired = not done
        failed = _media_tasks_failed(session, tasks, done)
    except WebSocketDisconnect:
        failed = True
    finally:
        failed = failed or session.status == MediaSessionStatus.FAILED
        session.close(failed=failed)
        await session.wait_for_shutdown()
        if session.tts_streaming_session is not None:
            try:
                await asyncio.wait_for(session.tts_streaming_session.close(), timeout=1.0)
            except Exception as exc:
                log_event("tts_stream_close_failed", call_session_id=call_session_id,
                          error_type=type(exc).__name__)
        await registry.remove(call_session_id)
        if redis_state.get("inbound_expires_at"):
            from app.modules.live_call.service import _finalize_call

            if expired:
                await websocket.close()
            async with workspace_scoped_session(workspace_id) as db:
                await _finalize_call(
                    db, workspace_id=workspace_id, call_session_id=call_session_id,
                    call_status="failed" if (failed and not expired) else "completed",
                    end_reason="time_limit" if expired else ("error" if failed else "customer_hangup"),
                    had_exchange=True, language_code=redis_state.get("language_code", "en-IN"),
                )
        elif failed:
            # Also finalize when a child task already called close(failed=True).
            # _finalize_call guards existing terminal rows against duplicates.
            async with workspace_scoped_session(workspace_id) as db:
                from app.modules.live_call.service import _finalize_call

                await _finalize_call(
                    db, workspace_id=workspace_id, call_session_id=call_session_id, call_status="failed",
                    end_reason="error", had_exchange=session.metrics.inbound_frames > 0, language_code=redis_state.get("language_code", "en-IN"),
                )
        try:
            await _flush_timings(session, settings, redis_state)
        except Exception as exc:
            log_event("media_timing_save_failed", call_session_id=call_session_id, error_type=type(exc).__name__)
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001 — socket may already be closed by the client; closing an already-closed socket must never crash cleanup
            pass


async def _flush_timings(session: RealtimeMediaSession, settings: Settings, state: dict) -> None:
    """Best-effort diagnostics outside the reply and billing transactions."""
    import os
    import re
    from jkr_db.models.calls import CallEvent
    from app.live_providers._speech_common import select_tts_provider
    from app.modules.live_call.service import _record_latency

    if not session.timing_samples:
        return
    revision = os.getenv("RENDER_GIT_COMMIT", "")
    config = {
        "revision": revision[:12] if re.fullmatch("[a-fA-F0-9]{7,64}", revision) else "unknown",
        "transport": "media_stream",
        "recognition": settings.effective_stt_mode,
        "synthesis": settings.effective_tts_mode,
        "engine": settings.conversation_engine_mode,
        "generation": settings.llm_response_mode,
        "endpoint": settings.effective_turn_detection_mode,
        "interruptions": str(settings.effective_barge_in_enabled).lower(),
        "language": state.get("language_profile") or state.get("language_code") or "unknown",
        "primary_voice": select_tts_provider(settings),
        **session.voice_routes,
    }
    turns = {}
    async with workspace_scoped_session(session.workspace_id) as db:
        for stage, duration, turn in session.timing_samples:
            turns.setdefault(turn, {}).setdefault(stage, []).append(duration)
            # STT, endpoint and engine metrics are already durable with the transcript.
            if not stage.startswith(("engine_", "stt_")) and stage != "speech_end_to_commit":
                await _record_latency(db, workspace_id=session.workspace_id, call_session_id=session.call_session_id,
                                      stage=stage, duration_ms=duration)
        for turn, stages in turns.items():
            db.add(CallEvent(workspace_id=session.workspace_id, call_session_id=session.call_session_id,
                             event_type="voice_timing", payload={"turn": turn, "stages": stages, "config": config}))
