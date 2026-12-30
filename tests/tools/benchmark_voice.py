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
    rng = random.Random(42)
    samples = []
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
        samples.append(await asyncio.gather(onset(batch, False), onset(stream, True)))
    for name, values in zip(("batch", "streaming"), zip(*samples)):
        print(name, summary(values))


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
