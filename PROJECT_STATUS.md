# Voice intelligence v2

Branch `phase/voice-intelligence-v2` from `fd0166e` (main, PR #21). GitHub showed zero open issues and PRs. The latest main regression and Vercel checks passed. Historical Vercel build logs are unavailable here.

## Plan and checkpoints

- Review PR #12 (speech deadlines and fallback), #16 (readiness and bounded reconnects), #21 (recording retries and signed deferred replies). Reproduce greeting-to-reply failures with synthetic audio and mock providers.
- Fix capture, endpointing, transport recovery and persistence. Validate conversation grounding, multilingual slot confirmation and speech formatting.
- Run isolated builds and database tests. Record limitations and hand off to Account 2. Push the branch and open a PR for review.

## Initial findings

Record mode waits for the caller after playback. Streaming is opt-in. A failed streaming send can leave the event receiver waiting indefinitely. Batch media discarded replies under 300 ms or below RMS 300. The initial 33 dispatch and streaming unit tests passed. Disposable PostgreSQL 16 with pgvector migrated to `af410c52bb18`. Initial integration run had 10 passes and two failures (cached mock credentials and stale unconfigured-tool expectation). The frozen pnpm lockfile passed. First Next build failed in the Google font URL extension parser.

All work uses local fixtures. Provider quality, production configuration and perceived latency require manual verification.
