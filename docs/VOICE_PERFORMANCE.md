# Voice response measurements

## What callers reported

| Call | Retrieval | Recognition | Generation | Synthesis | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| English 1 | 913 | 2456 | 1510 | 3599 | 12194 |
| English 2 | 738 | 3115 | 1586 | 4580 | 15930 |
| Telugu-English | 1095 | failed twice | unavailable | 3966 | 7507 |
| Latest streaming | unavailable | 1824 | 1874 | unavailable | unavailable |

All times are milliseconds. The latest caller reported about seven seconds of initial silence. None of these reports includes a correlated trace from answer to handset audio. The batch path includes recording acquisition, endpoint waits, state reads, extraction, tool work and persistence. Different samples and overlapping intervals prevent attributing the remainder by subtraction.

The previous WebSocket setup awaited TTS connection before greeting generation, held a database transaction through synthesis and started STT afterwards. The revised path overlaps STT, voice connection and call setup. Committed responses wait for greeting state. Confirmed interruptions clear obsolete audio. Cached greetings bypass the voice handshake for first playback. A miss can increase pre-dial time and spend synthesis credits even on an unanswered call. Only generated business introductions are eligible. The one-hour Redis key includes workspace, published version, language, voice, provider, speed and script. Never cache personalized replies here. Concurrent preparation uses a short ownership lease. A cold fallback can still synthesize after cache or lease failure.

## Reading the trace

Call detail shows independent stage averages and an expandable turn view. Answer-to-stream includes webhook handling, network and setup. Answer-to-first-media starts at the backend answer webhook and ends at the first successful media write. It uses a wall-clock bridge across processes. Stream-to-greeting and commit-to-media use monotonic clocks. Speech-end-to-media requires a detected endpoint. Streaming total ends when response processing finishes, which can follow the first media write. STT finalization is available only when its events occur. A returned mark can also follow a clear. It cannot establish handset playback. A lost process can lose the buffered diagnostics, which flush on shutdown. The effective settings summary reflects the session, including its most recent successful streaming routes. Some batch recovery models and individual failed or cancelled stages still lack measurements.

Compare actual samples by call and turn. Missing values stay unknown. Cached playback has no new synthesis measurement. Test Lab uses simulations. Keep simulated records out of production percentiles.

## Reproduction and results

From a Python 3.12 workspace with API and conversation dependencies installed run `python tests/tools/benchmark_paths.py`. Each row uses 40 seeded cases in groups of 10 with ten concurrent scenarios per case. The harness uses timers, the real response assembler for token streaming and synthetic delays. No provider or telephone was connected. All 400 scenarios completed. The benchmark fails on exceptions. Wall time was 37.77 s, process CPU 0.142 s, peak macOS RSS 32,751,616 bytes. Timer concurrency does not measure service capacity.

| Simulated scenario | Min ms | Median ms | p95 ms | Max ms |
| --- | ---: | ---: | ---: | ---: |
| Batch | 7267.6 | 8544.3 | 9289.0 | 9736.9 |
| Previous streaming | 1269.0 | 1629.0 | 2101.6 | 2255.3 |
| Current general streaming | 1269.0 | 1629.0 | 2101.6 | 2255.3 |
| Published fact | 659.2 | 958.2 | 1199.4 | 1283.1 |
| Document retrieval | 1505.2 | 1880.3 | 2347.7 | 2631.9 |
| Exact booking with local receipt | 855.6 | 1198.7 | 1476.4 | 1550.2 |
| Slow STT final with general reply | 2337.2 | 2995.2 | 3452.5 | 3596.5 |
| Previous greeting | 651.2 | 1105.3 | 1482.5 | 1545.1 |
| Parallel cold greeting | 625.9 | 1049.2 | 1429.0 | 1498.3 |
| Prepared greeting | 160.5 | 318.4 | 492.5 | 501.0 |

Seed 42, uniform delays in ms. Batch uses fetch 650–1200, recognition 1800–3100, generation 1000–2000 and TTS 2800–4400. Streaming assumes 350–750 to final, extraction 250–650, initial phrase 150–450 and audio 180–550. Both general paths intentionally use the same assumptions. There is no demonstrated improvement to ordinary provider latency. Published facts and exact booking omit model calls and add local work of 10–80 plus 60–450 for a booking. Retrieval adds 60–400. Greeting setup uses 100–450, handshake 150–650, database 10–80 and cache 3–25. The slow-final case substitutes 1400–2250 for finalization and misses the target. Capture provider speech-end versus final on the same turn before tuning silence. Compare short-turn flags on short and hesitant utterances separately.

## Local computation

The real API WebSocket test with instantaneous fake providers and local PostgreSQL and Redis was repeated 20 times per run. Commit-to-first-media samples before the change had min/median/p95/max of 4.9/6.2/9.3/45.4 ms and the intermediate V3 build measured 4.8/5.65/10.5/12.4 ms. All 40 completed. This excludes recognition, provider delay and phone playback. Re-run the round-trip test in `services/api/tests/test_streaming_stt_integration.py` with isolated fixtures and capture the logged duration. The small p95 increase warrants further sampling.

Run `python tests/tools/benchmark_voice.py --model /trusted/silero.onnx --samples /local/fixtures` with NumPy, ONNX Runtime, ffmpeg, macOS say and authorized *-phone.wav inputs. Five synthetic language profiles each had normal, 2.5% amplitude and clipped 3× versions. EnergyVAD missed all five quiet clips and fired on Gaussian noise. Silero detected all 15, short yes and no, and ignored silence and noise. Direct scoring CPU cost for quiet Telugu-English was 1.387 versus 0.016 ms per second of audio. Combined peak RSS was 92,110,848 bytes. CPU excludes production thread scheduling. This measures speech activity only. No real Telugu-English word accuracy, pronunciation or listening quality was established.

For live validation, target a greeting under one second and ordinary responses in one to two seconds with p95 under three seconds. Use the [manual checklist](MANUAL_ACCEPTANCE_TESTS.md).
