import audioop
import math
import struct
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.modules.live_call.transport import streaming_bridge
from app.modules.live_call.turns.interruption_policy import InterruptionEvidence, decide
from app.modules.live_call.turns.manager import TurnManager
from app.modules.live_call.turns.policies import BALANCED
from app.modules.live_call.turns.signals import TurnSignal, TurnSignalType
from app.modules.live_call.turns.vad import EnergyVAD


def frames(level, modulated):
    for i in range(20):
        gain = level * (1 if not modulated or i % 3 == 0 else 0.56)
        pcm = struct.pack("<160h", *(int(gain * math.sin(math.pi * j / 8)) for j in range(160)))
        yield audioop.ulaw2lin(audioop.lin2ulaw(pcm, 2), 2)


@pytest.mark.parametrize("level", [400, 410, 420, 430, 460, 490, 510, 550, 600, 700])
@pytest.mark.parametrize("modulated", [True, False])
def test_synthetic_envelope(level, modulated):
    detector = EnergyVAD()
    signals = [detector.process_frame(frame, sample_rate=8000, now=i / 50)
               for i, frame in enumerate(frames(level, modulated))]
    assert any(signals) == modulated


@pytest.mark.parametrize("profile,words", [
    ("en-IN", ["stop", "wait", "one minute", "actually"]),
    ("te-IN", ["ఆగండి", "వద్దు", "ఒక్క నిమిషం", "తప్పు"]),
    ("hi-IN", ["रुको", "रुकिए", "एक मिनट", "गलत"]),
    ("te-en-IN", ["wait అండి", "okka nimisham", "tappu", "కానీ"]),
    ("hi-en-IN", ["ek minute", "galat", "hold on जी", "nahi"]),
])
@pytest.mark.parametrize("i", range(4))
def test_interrupt_partial(profile, words, i):
    result = decide(InterruptionEvidence(now=0.05, candidate_started_at=0, local_vad_speech=False,
                    provider_speech=True, partial_text=words[i], final_text=None, language_code=profile,
                    expecting_confirmation=False, agent_response_state="playback_pending"))
    assert result.action.name.startswith("INTERRUPT")


def test_overlap():
    session = SimpleNamespace(pipeline_coordinator=None, cached_greeting_mark="intro")
    state = {"recent_turns": [{"text": "Hi, I am calling to explain our services."}]}
    assert streaming_bridge._playback_overlap("I am calling to explain our services", session, state)
    assert streaming_bridge._playback_overlap("Hmm.", session, state)
    assert not streaming_bridge._playback_overlap("Okay", session, state)
    assert not streaming_bridge._playback_overlap("Okay", session, dict(state, awaiting_yes_no=True))
    assert not streaming_bridge._playback_overlap("Wait, what is this about?", session, state)
    session.cached_greeting_mark = None
    assert not streaming_bridge._playback_overlap("Okay", session, state)


def test_mid_sentence():
    manager = TurnManager(call_session_id=uuid4(), language_code="en-IN", policy=BALANCED)
    manager.on_signal(TurnSignal(type=TurnSignalType.STT_FINAL, text="Sunday at", timestamp=0))
    manager.on_timer_tick(0.35)
    assert manager.take_committed_turn() is None
    manager.on_signal(TurnSignal(type=TurnSignalType.STT_FINAL, text="5 PM", timestamp=1.7))
    manager.on_timer_tick(2.05)
    assert manager.take_committed_turn().text == "Sunday at 5 PM"


def test_competing_transcripts():
    event = SimpleNamespace(provider_confidence=0.8, text="5 PM", raw={"alternatives": [{"confidence": 0.77, "text": "9 PM"}]})
    assert streaming_bridge._uncertain(event)
    event.provider_confidence = None
    assert not streaming_bridge._uncertain(event)


async def test_late_and_duplicate_finals():
    session = SimpleNamespace(pipeline_coordinator=None, cached_greeting_mark=None)
    state = streaming_bridge._TurnTrackingState()
    manager = TurnManager(call_session_id=uuid4(), language_code="en-IN", policy=BALANCED)
    for idx, text in [(2, "Sunday"), (2, "Sunday"), (1, "Saturday")]:
        event = streaming_bridge.FinalTranscript(idx, text, None, None, None, None, None, {})
        await streaming_bridge._handle_final_transcript(
            event, session=session, turn_state=state, turn_manager=manager,
            workspace_id=uuid4(), call_session_id=manager.call_session_id,
            agent_id=None, redis_state={}, settings=SimpleNamespace(effective_barge_in_enabled=False),
            redis=None, redis_state_token="test", language_code="en-IN", tts_speaker=None,
        )
    assert manager.to_debug_dict()["coalesced_text_so_far"] == "Sunday"


async def test_media_replay_and_gap():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock
    from app.modules.live_call.transport.twilio_media_stream import _receive_loop

    events = [{"event": "media", "sequenceNumber": str(i), "streamSid": "stream",
               "media": {"track": "inbound", "chunk": str(n), "timestamp": str(n*20), "payload": "////"}}
              for i, n in enumerate([1, 2, 2, 1, 4], 1)]
    events.append({"event": "stop", "sequenceNumber": "6", "streamSid": "stream",
                   "stop": {"accountSid": "test", "callSid": "test"}})
    ws = SimpleNamespace(receive_json=AsyncMock(side_effect=events))
    session = MagicMock(twilio_stream_sid="stream")
    await _receive_loop(ws, session, asyncio.Event(), SimpleNamespace(voice_media_debug=False))
    assert [call.args[0].timestamp_ms for call in session.enqueue_inbound_audio.call_args_list] == [20, 40, 80]


def test_greeting_answer_uses_normal_endpoint():
    manager = TurnManager(call_session_id=uuid4(), language_code="en-IN", policy=BALANCED)
    streaming_bridge._sync_expecting_confirmation(manager, {"recent_turns": [{"speaker": "agent", "text": "Can we talk?"}]})
    manager.on_signal(TurnSignal(type=TurnSignalType.STT_FINAL, text="yes", timestamp=0))
    manager.on_timer_tick(0.31)
    assert manager.take_committed_turn().text == "yes"
