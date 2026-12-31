# Production stabilization & Android 1.4.0

Branch `fix/production-stabilization-v1.4` starts from merged PR #31 (`ba91dd6`). No real phone calls, real SMS/WhatsApp sends, paid AI requests, merges, or deployments were performed.

## Render snapshot (read-only `GET /health` & `/health/db`)

- Deployed revision on `https://jkr-api.onrender.com`: `595f9acd3b73029e105ac57cbaae63fa20818833` (PR #29; PRs #30/#31 were Android-only).
- Active production flags observed: `voice_transport=media_stream`, `configured_tts_provider=sarvam`, `effective_stt_mode=streaming`, `effective_tts_mode=streaming`, `effective_turn_detection_mode=hybrid`, `effective_barge_in_enabled=true`, `greeting_cache_enabled=true`, `short_turns_enabled=true`, `event_loop_max_lag_ms=2760.86`.
- `/health/db`: HTTP 200 healthy (`128.35 ms`, `pool_size=3`).

## Root causes found & fixed

### Phase 1 — Live AI call failure / silence (`services/api/app/live_providers`, `services/api/app/modules/live_call`)
- **CRITICAL (`sarvam_streaming_tts.py`)**: `_drained` stayed cleared permanently after errors, cancelled replies, empty cleaned text, or close; `send_text()` waited only `1.0s` (below measured ~4.5s `final` completion on `bulbul:v3`), non-int `code` crashed consumer, empty audio emitted `TTSFirstAudio`, and speaker names weren't normalized. Fixed all cases and added WS keepalive pings.
- **CRITICAL (`coordinator.py`, `tts_bridge.py`)**: `_units_by_mark` was populated only in `complete_generation()`, dropping mid-stream Twilio `mark` acks and making `interrupt_active_response()` skip `clear` (`audio_ms_sent == 0`). Registered chunks before enqueue and made `_apply_outcome()` idempotent.
- **HIGH (`tts_bridge.py`, `twilio_media_stream.py`, `session.py`)**: Dead TTS consumer caused 3.0s silent stalls (`is_alive` fast-fail); serialized `websocket.send_json()` with `send_lock` and epoch-aware `clear` draining; prevented `PLAYING -> IDLE` on first chunk ack; offloaded large PCM16 resampling via `to_thread`; guarded `rate > 0` and inbound `failed` status.
- **HIGH (`voice_worker_supervisor.py`, `config.py`)**: `jkr-api` auto-spawned a second uvicorn (`voice-worker`) inside the 0.1-CPU / 512MB Render free-tier container, driving the 2.76s event-loop lag. Gated auto-spawn behind `AUTO_START_VOICE_WORKER=true` (default `false` outside local dev).
- **HIGH (`streaming_bridge.py`, `transitional_bridge.py`)**: `expecting_confirmation` was never populated (2.9s dead air on yes/no/okay/avunu/haan); reset stale `_InterruptionCandidate`; raised `STT_SEND_AUDIO_TIMEOUT_SECONDS` to `5.0s`; failed fast on permanent HTTP `400/401/402/403/404` STT handshakes with `status_code` logging.
- **HIGH (`config.py`, `service.py`, `inbound.py`)**: Sanitized quoted/trailing-slash `PUBLIC_WEBHOOK_BASE_URL` (avoiding `wss://...//api/v1/...`); added `_release_failed_start()` so pre-dial/Twilio failures release wallet reservations; logged Twilio error code safely; mapped terminal inbound statuses and forwarded `CallDuration`.
- **MEDIUM (`cartesia_streaming_tts.py`, `cartesia_tts.py`, `sarvam_streaming_stt.py`)**: Fixed error-branch shadowing in Cartesia WS parser, clamped `speed` to `[0.6, 1.5]`, coerced non-int `status_code`, and skipped cancelled/empty text sends.

### Phase 2 & 3 — Multilingual voice, grounding & latency (`packages/conversation`, `tests/tools`)
- Removed bare substring false matches in `policy.py` and `objections.py` (`ha`/`no`/`rate`/`fee`/`vs`/`agent`/`dnc`), fixed `CAT_APPOINTMENT_DOUBTS` typo and corrupted `"వ్యस्त"` script, removed false cancellation/WhatsApp-sent claims, and added natural Telugu/Tenglish/Hindi/Hinglish/English conversational phrasing (gender-neutral Hindi, mixed-profile fallbacks, expanded quiet/short replies).
- Fixed `appointment_confirmation.py` `uncertain_fields` `str` vs `list[str]` bug and AM/PM ambiguity with `बजे`/`గంటలకు`; treated `check_availability(None)` as unverified and re-checked availability on confirm; avoided duplicate `create_human_callback`; fixed `"not_interested"` terminal outcome classification.
- Improved `_detect_language_switch()` (hoisted regexes, native-script English triggers before script check, tighter code-mixed -> English threshold); removed Telugu example leakage from English/Hindi prompts; fixed `formatter.py` `"no."` bug (`"yes or no."` -> `"yes or number"`), `spoken_values.py` (`Rs.`/`INR`), `speakable_chunker.py` (URLs, abbreviations, ellipses, `॥`, whitespace cuts), `rag.py` (`।॥`), `business_answers.py`.
- Performance/compatibility: `WeakKeyDictionary` per-loop `httpx` pool with 60s keepalive in `_shared_http.py` (closed on FastAPI shutdown); `max(max_tokens, 512)` and split-`<think>` tag handling in `streaming_llm.py` (`GROQ_STREAMING_MODEL` env override); skipped empty post-cleanup chunks in `streaming_response.py`; cleared `booking_pending_tool_receipt` only after `_execute_tool_calls` verifies receipt in `service.py`.

### Phase 4 & 6 — Native Android 1.4.0 (`apps/android`, `versionCode 5`)
- Added **top-bar Coins chip** (`CoinsTopBarChip`, `360dp`-safe, never fakes `0`, shows trial seconds hint when paid balance is 0) and **top-bar Profile avatar button** (`ProfileAvatarButton`).
- Added native **`ProfileScreen`** (initials avatar, name, email, role badge, wallet summary + Buy Coins CTA, workspace switcher, version `1.4.0`, typed-`DELETE` deletion dialog, sign-out confirmation).
- Added native **`WalletScreen` & `BuyCoinsScreen`** (live `/coins/tiers`, balance/trial/reserved/recharged/spent stats, verified UPI QR converted to genuine PNG from misnamed JPEG, copy UPI ID, `upi://pay` intent with safe fallback, Android Photo Picker with compression, 4–64 char UTR validation, `AtomicBoolean` double-submit lock, receipt confirmation screen, top-up history, transactions, owner-only reconcile).
- Hardened Google Sign-In (`GoogleSignInState`, `configureIdentity` SHA-1 normalization + `appinvite_service` fallback, honest UI status when `google-services.json` is missing, specific Credential Manager/Firebase errors). Kept 100% native Kotlin/Compose (no WebView/TWA) and no secrets/keystores committed.

### Phase 5 — Security, website, DB & deployment (`services/api`, `apps/web`, `packages/db`, `render.yaml`, `vercel.json`)
- **P0 CRITICAL**: Removed hardcoded `"123456"` universal OTP bypass in `services/api/app/modules/identity/service.py`.
- **P1 HIGH**: Fixed detached `auth.session.active_workspace_id` persistence in `identity/service.py` and `tenancy/router.py`; made `GET /workspaces/invitations/details` public (`platform_db`); tightened CORS regex (`jkr-calling(-[a-z0-9-]+)?\.vercel\.app`) and sanitized `unhandled_exception_handler` in `main.py`; changed supervisor call endpoints to `calls:transfer`/`calls:takeover`; enforced 5 MB limit, magic-byte validation, resolved path containment, `nosniff`, real `Content-Type`, and workspace `billing:view` access for payment screenshots; included `"dialing"`, `"ringing"`, and `started_at IS NULL` in `reconcile_stuck_calls`; separated live vs simulated metrics in `analytics/service.py`; added rate limiting & E.164 check on public widget endpoints; added `is_active` check on login OTP; allowed 10s clock-skew leeway in `firebase_auth.py`; added `ip.is_unspecified` in `security.py`; verified `campaign_id` in `list_attempts`; replaced hardcoded Fernet fallback & IST export in `operations/service.py`; verified `hmac.compare_digest` in WhatsApp webhook verification.
- Fixed 31 web files (widget API host `jkr-calling-api.onrender.com` → `jkr-api.onrender.com` + script origin + trial seconds display, fabricated analytics numbers removed, admin login redirect loop, CSV/ICS injection, payment proof MIME/size, hydration mismatch, Next 14 `searchParams`, test-lab rollback, honest latency labels).
- Fixed `packages/db/jkr_db/tools_engine.py` (`KnowledgeChunk.approval_state == "approved"` filter + `ContactTag.workspace_id`) and `session.py` (strip Neon `channel_binding=`).
- Updated `render.yaml` (`INTERNAL_SERVICE_TOKEN`, `WHATSAPP_WEBHOOK_SECRET`, explicit config keys; kept `ENABLE_LIVE_CALLS=false`) and `vercel.json` (`pnpm install --frozen-lockfile`).

## Offline verification results

- **Alembic + PostgreSQL 16 + pgvector (disposable local instance)**: `upgrade head` → `jkr_app` verified (`rolsuper=f, rolbypassrls=f, rolcreaterole=f, rolcreatedb=f`) → `downgrade 8d1c295e742b` → `upgrade head` passed.
- **Pytest (PG16, no local Redis server)**:
  - `packages/db/tests` + `packages/conversation/tests` + `services/api/tests`: initial run **1,154 passed, 3 skipped, 19 failed** (18 due solely to missing local Redis on `localhost:16379`; 1 Google auth expired-50s token failed against `leeway=60`, fixed to `leeway=10`).
  - Re-run `test_google_auth_live_e2e.py` + `test_security_and_stabilization.py` on PG16: **16 passed, 0 failed**.
  - `services/voice-worker/tests`: **25 passed**; `services/campaign-worker/tests`: **18 passed**; `services/intelligence-worker/tests`: **11 passed**.
  - Offline telephony stabilization run (Agent 1, no PG/Redis): **495 passed, 8 skipped, 0 failed**.
  - Offline conversation run (Agent 2, no PG): **324 passed, 0 failed**.
- **Web**: `@jkr/contracts` typecheck, `@jkr/sdk` typecheck, `web` typecheck, `web` lint (0 errors, 13 pre-existing warnings), `web` Node tests (**29 passed**), and Next.js 14.2.35 production build (39/39 static pages) all passed.
- **Android**: Static Kotlin/Gradle/XML/PNG checks passed locally. No JDK 17 / Android SDK installed locally; CI workflow `.github/workflows/android-review.yml` runs Gradle debug APK, release AAB, unit tests, lint, `apksigner`, and API 34 emulator tests on the PR (updated to upload both `app-debug.apk` and `app-release.aab`).

## Simulated latency benchmarks (NOT real telephone latency)

`tests/tools/benchmark_voice.py` & `benchmark_paths.py` (`n=40`, `seed=42`, synthetic `asyncio.sleep` delays):
- `[SIMULATED]` batch onset: `p50=8230.28 ms`, `p95=9410.09 ms`
- `[SIMULATED]` streaming onset: `p50=1745.21 ms`, `p95=2007.89 ms`
- `[SIMULATED]` prepared greeting: `p50=318.4 ms`, `p95=492.7 ms` (vs `1105.3 / 1481.6 ms` previous)
- `[MEASURED LOCAL CPU]` (`n=200`): chunker `3.3/4.3 µs`, formatter `15.9/19.5 µs`, policy `4.4/4.9 µs`, fast router `3.3/3.4 µs`, objections `89.9/100.4 µs`, language switch `3.3/4.4 µs`.

---

# Test Lab destination verification

Branch `fix/dynamic-testlab-number-verification` starts from merged PR #28 at dd979ed. See [diagnosis, migration, activation and acceptance](docs/TESTLAB_NUMBERS.md). Backend 408020a and responsive web/Android flow d82b1c2 add an opt-in workspace grant alongside exact administrator approval. No real SMS, calls, paid API requests, production changes or merge were performed.

- Migration 7bc612ae9031 passed local upgrade, downgrade, re-upgrade, fresh database and historical repair tests. The first full run exposed a repeat-create failure on a re-stamped schema. The migration now supports that case.
- Final local PostgreSQL/Redis suite passed 1,130 tests with seven warnings. Fake SMS and mocked HTTP covered the authorization regression, ownership checks, expiry, concurrency, resend, replay, tenant isolation, revocation, opt-out and empty wallet. Production provider delivery and the private Render list remain unverified.
- Next production build, TypeScript, 29 web tests and ESLint passed with 13 existing lint warnings. The offline browser fixture initially targeted the wrong origin. Correcting it to the same-origin SDK path yielded 75 passing layouts across five widths. Android debug APK, release bundle and lint passed with two warnings. APK v2 signature and AAB archive integrity passed. No physical device test was performed. Android uses the hosted Test Lab after web rollout.
- Keep TESTLAB_VERIFIED_NUMBERS_ENABLED=false until sender setup, allowed countries and SMS spend are approved. ENABLE_LIVE_CALLS is a separate switch. The historical V3 review below describes the earlier release.

# JKR Calling V3 review handoff

Branch `phase/jkr-business-intelligence-v3` builds on `ea95100` and includes the prior local booking work. [Draft PR #28](https://github.com/Hemanth18-12/JKR-Calling/pull/28) targets main. No merge, production release, live call, paid inference, real message, payment, number purchase or Play publication was performed. GitHub ran the configured Vercel preview. This is a partial implementation awaiting field verification.

## PR #28 release audit

- **1c9cf33** locks the Render build, restores the missing MinIO dependency tree, removes live-by-default dialing and rejects wildcard or malformed test destinations. The startup shell removes migration URL overrides before launching the API. **67a1f8c** enforces the no-batch policy after a failed TTS handshake, reports effective voice modes, removes sender and database details from health responses and repairs the stale intelligence test import.
- **Local release rehearsal** used a separate source snapshot, Python 3.12.16 (Blueprint pins 3.12.8), isolated PostgreSQL, pgvector 0.8.1 and Redis. An offline dependency sync initially lacked cached packages. Normal dependency installation and locked sync passed. Migrated from empty to 8d1c295e742b, then startup applied 0ba34bc791d1. Restart, API /health, /health/db and bundled worker /health passed on loopback. jkr_app had neither superuser nor BYPASSRLS and both widget tables forced RLS. After shutdown, downgrade to 8d1c295e742b and upgrade to head passed on the disposable database. Hosted Render and real data recovery remain unverified.
- **Local tests** passed 1,119 API/package/integration tests with 7 warnings, 25 voice, 18 campaign, 11 intelligence and 29 web tests. Intelligence initially failed collection because the shared helpers moved to jkr_db.pipeline. Two additional warm/cold mock WebSocket runs passed with the optional Silero environment. Offline Silero detected quiet speech across all five sample profiles and short yes/no, rejecting the noise and silence fixtures. The stock build lacks the optional model and runtime. No live latency result was obtained.
- **Mock providers** covered business profile validation, appointment receipt and collisions, consented one-time WhatsApp branch map, signed inbound routing, cached greetings and speech recovery. Carrier routing, template approval, delivery receipts, provider quality and handset latency remain unverified.
- **Artifacts** passed the local Vercel-configured Next production build, Android debug APK build and signature verification, release AAB build and archive integrity, and Android lint with two warnings (Gradle version and resource qualifier). No connected Android device was available for installation. No deployment, merge, live calls, messages or paid API usage. See [staging settings and rollback](docs/DEPLOYMENT_CHECKLIST.md) and [acceptance](docs/MANUAL_ACCEPTANCE_TESTS.md).

## Completed milestones

| Commits | Changes |
| --- | --- |
| 36cb505, 6ef3384, 9be4060 | Preserve ambiguous time and booking context, distinguish callbacks, use objective-specific openings and approved business answers, block inferred marketing and duplicate handoffs. |
| 43bf361, ec11cfb, 2b472ab | Parallel recognition and TTS setup, scoped optional greeting cache, interruption, session trace, optional local Silero and paired simulations. |
| 124067d, ca3b8ae, 4e234d1 | Versioned business facts and branches, CRM history, notes, stages, preferences, masked export and authorized CSV intake. |
| 1d0e60b, c092682, 8c743fb, e479335 | Restricted widget route migration, public URL validation, dedicated signed inbound routing, wallet admission and campaign simulation safeguards. |
| 3bb91bc | Use the selected agent in Test Lab and isolate simulated actions and billing. |
| 2bda7a9, cdfd86f, 22e380b | Owner rescheduling, scheduled reminders, consented booking updates and requested branch maps, optional post-commit Calendar and Sheets export. |
| a30cd18 | Android 1.1.0 review build, release and device verification guidance. |

## Earlier verification

- Final `python -m pytest -q packages tests services/api/tests` completed **1,112 passed, 0 failed, 7 warnings** in 23.02 seconds. Local PostgreSQL 16, pgvector 0.8.1 and Redis were isolated. The runtime role jkr_app had neither superuser nor bypass-RLS. Alembic upgraded from 8d1c295e742b to 0ba34bc791d1 with a separate migration connection. Coverage includes five profiles, receipt and slot conflicts, interruptions, signed inbound routing, restricted widget access, local mock delivery, deferred export and wallet safeguards.
- Separate workers passed **25 voice** and **18 campaign** tests. Web Node passed **29**. TypeScript and Next production build passed. ESLint reported **13 warnings** for image elements and hook dependencies. On a30cd18 all eleven PR checks passed including Vercel preview.
- `tests/e2e/offline-layout.cjs` visited 15 routes at 360, 390, 768, 1024 and 1440 pixels using Chrome, local fixtures and blocked external requests. **75 layouts** passed route, width and uncaught-error checks. Additional interactions included the business form, appointment time change dialog, signup navigation, wallet credit display and empty transcript/recording state. Screenshots are in the sibling `JKR-v3-screens` directory. This excludes the legacy signup-through-campaign scenario, real sign-in, full visual accessibility review and submission to production services.
- Android offline Gradle assembleDebug, lintDebug and bundleRelease succeeded with all 84 tasks rerun. APK v2 signature verified. Debug artifact `apps/android/app/build/outputs/apk/debug/app-debug.apk` and unsigned release artifact `apps/android/app/build/outputs/bundle/release/app-release.aab` are local. Lint reported **0 errors, 2 warnings** for Gradle age and the v26 icon qualifier. ADB listed no devices. Installation, cold launch, OAuth, browser behavior and Digital Asset Links remain unverified. The TWA loads its configured web origin. Use the staging override in [Android instructions](apps/android/README.md).
- Resolved test failures included two SQLite timestamp comparisons after slot protection, a missing pytest import in the interruption test, and Android resource linking after an icon folder move. Restored the v26 resource path. No test assertions were removed to obtain these results.

## Latency decision

Reported English batch totals were 12.194 and 15.930 seconds. The last streaming report had 1.824 seconds recognition, 1.874 seconds generation and about seven seconds initial silence. Provider traces were unavailable. Forty simulations per scenario gave batch median/p95 8.54/9.29 seconds, previous and current ordinary streaming 1.63/2.10, published facts 0.96/1.20 and bookings 1.20/1.48. Prepared greeting median/p95 was 0.32/0.49 versus 1.11/1.48 previously. Slower finalization reached 3.00/3.45 seconds, missing the goal. Real phone onset remains unverified. The local mock WebSocket median improved slightly while p95 increased. See [measurement details](docs/VOICE_PERFORMANCE.md).

## Current gates and remaining work

- Review [configuration and pricing](docs/PROVIDER_CONFIGURATION.md), [deployment and rollback](docs/DEPLOYMENT_CHECKLIST.md), [business onboarding](docs/BUSINESS_ONBOARDING.md), [inbound routes](docs/INBOUND_CALLING.md), [WhatsApp setup](docs/WHATSAPP_SETUP.md) and [acceptance steps](docs/MANUAL_ACCEPTANCE_TESTS.md).
- Prioritize real Telugu-English transcription and handset onset under approved conditions. Startup, recognition accuracy, actual routing, warm and cold timing, regional limits and data terms require live evidence. General personalized speech caching remains disabled. Interrupted sessions can lose diagnostics. There is no verified diagnosis of the historical WhatsApp failure.
- Paid campaign launch stays blocked. Callback requests create a staff work item. Live transfer, missed-call recovery, voicemail, verified history disclosure, staff and branch calendars, holidays, capacity, external availability and bidirectional changes remain incomplete. Linked external bookings require manual reconciliation.
- Further work includes reviewed document-to-fact extraction, stock verification, multichannel catalogue and offer delivery, full funnel analytics, automated payment refunds, missing-callback reconciliation, deletion operations, device tests and Play review. Billing conversion and previous paid balances were preserved.

---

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

## Account 3 verification and handoff

[Draft PR #27](https://github.com/Hemanth18-12/JKR-Calling/pull/27) uses `phase/frontend-android-v2` against main at `c5039cb`. PRs #24 and #25 were already merged through #26. This branch is for review. No production deployment, live calls, paid inference, real payment or WhatsApp send was performed.

### Changes

- `385960e` adds speech deadlines and circuit protection, optional Groq STT and streaming LLM, interruption safeguards, timing and a local benchmark. Existing Record and Media Streams transports remain available.
- `92a0b9e` tightens appointment and callback intent, exact-slot confirmation, widget reservation and settlement, campaign dispatch safeguards and payment concurrency checks. `942b685` isolates provider and database fixtures.
- `73c0915` adds the Android Trusted Web Activity, launch shortcuts, signing configuration and authenticated account deletion requests. Migration `8d1c295e742b` stores the first request timestamp. Operators must review and execute deletion. See [Android build instructions](apps/android/README.md) and [Play review](apps/android/PLAY_REVIEW.md).
- `d30f60b` updates the landing page, agent setup, navigation, appointments and wallet. `03e2412` exposes input failures and timings, separates pure and mixed STT modes and batches STT metric writes with turn persistence.
- `658c9c8` preserves widget language profiles, removes invented clinic claims, adds endpoint and first-token display and exercises the queued WhatsApp worker and historical migrations. `cc299c5` upgrades the Android build plugin and compile SDK for AndroidX Browser. `2fb099a` adds backup exclusions and themed launcher artwork.

### Voice investigation and latency

The supplied English call had five recognized customer inputs and a 12,194 ms backend total. The listed retrieval, STT, LLM and TTS figures sum to 8,474 ms. The 3,720 ms arithmetic difference cannot be assigned to a single stage. Independently averaged stages can have different sample counts. Turn processing also includes extraction, persistence, scheduling, Redis and deferred response handling. The Telugu-English call had two recognition failures and no transcript. Its 7,507 ms total includes 1,095 ms retrieval and 3,966 ms synthesis. Neither a missing STT duration nor a failed transcript establishes the provider's root cause.

The selected language profile stays in conversation state. Mixed Telugu and Hindi map to `te-IN` and `hi-IN` on the wire with `codemix`. Pure Telugu, Hindi and English use `transcribe`. Realtime speech uses decoded mono 8 kHz linear16 from Twilio μ-law. Batch prepares mono 16 kHz WAV. The Sarvam realtime socket receives base64 audio_input events. Partial text is plain transcription. The final receives the requested mode. Rejections, timeout, empty text, missing audio and silence need separate diagnostics. Check the HTTP status, failure class, requested language, audio level and duration for each failed turn before changing provider. No original failed-call audio or provider trace was available for replay.

The speech budget is six seconds, with a 2.5-second primary limit when an alternate is available. These are recovery ceilings. Use one fallback, avoid speculative parallel requests and reconcile ambiguous submissions. Streaming starts synthesis on speakable chunks. Track speech-end evidence, endpoint commitment, STT finalization, LLM first token, first speakable chunk, first synthesis audio, outbound media and mark round-trip. A mark after a clear can acknowledge discarded audio. The handset remains the reference for audible onset.

| Local measurement | p50 | p95 |
| --- | ---: | ---: |
| Simulated batch onset | 8,230.37 ms | 9,410.11 ms |
| Simulated streaming onset | 1,746.68 ms | 2,008.12 ms |
| Offline WebSocket commit to first outbound media | 6.2 ms | 9.3 ms |

Run `python tests/tools/benchmark_voice.py` with the workspace packages installed. Forty seeded paired trials use real timers and the response assembler. Batch delays approximate the reported English figures. The streaming model assumes persistent connections, 350–750 ms for final recognition, 250–650 ms extraction, 150–450 ms to first phrase and 180–550 ms for first audio overlapping later tokens. Those are assumptions. The separate 20-run integration measurement uses local PostgreSQL, Redis, WebSocket state machines and immediate provider doubles. It excludes endpoint delay, provider processing, network transit and playback. Nearest-rank p95 excludes one 45.4 ms outlier. All 20 runs produced exactly one customer turn and assistant reply. The 1–2 second onset and p95 under three seconds remain live acceptance targets.

Silero ONNX on local synthetic 8 kHz samples gave near-1 peak scores on all five profiles at 2.5% amplitude where EnergyVAD missed speech. Yes and no peaked at 0.999 and 0.994. White noise peaked at 0.257 and triggered the energy detector. Silero used about 1.4 ms CPU per second of audio versus 0.016 ms for energy detection. Whole-process peak RSS was 95,453,184 bytes. Keep EnergyVAD as default until more real noise, quiet speech and competing voices are tested. Detection scores cannot establish transcription quality.

### Local verification

- `python -m pytest -q packages tests services/api/tests` with isolated PostgreSQL 16, Redis and disposable migration admin URL passed **980 tests, zero failures, seven warnings**. The runtime `jkr_app` role had neither superuser nor bypass-RLS privileges. Fresh, legacy and repair migrations passed. The suite included five Google login cases, wallet and concurrent approvals, appointment conflicts, consent, signed delivery callbacks, interruption, replay and provider failures.
- Separate voice worker **24 passed**, campaign worker **15 passed** and web Node **28 passed**. Next production build and type checking passed. Web lint reported 13 warnings. The local build used the Vercel build command and local API origin. No hosted preview was used for validation.
- Chrome and Playwright checked **26 page layouts** at 390 and 1440 px using a local mock API and blocked external requests. Landing, signup, dashboard, agents, creation, Test Lab, empty call detail, knowledge, appointments, wallet, calls, integrations and account deletion loaded without horizontal overflow or uncaught errors. The test checked signup navigation, 120 remaining seconds and no invented recording in an empty call. Screenshots are in the sibling `JKR-web-screens` directory. The older signup-to-campaign browser scenario requires an OTP-aware fixture and was outside this browser run.
- Earlier suite runs exposed stale event loops, shared speech circuits, outdated short-utterance expectations, secure cookies tested over HTTP, reused Google identities and rate buckets, missing SQLite fixture tables and lock functions, and outdated migration and notification fixtures. The expanded run initially had eight failures and three skipped migration cases. With disposable admin migration tests enabled, five failures remained, then one. The final count above includes those cases. A browser fixture initially returned arrays for wallet and usage objects, causing two billing errors. Correcting the fixture resolved them.

### Android artifacts

JDK 17, SDK Platform 36 and Build Tools 35.0.0 built the [debug APK](apps/android/app/build/outputs/apk/debug/app-debug.apk) and [unsigned AAB](apps/android/app/build/outputs/bundle/release/app-release.aab) locally. Build outputs are ignored by Git. Run `./gradlew :app:assembleDebug :app:lintDebug :app:bundleRelease` in `apps/android`. APK v2 signature verification passed for `ai.jkr.calling.debug`, min SDK 26 and target SDK 35. The AAB passed archive integrity checks. No signing keys were supplied for the release.

The initial build failed on AndroidX Browser's SDK 36 requirement. Moving the adaptive icon to an unqualified folder caused a resource-link failure. Restoring the v26 folder fixed it. Final lint reported zero errors and three warnings covering Gradle age, legacy backup declarations and the v26 qualifier. ADB found no attached device or emulator. Installation, OAuth, site ownership verification, device navigation, keyboard behavior and network recovery still require device testing. The browser launcher defaults to the existing web origin. Use the staging origin override in the Android instructions for isolated testing.

### Staging configuration and rollback

Use a restricted runtime `DATABASE_URL` and separate migration-only `MIGRATIONS_DATABASE_URL_SYNC`. Apply migrations before starting the API. Render requires `APP_ENV`, `REDIS_URL`, `SESSION_SECRET`, `CSRF_SECRET`, `CREDENTIALS_ENCRYPTION_KEY`, `API_BASE_URL`, `PUBLIC_WEBHOOK_BASE_URL`, `APP_BASE_URL`, `FIREBASE_PROJECT_ID` and the configured email sender. Keep `ENABLE_LIVE_CALLS=false` until authorized. For a bounded manual test configure `AUTHORIZED_TEST_NUMBERS`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`, `SARVAM_API_KEY`, `SARVAM_TTS_API_KEY`, `TTS_PROVIDER` and `OPENAI_API_KEY`. Cartesia requires its API key and compatible voice. Retain the existing server-side secret store.

Vercel uses `API_BASE_URL`, `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_APP_ENV` and `NEXT_PUBLIC_FIREBASE_` variables ending in `API_KEY`, `AUTH_DOMAIN`, `PROJECT_ID`, `APP_ID`, `MESSAGING_SENDER_ID` and `STORAGE_BUCKET`. Match Firebase's authorized origins and the backend project. Keep private credentials server-side.

For a staging comparison use `TWILIO_VOICE_TRANSPORT=media_stream`, `STT_MODE=streaming`, `STT_STREAM_FAILURE_POLICY=batch_next_turn`, `TTS_MODE=streaming`, `LLM_RESPONSE_MODE=streaming`, `TURN_DETECTION_MODE=hybrid`, `LOCAL_VAD_ENABLED=true`, `BARGE_IN_ENABLED=true` and `SARVAM_REALTIME_V4_ENABLED=true`. Test `VOICE_SHORT_TURNS_ENABLED=true` separately. Optional `GROQ_API_KEY` with `GROQ_STT_FALLBACK_ENABLED=true` selects `GROQ_STT_MODEL=whisper-large-v3-turbo` or `whisper-large-v3`. Independently enable `GROQ_STREAMING_LLM_ENABLED=true` for GPT-OSS 20B low reasoning. Keep OpenAI for extraction. Check the actual account's quotas and retention terms before routing customer data. Groq's developer table lists 100 MB audio, 400 requests/minute for Turbo, 300 for full V3 and 1,000 for GPT-OSS 20B. Usage is metered. Both Whisper variants and reasoning suppression were tested with mock responses. Real multilingual accuracy and tool quality remain open. See [Groq models](https://console.groq.com/docs/models), [data handling](https://console.groq.com/docs/your-data), [reasoning](https://console.groq.com/docs/reasoning), [Sarvam realtime](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming), [Sarvam synthesis](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket), [Silero](https://github.com/snakers4/silero-vad) and [Twilio media](https://www.twilio.com/docs/voice/media-streams/websocket-messages).

To roll back, stop new calls, let active reservations settle, restore `TWILIO_VOICE_TRANSPORT=record`, `STT_MODE=batch`, `TTS_MODE=batch`, `LLM_RESPONSE_MODE=complete`, `TURN_DETECTION_MODE=provider` and turn off experimental flags and both Groq switches. Retain wallet and deletion records. Enable `APPOINTMENT_WHATSAPP_ENABLED` only after configuring `TWILIO_WHATSAPP_FROM`, the three `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_` language suffixes EN, TE and HI, verified callbacks and opt-in.

### Remaining work and manual acceptance

Campaign dispatch remains mock-only. Public widget lookup can fail closed under restricted RLS. Verify abandoned reservation reconciliation, external calendar availability, refunds and post-call analytics and archival before rollout. The internal calendar is authoritative. External synchronization and refund automation need separate operational validation. Confirm privacy disclosures and establish deletion processing before Play submission.

1. On staging, use one authorized number and a verified new account. Check the 120-second grant, repeated sign-in, second workspace, reservation and release. Leave messaging and payments disabled.
2. Start with a short Telugu-English call. Ask a product question, give a quiet yes or no, interrupt the reply and inspect each input diagnostic. Stop if recognition fails. Compare a short English call with the same setup.
3. Check pure Telugu, Hindi and Hindi-English separately. Ask an unexpected question, say “No, nothing,” then request an appointment. Verify clarification of ambiguous times, explicit confirmation and the exact committed receipt. Request a callback separately. Check greeting interruption and mid-call language switching.
4. Measure customer speech end to first audible reply on the handset. Keep each profile and transport separate. A short smoke test can expose failures. Collect enough independent turns before estimating live p95.
