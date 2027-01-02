"""Run from repo root with PYTHONPATH pointing to services/api, packages/db and
packages/conversation of either revision. Optional argument is a directory
of synthetic *-phone.wav mono 8kHz mu-law samples. Never contacts providers.
"""
import asyncio
import audioop
import base64
import math
from pathlib import Path
import runpy
import sys
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.modules.live_call.transport import streaming_bridge as stream
from app.modules.live_call.transport.audio_codec import decode_twilio_media_payload
from app.modules.live_call.turns.interruption_policy import InterruptionAction, InterruptionDecision, InterruptionPriority
from app.modules.live_call.turns.vad import EnergyVAD
from jkr_conversation.appointment_confirmation import extract_slot
from jkr_conversation.schemas import ExtractionResult

audio = runpy.run_path("services/api/tests/test_audio_v5.py")
conversation = runpy.run_path("packages/conversation/tests/test_voice_v5.py")
fake = runpy.run_path("services/api/tests/voice/barge_in/test_coordinator_interruption.py")


def measure(label, results):
    ordered = sorted(results)
    print(label, len(ordered), "p50/p95 ms", *(round(ordered[math.ceil(p * len(ordered))-1], 4) for p in (.5, .95)))


def detects(frames):
    vad = EnergyVAD()
    return any(vad.process_frame(frame, sample_rate=8000, now=i/50) for i, frame in enumerate(frames))


def samples(folder):
    costs, misses = [], 0
    for path in sorted(folder.glob("*-phone.wav")):
        data = path.read_bytes()
        start = data.index(b"data") + 8
        raw = data[start:start + int.from_bytes(data[start-4:start], "little")]
        decoded = [decode_twilio_media_payload(base64.b64encode(raw[i:i+160]).decode()) for i in range(0, len(raw), 160)]
        assert b"".join(decoded) == audioop.ulaw2lin(raw, 2)
        for scale in (1, .25, .1, .05):
            frames = [audioop.mul(frame, 2, scale) for frame in decoded]
            misses += not detects(frames)
            vad = EnergyVAD()
            for i, frame in enumerate(frames):
                t = perf_counter()
                vad.process_frame(frame, sample_rate=8000, now=i/50)
                costs.append((perf_counter()-t)*1000)
    print("sample misses", misses)
    measure("VAD", costs)


async def interrupt():
    session = fake["_media_session"]()
    provider = fake["_FakeTTSProvider"]()
    coordinator, tts = await fake["_make_coordinator"](provider, session)
    session.pipeline_coordinator = coordinator
    ctx = await coordinator.begin_response(turn_id="turn_1")
    await coordinator.submit_speakable_chunk(ctx.response_id, fake["_chunk"](ctx.response_id, ctx.generation_id, 0, "Hello there."))
    await asyncio.sleep(.01)
    times = []

    async def clear():
        times.append(perf_counter())

    async def slow_cleanup():
        try:
            await asyncio.sleep(5)
        finally:
            await asyncio.sleep(.05)

    session.send_twilio_clear = clear
    state = stream._TurnTrackingState()
    state.active_response_task = asyncio.create_task(slow_cleanup())
    await asyncio.sleep(0)
    state.pending_interruption = InterruptionDecision(InterruptionAction.INTERRUPT, InterruptionPriority.HIGH, 1, "wait")
    db = MagicMock()
    db.__aenter__.return_value.execute.return_value = MagicMock()
    db.__aenter__.return_value.execute.return_value.scalar_one_or_none.return_value = None
    with patch.object(stream, "workspace_scoped_session", return_value=db), patch.object(stream, "_save_redis_state", AsyncMock()):
        start = perf_counter()
        await stream._execute_pending_interruption(session=session, turn_state=state, workspace_id=session.workspace_id,
            call_session_id=session.call_session_id, redis_state={"recent_turns": []}, redis=None, redis_state_token="test")
    await tts.close()
    assert len(times) == 1 and provider.cancelled == [ctx.response_id]
    return (times[0]-start)*1000


async def main():
    if len(sys.argv) > 1:
        samples(Path(sys.argv[1]))
    for modulated in (True, False):
        print("tone starts", modulated, sum(detects(audio["frames"](n, modulated))
              for n in [400,410,420,430,460,490,510,550,600,700]))
    exact = 0
    for clock in conversation["CLOCKS"]:
        fields = extract_slot(ExtractionResult(turn_intent="answer"), f"On Sunday, {clock}").extracted_fields
        exact += fields.get("preferred_date") == "sunday" and fields.get("preferred_time") in {"17:00", "5:00 PM"}
    print("correct slots", exact)
    short = 0
    timing = SimpleNamespace(embedding_ms=0, vector_search_ms=0, total_ms=0)
    with (patch("jkr_conversation.engine.get_default_client", return_value=None),
          patch("jkr_conversation.rag.search_knowledge_with_timing", return_value=([], False, timing))):
        for word in ("Yes?", "yes", "okay", "sure", "yeah", "అవును", "సరే", "हाँ", "ठीक है", "haan"):
            reply = await conversation["turn"](word)
            short += reply.planner_reason == "sales_interest"
    print("opening acknowledgments", short)
    for word in ("yes", "Sunday works", "Sunday at"):
        manager = stream.TurnManager(call_session_id=stream.uuid.uuid4(), language_code="en-IN",
                                     policy=stream.turn_policies.BALANCED)
        stream._sync_expecting_confirmation(manager, {"recent_turns": [{"speaker": "agent", "text": "Can we talk?"}]})
        manager.on_signal(stream.TurnSignal(type=stream.TurnSignalType.STT_FINAL, text=word, timestamp=0))
        for tick in range(1, 65):
            if manager.on_timer_tick(tick / 20) == stream.TurnDecision.COMMIT_TURN:
                print("mock final to commit", word, tick * 50)
                break
    timings = []
    for i in range(210):
        state = conversation["initial"]()
        t = perf_counter()
        await conversation["turn"]("yes", state)
        if i >= 10:
            timings.append((perf_counter()-t)*1000)
    measure("opening", timings)
    measure("clear", [await interrupt() for _ in range(30)])


if __name__ == "__main__":
    asyncio.run(main())
