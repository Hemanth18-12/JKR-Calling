"""Paired delay scenarios. Local timers, no API calls. All timings are simulated."""
import asyncio
import math
import random
import resource
import statistics
import time
from collections import defaultdict

from benchmark_voice import onset


def report(name, values):
    valid = sorted(v for v in values if isinstance(v, float))
    print(name, "n", len(values), "failures", len(values) - len(valid),
          "min/median/p95/max", [round(x, 1) for x in (
              valid[0], statistics.median(valid), valid[math.ceil(len(valid) * .95) - 1], valid[-1]
          )] if valid else [])


async def sleep_ms(duration):
    start = time.perf_counter()
    await asyncio.sleep(duration)
    return (time.perf_counter() - start) * 1000


async def main():
    print(
        "[SIMULATED] Paired asyncio.sleep delay scenarios — NOT real PSTN/telephone or live provider latency.\n"
        "[ASSUMPTIONS] fetch=0.65-1.20s, stt=1.80-3.10s, llm=1.00-2.00s, tts=2.80-4.40s, "
        "extract=0.25-0.65s, first_phrase=0.15-0.45s, stream_stt_final=0.35-0.75s, "
        "stream_tts_audio=0.18-0.55s, slow_stt_final=1.40-2.25s, db=0.01-0.08s, tool=0.06-0.45s, "
        "rag=0.06-0.40s, setup=0.10-0.45s, handshake=0.15-0.65s | n=40 trials, seed=42."
    )
    rng = random.Random(42)
    u = rng.uniform
    cases = []
    for _ in range(40):
        # Approximate component ranges, not a fit to the unobserved live distribution.
        fetch, stt, llm, tts = u(.65, 1.2), u(1.8, 3.1), u(1, 2), u(2.8, 4.4)
        extract, phrase = u(.25, .65), u(.15, .45)
        tail = llm - extract - phrase
        final, audio = u(.35, .75), u(.18, .55)
        setup, handshake, db = u(.10, .45), u(.15, .65), u(.01, .08)
        tool, retrieval = u(.06, .45), u(.06, .4)
        slow_final = u(1.4, 2.25)
        cases.append({
            "batch": onset((fetch, stt, extract, phrase, tail, tts), False),
            "stream_existing": onset((0, final, extract, phrase, tail, audio), True),
            "stream_general": onset((0, final, extract, phrase, tail, audio), True),
            "local_answer": sleep_ms(final + db + audio),
            "retrieval": onset((0, final, extract + retrieval, phrase, tail, audio), True),
            "exact_booking": sleep_ms(final + db + tool + audio),
            "slow_final_general": onset((0, slow_final, extract, phrase, tail, audio), True),
            "greeting_previous": sleep_ms(setup + handshake + db + audio),
            "greeting_cold": sleep_ms(setup + max(handshake, db) + audio),
            "greeting_prepared": sleep_ms(setup + db + u(.003, .025)),
        })
    results = defaultdict(list)
    cpu = time.process_time()
    start = time.monotonic()
    for index in range(0, len(cases), 10):
        group = [(k, v) for case in cases[index:index + 10] for k, v in case.items()]
        timings = await asyncio.gather(*(v for _, v in group), return_exceptions=True)
        for (key, _), value in zip(group, timings):
            results[key].append(value)
            if isinstance(value, Exception):
                print(key, type(value).__name__)
    for key, values in results.items():
        report(key, values)
    print("CPU s", time.process_time() - cpu, "wall s", time.monotonic() - start,
          "peak RSS (platform units)", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    if any(isinstance(x, BaseException) for row in results.values() for x in row):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
