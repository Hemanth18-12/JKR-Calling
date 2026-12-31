"""Local-only benchmarks. Run with the API and conversation packages on PYTHONPATH."""
import argparse
import asyncio
import math
import random
import resource
import statistics
import subprocess
import time
import tempfile
from pathlib import Path

from jkr_conversation.streaming_llm import LLMResponseCompleted, TextDelta
from jkr_conversation.streaming_response import StreamingResponseAssembler


def summary(samples):
    return {"p50_ms": round(statistics.median(samples), 2),
            "p95_ms": round(sorted(samples)[math.ceil(len(samples) * .95) - 1], 2)}


async def onset(delays, streaming):
    """Use the same generated delays for paired trials. No sockets or provider clients."""
    fetch, recognition, extraction, first_phrase, rest, synthesis = delays
    started = time.perf_counter()
    if not streaming:
        await asyncio.sleep(fetch + recognition + extraction + first_phrase + rest + synthesis)
        return (time.perf_counter() - started) * 1000

    await asyncio.sleep(recognition + extraction)
    first_audio = None

    async def tokens():
        await asyncio.sleep(first_phrase)
        yield TextDelta("The consultation is available on Tuesday.")
        await asyncio.sleep(rest)
        yield TextDelta(" Would you like a morning appointment?")
        yield LLMResponseCompleted("")

    async def speak():
        await asyncio.sleep(synthesis)
        return (time.perf_counter() - started) * 1000

    def on_chunk(chunk):
        nonlocal first_audio
        if first_audio is None:
            first_audio = asyncio.create_task(speak())

    await StreamingResponseAssembler().run(tokens(), on_chunk=on_chunk)
    return await first_audio


async def benchmark():
    print(
        "[SIMULATED] Synthetic paired delay benchmark — NOT real telephone/PSTN or live provider latency.\n"
        "[ASSUMPTIONS] Batch: fetch 0.65-1.20s, STT 1.80-3.10s, LLM 1.00-2.00s, TTS 2.80-4.40s | "
        "Streaming: persistent sockets, STT final 0.35-0.75s, extraction 0.25-0.65s, first phrase 0.15-0.45s, TTS first audio 0.18-0.55s | n=40 trials, seed=42."
    )
    rng = random.Random(42)
    trial_coros = []
    for _ in range(40):
        # Batch delay ranges center on the supplied English observations.
        fetch = rng.uniform(.65, 1.2)
        stt = rng.uniform(1.8, 3.1)
        generation = rng.uniform(1.0, 2.0)
        tts = rng.uniform(2.8, 4.4)
        extraction = rng.uniform(.25, .65)
        phrase = rng.uniform(.15, .45)
        rest = generation - extraction - phrase
        batch = (fetch, stt, extraction, phrase, rest, tts)
        # Streaming assumes persistent sockets, partial recognition and audio.
        stream = (0, rng.uniform(.35, .75), extraction, phrase, rest, rng.uniform(.18, .55))
        trial_coros.append((batch, stream))
    samples = []
    for i in range(0, len(trial_coros), 20):
        chunk = trial_coros[i : i + 20]
        batch_res = await asyncio.gather(*(onset(b, False) for b, _ in chunk))
        stream_res = await asyncio.gather(*(onset(s, True) for _, s in chunk))
        samples.extend(zip(batch_res, stream_res))
    for name, values in zip(("simulated_batch", "simulated_streaming"), zip(*samples)):
        print(name, summary(values))
    local_cpu_microbenchmark()


def local_cpu_microbenchmark(iterations: int = 200):
    """Real local-CPU measurements (zero network, zero provider calls)."""
    from jkr_conversation import fast_router, formatter, objections, policy
    from jkr_conversation.engine import _detect_language_switch
    from jkr_conversation.schemas import ConversationPolicySnapshot, ExtractionResult
    from jkr_conversation.speakable_chunker import SpeakableChunker

    snap = ConversationPolicySnapshot()
    fmt = formatter.SpokenResponseFormatter(language="te-en-IN")
    ext = ExtractionResult(turn_intent="answer")
    samples = [
        ("chunker_te_en", lambda: (c := SpeakableChunker(), c.feed("Dr. Rao fee ₹1,500.50 ఉంది అండి. రేపు 11 AMకి slot check చేద్దామా?"), c.flush())),
        ("formatter_te_en", lambda: fmt.format("Please meet Dr. Rao. Fee is ₹1,500.50 at https://maps.app.goo.gl/test. Okay అండి?")),
        ("policy_backstop", lambda: policy.apply_backstop(ext, raw_text="Please don't confirm my appointment, what is the price?")),
        ("fast_router_ack", lambda: fast_router.route(customer_utterance="okay.", state={}, conversation_policy=snap)),
        ("detect_objections", lambda: objections.detect_objections("I feel your feedback form is accurate and ideal, also expensive")),
        ("lang_switch", lambda: _detect_language_switch("what is the price for root canal?", "te-en-IN")),
    ]
    print(f"[MEASURED LOCAL CPU] In-process Python timings ({iterations} iterations each, zero network/API):")
    for name, fn in samples:
        times_us = []
        for _ in range(iterations):
            t0 = time.perf_counter()
            fn()
            times_us.append((time.perf_counter() - t0) * 1_000_000)
        times_us.sort()
        p50 = round(statistics.median(times_us), 1)
        p95 = round(times_us[math.ceil(len(times_us) * .95) - 1], 1)
        print(f"  {name}: p50={p50}us p95={p95}us")


def vad(model, samples):
    import numpy as np
    import onnxruntime as ort
    from app.modules.live_call.turns.vad import EnergyVAD
    from app.modules.live_call.turns.silero import SileroVAD

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(42)
    fixtures = {"silence": np.zeros(8000), "noise": rng.normal(0, 450, 8000)}
    for path in sorted(samples.glob("*-phone.wav")):
        raw = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", str(path),
                                       "-ar", "8000", "-ac", "1", "-f", "s16le", "-"])
        x = np.frombuffer(raw, dtype="<i2").astype(float)
        fixtures[path.stem] = x
        fixtures[path.stem + "-quiet"] = x * .025
        fixtures[path.stem + "-loud"] = np.clip(x * 3, -32768, 32767)
    for word in ("yes", "no"):
        with tempfile.TemporaryDirectory() as folder:
            file = str(Path(folder) / "word.aiff")
            subprocess.run(["say", "-v", "Rishi", "-o", file, word], check=True)
            raw = subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", file,
                                           "-ar", "8000", "-ac", "1", "-f", "s16le", "-"])
        fixtures[word] = np.frombuffer(raw, dtype="<i2").astype(float)
    for name, signal in fixtures.items():
        samples16 = np.pad(signal, (1600, 4000)).astype("<i2")
        energy = EnergyVAD()
        start = time.process_time()
        hits = [i / 8 for i in range(0, len(samples16), 160)
                if energy.process_frame(samples16[i:i+160].tobytes(), sample_rate=8000, now=i / 8000)]
        energy_cpu = time.process_time() - start
        state = np.zeros((2, 1, 128), dtype=np.float32)
        context = np.zeros(32, dtype=np.float32)
        probabilities = []
        start = time.process_time()
        for i in range(0, len(samples16) - 255, 256):
            current = samples16[i:i+256].astype(np.float32) / 32768
            score, state = session.run(None, {"input": np.concatenate([context, current])[None, :],
                                             "state": state, "sr": np.array(8000, dtype=np.int64)})
            context = current[-32:]
            probabilities.append(float(score.item()))
        cpu = time.process_time() - start
        detector = SileroVAD(session)
        edges = [i / 8 for i in range(0, len(samples16), 160)
                 if detector.process_frame(samples16[i:i+160].tobytes(), sample_rate=8000, now=i / 8000)]
        print(name, "energy_ms", hits[:2], "silero_ms", edges[:2], "silero_peak", round(max(probabilities), 3),
              "cpu_ms_per_second", round(energy_cpu * 8e6 / len(samples16), 3),
              round(cpu * 8e6 / len(samples16), 3))
    print("peak_rss", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path)
    parser.add_argument("--samples", type=Path)
    args = parser.parse_args()
    if args.model:
        vad(args.model, args.samples)
    else:
        asyncio.run(benchmark())
