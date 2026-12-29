# Voice intelligence v2

Branch `phase/voice-intelligence-v2` from `fd0166e` (main, PR #21). GitHub showed zero open issues and PRs. The latest main regression and Vercel checks passed. Historical Vercel build logs are unavailable here.

## Plan and checkpoints

- Review PR #12 (speech deadlines and fallback), #16 (readiness and bounded reconnects), #21 (recording retries and signed deferred replies). Reproduce greeting-to-reply failures with synthetic audio and mock providers.
- Fix capture, endpointing, transport recovery and persistence. Validate conversation grounding, multilingual slot confirmation and speech formatting.
- Run isolated builds and database tests. Record limitations and hand off to Account 2. Push the branch and open a PR for review.

## Initial findings

Record mode waits for the caller after playback. Streaming is opt-in. A failed streaming send can leave the event receiver waiting indefinitely. Batch media discarded replies under 300 ms or below RMS 300. The initial 33 dispatch and streaming unit tests passed. Disposable PostgreSQL 16 with pgvector migrated to `af410c52bb18`. Initial integration run had 10 passes and two failures (cached mock credentials and stale unconfigured-tool expectation). The frozen pnpm lockfile passed. First Next build failed in the Google font URL extension parser.

All work uses local fixtures. Provider quality, production configuration and perceived latency require manual verification.

## Implementation checkpoints

- `55b74ed` recorded the initial audit. `7953570` addressed silent streaming failures, closing grace, short-turn tuning, playback pace, workspace scoping, booking receipts and signed callbacks. The integration test uses actual WAV conversion, mocked HTTP, the real engine, PostgreSQL and Redis. It checks the cached playback and recapture instructions, reply text and duplicate suppression.
- `2541ca7` improved context and evidence selection for dental, education, apparel, support and product questions. A question cannot double as confirmation. The engine carries forward the proposed slot and requires a new recap after an interruption or date rollover.
- `3c301d2` added localized dates and amounts, decimal-safe chunking and the [listening checklist](docs/VOICE_LISTENING_CHECKLIST.md). `14dd805` replaced the Google Fonts build-time dependency with five local Fontsource variable fonts. This fixed the reproduced loader failure. The cause of the reported historical deployment failure remains unknown.
- `be4dc50` added bounded gain for quiet recordings, validated stream identity and format, awaited cancellation of response tasks, defended against stale Redis writes, and instrumented first media. See `.env.example` for the experimental switches.

Modified areas include `services/api/app/modules/live_call`, `services/api/app/live_providers`, API settings and tests, `packages/conversation` and its tests, `tests/tools/real_call_quality_report.py`, `apps/web/app/layout.tsx`, the web manifest, pnpm lockfile and the two status documents. Run `git diff --name-only fd0166e HEAD` for the full list.

## Offline verification

- 414 API voice tests, 266 conversation tests, 24 voice-worker tests, 26 web tests and 5 mocked Google-auth tests passed. Each Python service ran in its own process. The auth checks used local cookie settings and isolated Redis counters for the 20-login test. The first broad run hit a secure-cookie mismatch and the rate limit. A reused identity conflicted on retry. A fresh database resolved that fixture conflict.
- Fixed the original cached settings and unconfigured booking failures. Subsequent failures involved a stale mock signature, premature socket teardown, an unscoped report query and a missing test import. The final voice run passed after fixes. A pooled connection warning during teardown disappeared after awaiting child tasks. Python 3.12 audioop and Starlette TestClient deprecation warnings remain.
- Frozen pnpm 11.21.0 lockfile, Next 14.2.35 production build, TypeScript and ESLint passed. Lint had existing image and hook warnings. The local build used loopback API URLs and a test Firebase project ID. GitHub reported green Vercel and regression checks for the base commit. No production deployment was requested or invoked.
- Render package selection synced with uv in a separate environment. PostgreSQL 16 and pgvector migrated from empty to `af410c52bb18`, then reran the Render migration command. Uvicorn returned HTTP 200 on local `/health/db` with disposable Redis. The local fixture used a PostgreSQL superuser, so role-based production RLS needs separate validation.
- A simulated recording callback took 8.1 ms from dispatch to TwiML. One simulated streaming turn took 3.9 ms from commit to first outbound media send. These are single local measurements with immediate provider doubles. Neither includes telephone transport, endpointing delay or playback. The 1–2 second spoken target remains unverified.

## Architecture and configuration

The default Record path plays audio, captures a recording, verifies the callback, retries unpublished media and uses a Redis job per recording. The 2-second fast path can redirect to a signed poll. The backend prepares mono 16 kHz PCM for STT, retains original RMS, and limits gain to eightfold with peak headroom. Twilio Media Streams uses inbound 8 kHz mono μ-law. The streaming bridge forwards decoded linear16, processes finals, and reconnects after failed sends or fatal events. Silence frames alone no longer extend closing grace.

For an isolated staging test use `TWILIO_VOICE_TRANSPORT=media_stream`, `STT_MODE=streaming`, `STT_STREAM_FAILURE_POLICY=batch_next_turn`, `TTS_MODE=streaming`, `LLM_RESPONSE_MODE=streaming`, `TURN_DETECTION_MODE=hybrid`, `LOCAL_VAD_ENABLED=true` and `BARGE_IN_ENABLED=true`. Test `VOICE_SHORT_TURNS_ENABLED=true` separately. It lowers batch thresholds to 120 ms and RMS 80, caps trailing silence at 700 ms, and requests 120 ms speech and 400 ms silence in streaming STT. `SARVAM_REALTIME_V4_ENABLED=true` opts into Saaras v4. Both switches default to false. Revert to Record for baseline comparisons.

Provider references include [Twilio Record](https://www.twilio.com/docs/voice/twiml/record), [Media Streams](https://www.twilio.com/docs/voice/media-streams/websocket-messages), [Sarvam language codes](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/specify-language-codes), [Sarvam realtime STT](https://docs.sarvam.ai/api-reference/speech-to-text/transcribe/realtime/ws) and [OpenAI STT](https://platform.openai.com/docs/guides/speech-to-text).

## Account 2 handoff

1. Preserve `state["timezone"]` from the workspace. The engine accepts an async `check_availability(slot)` receiving an aware datetime. Return True for available, False for unavailable or None for unknown. The API currently checks scheduled appointments in the workspace. Integrate the authoritative calendar here. Treat unknown as unverified.
2. Consume `ToolCallRequest` with `tool_name="book_appointment"`, `idempotency_suffix="book_appointment"`, `preferred_date="YYYY-MM-DD"`, `preferred_time="HH:MM"`, `require_exact_slot=True` and the collected fields. Use the existing workspace, contact, call and agent-version IDs. Preserve the key `call-{call_session_id}-book_appointment` across retries. Require a fresh affirmative answer after a changed slot.
3. Recheck availability atomically at commit, including overlaps and competing callers. Reject conflicts without moving the slot. Return a succeeded execution with a UUID `appointment_id`, timezone-aware ISO `scheduled_for` matching the requested instant, and status `scheduled` or `already_scheduled`. The legacy successful receipt permits an omitted status. A malformed or mismatched receipt produces a failure response.
4. Gate WhatsApp on the committed appointment and recipient consent. Deduplicate by appointment and channel. Test missing contact, disabled tools, duplicate deliveries, calendar errors and message failures with mocks. Account 2 owns calendar concurrency and WhatsApp delivery.

## Pending manual checks

- Confirm the deployed revision, public callback configuration and actual provider readiness. Use an authorized number. Record the greeting, first question, reply and follow-up timing. Verify exactly one stored customer and assistant turn per exchange.
- Try quiet yes/no, silence, background noise and a longer interruption. Compare Record and streaming separately. Inspect `audio_input_diagnostic`, `stt_stream_gave_up`, `turn_total_backend` and `turn_to_first_media`. Check that a closing finishes despite continuous silence.
- Ask an unexpected question with and without a matching business document. Check the answer and return to the business goal. Test the five profiles using the listening checklist. Local samples are available in the sibling `JKR-voice-samples` folder.
- Reject a slot, change the date, interrupt the recap and confirm an exact time. Verify no premature booking or message. Compare the spoken time with the committed receipt.
- Measure the end of customer speech to audible reply on the handset. Confirm that the 1–2 second target is achievable before broad rollout. Provider pronunciation, live listening, greeting interruption, adaptation of an already-connected provider to a language switch and live latency remain unverified.

## Account 2 handoff to Account 3

[Draft PR 25](https://github.com/Hemanth18-12/JKR-Calling/pull/25) on branch `phase/backend-integrations-v2` stacked on [voice PR 24](https://github.com/Hemanth18-12/JKR-Calling/pull/24) at `4abfda0`. Commits `e78e6ca` wallet and reservation, `cb60bff` calendar, `76311f0` WhatsApp, `d08fbc0` payment and registration safeguards, `4d67960` Firebase fixtures. Changes span API identity, coins, live calls, operations, DB tools and pipeline, TS contracts and tests. See `git diff --name-only 4abfda0 HEAD`.

Migration `b71c8200ad14` adds wallet counters, a reservation ID, balance checks and a unique welcome ledger index. Existing wallets retain paid balances and start with zero trial seconds. Only verified new Google and OTP signup paths grant 120 seconds. Trial usage precedes paid usage. A live call reserves all available seconds exclusively until settlement. Twilio receives a time limit. Zero-duration calls release the hold. Reconciliation is available for missing callbacks.

### Web and Android contracts

- Authenticated `GET /api/v1/coins/wallet` requires `billing:view`. Response has UUID `workspace_id` and integer `balance_coins`, `total_recharged_coins`, `total_spent_coins`, `trial_seconds_remaining`, `reserved_seconds`, `available_seconds`. Display free seconds separately from paid coins. One coin covers one second. The trial counter includes held seconds until settlement. Use available seconds for dial eligibility and refresh after terminal status. Live start can return 409 for an active reservation or 402 for insufficient balance.
- `GET /api/v1/appointments?status=scheduled` requires `calls:view`. Each row contains `id`, nullable `contact_id`, `contact_name`, `call_session_id`, aware ISO `scheduled_for`, `duration_minutes`, `status`, nullable `location`, `notes`, `created_at` and nullable `whatsapp_status`. Display the time in the workspace zone. POST to the same collection with a future offset-bearing timestamp. Cancel via POST `/api/v1/appointments/{id}/cancel`. Calendar writers serialize per workspace and reject overlaps. Live bookings use the exact-slot receipt described above.
- WhatsApp states are queued, sending, submitted, sent, delivered, failed or mock_sent. Null means no tracked delivery. Submitted means provider acceptance. Only delivered confirms delivery. The signed callback is POST `/api/v1/appointments/whatsapp/status/{workspace_id}/{task_id}`. Enable `APPOINTMENT_WHATSAPP_ENABLED` only with an HTTPS callback, sender, approved language-specific content SIDs and recorded opt-in. Reconcile ambiguous sends manually.
- Admin approval requires independent payment verification, a valid request code and an authorized administrator. Provider webhook signatures and reference locks protect against forged and duplicate approvals.

### Verification and outstanding work

535 combined offline tests passed under the restricted `jkr_app` configuration, plus five isolated Google login tests. The initial SQLite Firebase fixtures lacked wallet tables. Adding those tables and checking the grant resolved both failures. PostgreSQL fresh install and upgrade from `af410c52bb18` passed. The app role has neither superuser nor bypass-RLS privileges. Local Redis, frozen backend dependency sync, Next production build and TypeScript passed. Voice PR CI and Vercel checks were green. Four deprecation warnings remain in the combined suite.

Manual review should verify a new signup, repeated login, a second workspace, simultaneous dial attempts, unanswered release, trial-to-paid settlement, conflict and cancellation, and consented delivery through a signed callback. Check bank records before approving a top-up. External calendars, actual provider delivery, payment settlement and live call timing remain unverified. The public widget and campaign paths need separate reservation coverage. Refund automation and concurrent payment approval testing remain outstanding.
