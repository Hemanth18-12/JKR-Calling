# JKR Calling V5 final verification

2 January 2027 · [Draft PR #45](https://github.com/Hemanth18-12/JKR-Calling/pull/45) · `fix/v5-final-production-verification` from `6c98d0c`

**Release decision — hold production.** Review the code and test an aligned staging deployment before merging. The public API is one merged PR behind the website's production deployment record. The changes are on the branch only. No real calls, outbound messages, paid provider probes, customer appointments, transfers, production wallet writes, merges or production deployments were made.

## Deployment evidence

| Check | Result | Evidence and limits |
|---|---|---|
| Repository | PASS | Fetched main at #44 (`6c98d0c`), including #43 (`7d4029e`) and the earlier #41 work. Existing untracked guide files and local environment files were left alone. |
| Website | LIVE VERIFIED | [Public page](https://jkr-calling.vercel.app) returned HTTP 200 with the JKR AI Calling title. GitHub recorded a successful Vercel production deployment 9019241784 for #44. The HTML did not independently identify an alias SHA. |
| Render revision | FAILED | [Latest visible live deployment](https://dashboard.render.com/web/srv-d9v06n2jobas73bv2mjg/deploys/dep-dcs6juqfngtc73evv170) and two [health](https://jkr-api.onrender.com/health) reads identified #43 at `7d4029e7d24f2320c55e4c6284ba2e266622ccd5`. No newer #44 deployment was visible. Check deploy branch, filters and auto-deploy policy before authorizing a release. The reason for drift is unknown. |
| Production health | LIVE VERIFIED | HTTP 200 from both health routes. [DB health](https://jkr-api.onrender.com/health/db) reported healthy, query around 12.4 ms. One API health fetch took 39.81 seconds. Render warns of idle spin-up on this plan. The observation alone cannot explain stalled sign-ins. |
| Production operations | BLOCKED | Visible deploy log showed successful build, PostgreSQL Alembic context and completed application startup without a visible traceback. No exact live revision, live Redis ping, notification-worker heartbeat or comprehensive recent runtime error history was available in that evidence. No inference from a green deployment. |
| Voice | LIVE VERIFIED | Health configuration showed media_stream, streaming STT and TTS, hybrid endpointing, barge-in and greeting cache enabled, short turns disabled and Sarvam TTS configured. Sarvam, Cartesia, Inworld and OpenAI TTS circuits were closed with no last HTTP status. This verifies settings only. Quota, STT accuracy, cache hit rate and provider operation remain unknown. |
| Local startup | PASS | Locked API and voice-worker dependencies synced offline with --no-dev. Ran the Render Alembic upgrade and Uvicorn sequence in test mode on loopback, both health routes healthy. PostgreSQL 16 with pgvector reached `4bc39a338add`, jkr_app had neither superuser nor BYPASSRLS. Isolated Redis returned PONG. No schema change in this PR. |

## Regression results

| Suite | Passed |
|---|---:|
| Conversation | 606 |
| Database | 130 |
| API including booking, payment, security and WhatsApp | 837 |
| Voice worker | 25 |
| Campaign worker | 18 |
| Intelligence worker | 11 |
| Web unit | 43 |
| Android unit | 16 |
| Android instrumentation | 19 |
| Playwright signup through campaign dry run | 1 |
| **Total** | **1,706** |

Zero final failures or skips in the counted runs. The API emitted eight warnings including audioop and framework deprecations. The 37 targeted payment tests, browser checkpoints, repeat runs, main baseline, benchmarks and CI reruns are excluded from the sum. The [checks tab](https://github.com/Hemanth18-12/JKR-Calling/pull/45/checks) tracks each push. All 15 GitHub and Vercel checks passed on bdb1d53 and again on [8e0a3b7](https://github.com/Hemanth18-12/JKR-Calling/actions/runs/53274474489), the last code commit, including the extra expiry test. The full-stack Playwright test ran locally.

## Conversation findings and changes

- The service topic pattern expected “what” immediately followed by an optional determiner and a category. “What **are** your services?” failed to match, leaving the interest-stage fallback in control after permission. No standalone patch file was available. The supplied diff was reconstructed, checked with `git apply --check` and applied. Across the ten requested questions, three punctuation forms and two modes, main failed 30/60. The supplied change alone failed 12/60, missing “dental” and “explain”. The expanded deterministic matcher passed 60/60 in legacy and fast modes together. It reads the published catalogue and limits simple lists to three examples unless asked for the full list.
- Exact published fact labels can answer direct definition questions. The root canal explanation in the replay comes from a fictional approved entry. No diagnosis or inferred discount was supplied. Updated call-purpose and unrelated-question handling. Indic vowel marks split word matches for price rows, so full published labels take priority.
- The Telugu correction ending in మార్చండి was classified as a generic rescheduling objection. Two profiles retained 5 PM in early replays. Explicit time replacement during scheduling now wins. Noisy recognition annotations could overwrite 6 PM with 5 PM, and punctuation hid standalone initialisms. Such inputs retain the understood details, revoke stale authorization and prompt for clarification. Pauses and final goodbyes also have regression coverage.
- The four supplied form examples could travel through older profiles and branch snapshots. The code rejects these strings at publication and filters them from the call profile, including URL-encoded text. Notification construction rejects affected content. A unique published branch can supply a validated phone along with its address and allowed Google Maps URL. This filter cannot authenticate arbitrary operator-entered facts. Review the published profile and free-form documents before use.

### V5 behavior coverage

| Behaviors | Automated evidence | Limits |
|---|---|---|
| 1–4 Listening, interruption, turn-taking, adaptive endpoint | Energy VAD, TurnManager partial/final signals, gap and duplicate frames, overlapping speech, clear, generation cancellation and stale queue replay tests | Synthetic audio and fake providers |
| 5–8 Noise, echo, confidence, short answers | Quiet and constant vs modulated signals, digital silence, transcript overlap with playback, missing/low confidence, short English and Indic utterances | Transcript overlap is a heuristic. Acoustic echo cancellation and real recognition accuracy are unmeasured. |
| 9–13 Memory, persistent intent, corrections, calendar and language | Five committed replays, explicit IST and dotted p.m., weekday then time, “Actually tomorrow”, negative responses and repeated affirmatives | Scripted recognition and a pinned conversational clock |
| 14–17 Confusion, clarification, brevity, patience | “IBM AESB.”, mixed 5 PM recognition annotation, both pause phrases, missing fields, clipped catalogue and fresh recap | Curated examples only |
| 18–20 Business focus, closing, honest confirmation | Published questions, unrelated Prime Minister redirect, final thanks, failed/disabled booking, exact receipt, idempotent retry and slot conflict coverage | No external calendar or handset |

### Appointment evidence

The real `process_known_transcript_turn` bridge handled 17 customer turns per profile with a fictional published Aaha Dental Care fixture. The actual operator profile was unavailable. All names, schedules, amounts and addresses below are synthetic. Each test pinned the conversation to the preceding Saturday and resolved the next future Sunday in Asia/Kolkata. No callback or earlier booking was created. The fee question invalidated the pending confirmation. Resuming produced a fresh 6 PM recap. The tool checked the local schedule and persisted a single booking per workspace. A new transaction compared the appointment ID and slot with the tool receipt before accepting the confirmation output. Each also created one matching notification task. All fixture workspaces were cleaned up.

The receipt response already requests call closure. The final goodbye was injected as an additional test turn to exercise closing behavior. A real transport may disconnect after the receipt without receiving that last turn.

| Language | Local appointment receipt | Confirmed slot |
|---|---|---|
| en-IN | `3c91a5a7-e4cd-4446-9b82-a5603249fc17` | 2027-01-03T18:00:00+05:30 (12:30 UTC) |
| te-IN | `237a7f1c-868a-4a0e-93c9-91cfb1242629` | 2027-01-03T18:00:00+05:30 (12:30 UTC) |
| te-en-IN | `56314529-a424-4247-a19c-53833e54c9fb` | 2027-01-03T18:00:00+05:30 (12:30 UTC) |
| hi-IN | `769f42a4-a084-45e2-80ec-a221cc0f7e34` | 2027-01-03T18:00:00+05:30 (12:30 UTC) |
| hi-en-IN | `e154983c-7672-41d3-9801-1f116e39c8f7` | 2027-01-03T18:00:00+05:30 (12:30 UTC) |

## WhatsApp

**MOCK VERIFIED** for application behavior. **BLOCKED** for live delivery. Zero real submissions, no Twilio Message SID and no delivery receipt. The worker re-checks the tenant, task, recipient, consent, status, stored slot and expiration after claiming. Tests exercised awaiting consent, wrong workspace, repeated submit, changed and cancelled slots, appointment expiry after claim, mock-only mode, rate limiting, ambiguous timeout, invalid SID, terminal/duplicate callbacks, signature binding and rejection of a different message SID. A separate consented fixture submitted once to a mock dispatcher. The tests check the saved branch despite a subsequent selection change, address, map, contact phone, localized date/time, customer, business and booking reference. The replay did not select a doctor or service and there is no dedicated selection on the stored appointment. Free-form notes are not a verified selection.

The API starts the worker when `APPOINTMENT_WHATSAPP_ENABLED` is true and it requires `WHATSAPP_PROVIDER=twilio`. Status callbacks use `/api/v1/appointments/whatsapp/status/{workspace_id}/{task_id}` under `PUBLIC_WEBHOOK_BASE_URL`. Only delivered/read counts as delivered. A queued, accepted, submitted or sent message is insufficient.

The service's environment page listed the following names. No values were extracted. Existence alone does not prove enablement, fresh enrollment or a valid secret.

- `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `WHATSAPP_PROVIDER`, `TWILIO_WHATSAPP_FROM`, `TWILIO_WHATSAPP_SANDBOX_RECIPIENT`, `TWILIO_WHATSAPP_SANDBOX_JOINED_AT`, `APPOINTMENT_WHATSAPP_ENABLED`, `PUBLIC_WEBHOOK_BASE_URL`.
- `DATABASE_URL`, `REDIS_URL`, `ENABLE_LIVE_CALLS`, `STT_MODE`, `TTS_MODE`, `LLM_RESPONSE_MODE`, `VOICE_GREETING_CACHE_ENABLED`, `SARVAM_API_KEY`, `SARVAM_TTS_API_KEY`, `GROQ_API_KEY`, `CARTESIA_API_KEY`, `FIREBASE_PROJECT_ID`.

**No new required environment variables for this fix.** These conditional template names were absent from the visible service list. Check linked groups privately. Supply only approved templates for the intended sender, action and language.

- `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID`, `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN`, `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE`, `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_HI`
- `TWILIO_WHATSAPP_APPOINTMENT_RESCHEDULED_CONTENT_SID`, `TWILIO_WHATSAPP_APPOINTMENT_RESCHEDULED_CONTENT_SID_EN`, `TWILIO_WHATSAPP_APPOINTMENT_RESCHEDULED_CONTENT_SID_TE`, `TWILIO_WHATSAPP_APPOINTMENT_RESCHEDULED_CONTENT_SID_HI`
- `TWILIO_WHATSAPP_APPOINTMENT_CANCELLED_CONTENT_SID`, `TWILIO_WHATSAPP_APPOINTMENT_CANCELLED_CONTENT_SID_EN`, `TWILIO_WHATSAPP_APPOINTMENT_CANCELLED_CONTENT_SID_TE`, `TWILIO_WHATSAPP_APPOINTMENT_CANCELLED_CONTENT_SID_HI`
- `TWILIO_WHATSAPP_APPOINTMENT_REMINDER_CONTENT_SID`, `TWILIO_WHATSAPP_APPOINTMENT_REMINDER_CONTENT_SID_EN`, `TWILIO_WHATSAPP_APPOINTMENT_REMINDER_CONTENT_SID_TE`, `TWILIO_WHATSAPP_APPOINTMENT_REMINDER_CONTENT_SID_HI`

- `TWILIO_WHATSAPP_LOCATION_CONTENT_SID_EN`, `TWILIO_WHATSAPP_LOCATION_CONTENT_SID_TE`, `TWILIO_WHATSAPP_LOCATION_CONTENT_SID_HI`
- `TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID`

The application checks a timezone-aware Sandbox join less than three days old for the configured recipient and applies a separate 24-hour session check. Current membership, messaging window or approved template, sender, balance, recorded opt-in and an isolated appointment with genuinely verified location could not all be established. No authorized open WhatsApp conversation was available for inspection. Never send the fictional replay or bypass mock protection.

## Payment and wallet verification

- Isolated PostgreSQL 16 (migrated to 4bc39a338add) and Redis on loopback. Exercised FastAPI identity/coin routes via ASGI transport using newly provisioned test accounts, native password/session authentication, a temporary admin allowlist email, a synthetic random one-pixel PNG, and a mocked post-commit alert. No real transfer, message, refund, credit or production wallet interaction.
- Initial red tests (5 failures) reproduced ignored forged fields (server amounts always came from the tier), concurrent duplicate pending requests, stale unanswered timeouts exceeding the 24-character reason column, a 300-second charge for an outbound greeting alone, and 300 seconds charged despite only 17 seconds of evidenced exchange. All five passed after fixes. Additional test-isolation fix uses a fresh reviewer identity every run.
- Reject forged price/status/coin fields, truncated image containers, internal whitespace in references and repeated proofs. Transaction locks cover normalized UTR and exact image bytes. Only an exact pending replay by the same owner in the same workspace returns the original request. Existing UUID-only proofs remain readable, but their earlier image content is not fingerprinted. Re-encoding or modifying images can produce a new fingerprint. Container checks do not establish that the contents are genuine. No schema or tier changes.
- Billing now limits stale outbound charges to the last evidenced customer turn (same principle as inbound), capped at the existing limit. Greeting-only and unanswered stale calls release reservations at zero. Normal callbacks, trial and pricing rules are unchanged.
- Targeted rerun: 37 passed, 0 failed, 0 skipped, 3 warnings across test_payment_acceptance, test_welcome_trial, test_coins_billing_correctness, test_security_and_stabilization and test_whatsapp_approvals_and_db_health. These overlap the broader API count. Covers login/relogin, trial once across workspaces, customer permission and admin access, pending/history visibility, proof inspection, duplicate UTR across workspaces, duplicate proof, invalid/oversized image, forged status/coins/price, four concurrent approvals (one 850-coin credit for the ₹250 tier), rejection, retries, trial/paid usage, balance floor, concurrent reservations, failed/unanswered/cancelled calls and ledger checks. Set JKR_TEST_REDIS_URL to the isolated loopback Redis URL alongside JKR_TEST_DATABASE_URL and DATABASE_URL to exercise real rate counters in this test.
- Decoded both web QR assets and the Android PNG locally with CoreImage. Each contained one UPI payment QR matching both clients’ configured payee, without a fixed amount. API tiers matched ₹100/300, ₹250/850 and ₹400/1350. Verify the actual bank-side recipient, amount, reference and successful settlement independently before any manual approval. No merchant ownership, real settlement, refund or real account balance was verified. Payment proof files still rely on configured filesystem persistence. Verify retention across Render restarts.

## Website verification

- **PASS** Local production build (Next.js 14.2.35), TypeScript, 43/43 Node web tests (3 new deadline tests), Next lint (0 errors, 13 warnings).
- **MOCK VERIFIED** Local Chrome via Playwright on the optimized web build with localhost API fixtures. All 160 navigation, response, viewport and page-error checks passed (46 routes each at 360 and 1440 pixels, 17 routes each at 390, 412, 768 and 1024). Covered landing and signup, customer login, dashboard, agent creation, Business edit, Test Lab number consent, invalid OTP, verified destination and removal, mock start/end at phone and desktop widths, Incoming Calls, contacts, knowledge, call history and missing transcript, appointment reschedule UI, queued WhatsApp status, wallet and more. This confirms rendering and selected interactions only.
- **MOCK VERIFIED** One additional Playwright workflow with 7 checkpoints passed through a local API and the Next same-origin rewrite. Stalled login recovery, customer cookie persistence across reload, draft submission and approved knowledge display, contact creation, populated transcript/diagnostics, pending wallet history, admin-route denial, logout cookie removal, admin OTP and one synthetic approval. The initial harness lacked usage data and filled a segmented OTP as one field. Corrected both fixtures and reran to completion. No production records or credentials used.
- **Confirmed defect and fix** The 10-second warning never canceled an unresolved Google credential or HTTP request. Simulated a stalled popup, login/signup Google verification, redirect verification and password-based login, registration and admin login. Before the change all seven remained disabled after 160 virtual seconds. All seven recovered with an error after adding a 60-second HTTP deadline, 120-second popup allowance, fetch cancellation and late-result suppression. No automatic retries. These test bounds do not establish the cause or frequency of production cold starts. A separately built disposable local copy with a Firebase stub passed four success cases (popup and redirect on login and signup, local HTTP-only session cookie and dashboard reload). Real Google authorization, production cookies and production cold-start recovery remain unverified.
- **Confirmed defect and fix** A populated widget page rendered different script origins on server and browser, reproducing React hydration errors 425/418/423 on a local origin. The first browser render now uses the same origin as SSR and resolves the actual preview origin after mounting. Loopback widget examples use the local API. Responsive suite passed after fixing.
- Commits c19a44f and 81d4c3b. Run the two scripts sequentially with a local Next build and server bound to 127.0.0.1:18981 and API_BASE_URL, NEXT_PUBLIC_API_BASE_URL and NEXT_PUBLIC_API_URL pointing to http://127.0.0.1:18980 at build and startup. From the repo root use CHROME_BIN pointing to local Chrome, JKR_SCREEN_DIR pointing to a temporary directory, then run node tests/e2e/offline-layout.cjs and node tests/e2e/offline-workflows.cjs.

**PASS** for one additional Chrome Playwright test with real Next.js, FastAPI, PostgreSQL and Redis on loopback. The old demo failed on the ambiguous Password selector. It also assumed an email domain that rejects mail, no OTP, manual workspace setup and earlier agent and knowledge controls. Updated the test to verify the real OTP challenge via local mail capture, automatic workspace creation, draft and publish, paste and approve knowledge, add a contact, record consent and evaluate the campaign dry run. No campaign was started.

To repeat the full-stack browser test, use an isolated environment with no provider keys, the Python workspace packages on PYTHONPATH, and the migrated loopback services described below. Set `JKR_TEST_DATABASE_URL` and `JKR_TEST_REDIS_URL` to those disposable services using IP literals. Export `JKR_E2E_INBOX` as a fresh mode-0700 temporary directory shared by the two test processes. Run `python tests/e2e/local_api.py` in one shell and the Next production server with the loopback build configuration above in another. Set `E2E_BASE_URL=http://127.0.0.1:18981`, optionally set `CHROME_BIN` to the local Chrome executable, then run `pnpm exec playwright test` from tests/e2e. Stop both processes and dispose of the test database and inbox after the run. The helper captures only synthetic .demo signup mail. Never expose this test service publicly.

## Android verification

- **PASS** • Native Compose 2.0.0, version code 7. Android source is unchanged between the V4 revision and main at 6c98d0c. No production mobile logic, provider, signing identity, permissions or UI changes in this work. The test changes in f79e637 extend lifecycle, recovery, agent and booking coverage.
- **PASS** • Fresh [Android review workflow, main 6c98d0c](https://github.com/Hemanth18-12/JKR-Calling/actions/runs/53265242719) ran on GitHub using JDK 17. Debug APK assembled, 14 ContractTest + 2 ParityTest passed with 0 failures, errors or skips. Android lint passed its configured gate. Release AAB assembled and passed ZIP integrity verification. APK signature verified using v2. 17 instrumentation tests completed successfully on an Android 14 API 34 emulator. This is the main baseline, separate from the expanded PR suite.
- **MOCK VERIFIED** • Real native Activity startup, welcome tour, sign-in UI, dashboard, Test Lab consent and balance gating, transcript, follow-up, back navigation, wallet/top-up, token-exchange recovery, account mismatch, cancelled Google prompt and expired-session handling. Backend tests use synthetic responses. Neither device OAuth nor live payments were exercised. Splash resources exist but no visual frame-by-frame splash assessment was performed.
- **PASS** • Independently verified the existing local JKR-V4/android/JKR-Calling-2.0.0-debug.apk via Android apksig 8.10.1. Its signer SHA-1 matches the local, Git-ignored Firebase Android OAuth client for ai.jkr.calling.debug. Firebase project, app project number, API key presence and matching web OAuth client structure verified without revealing credentials. The signed local debug artifact is separate from this run’s ephemeral CI APK.
- **BLOCKED** • No connected devices reported by Google platform-tools ADB. The local temporary JDK, SDK and emulator images are absent. Current builds and instrumentation ran in GitHub Actions. Live Google account selection and authenticated app-to-production session still need a configured Play Services device. Reconfirm provider enablement and the certificate hashes in Firebase. A CI APK built without that client configuration cannot verify Google login. Do not use a runner-signed APK to update a user’s installation.
- **BLOCKED** • For release ai.jkr.calling, no matching app/src/release/google-services.json or app/google-services.json was present. JKR_ANDROID_KEYSTORE, JKR_ANDROID_KEY_ALIAS, JKR_ANDROID_STORE_PASSWORD and JKR_ANDROID_KEY_PASSWORD were absent locally. Register the existing distribution certificate SHA-1 and SHA-256 with the release Firebase client and supply the correct variant config and original signing material privately in the release environment. The AAB is for build review only. No release keys generated or replaced. No personal app installed, uninstalled or reset.
- **PASS** • [PR #45 Android verification at 41a80d0](https://github.com/Hemanth18-12/JKR-Calling/actions/runs/53271524916) passed both jobs. Debug build, 16/16 unit tests, lint gate, release AAB build, AAB integrity and v2 APK signature verification passed. The downloaded Android 14 emulator report shows 19/19 passed, 0 failed and 0 skipped in 36.141 seconds. Use 16 + 19 for the updated test total. Do not add main baseline counts to these.
- **MOCK VERIFIED** • Updated tests in apps/android/app/src/androidTest/java/ai/jkr/calling/NativeTest.kt exercised agent editor → Test Lab → back, appointments → queued WhatsApp display → call record → back without any write, sign-in and workspace restore without replay, and local session cleanup on offline logout. Startup test also verifies background/resume and landscape rotation preserve signup mode. Mock session persistence uses a fake Backend across two Workspace instances. Neither real encrypted session expiry on a handset nor an end-to-end Google exchange was tested. Android workflow reports Node action deprecation notices that did not fail the checks.


## Performance

All values in **milliseconds**. Compared an archived main tree at 6c98d0c with bdb1d53 on the same computer. Later changes only add verification scripts, tests and documentation. These are local timings. The simulated STT, model and TTS stages do not include a provider network, inference or actual speech generation. Each microbenchmark discarded a warm-up and used the median and nearest-rank p95 of 20 trials. Lookup averages 100 calls per trial. The separate WebSocket test alternated execution order over 20 runs per tree and measured the application's turn_to_first_media event. Do not add independent stage medians.

| Local measurement | Main median | Main p95 | PR median | PR p95 |
|---|---:|---:|---:|---:|
| PCM frames to scripted STT final | 0.0106 | 0.0137 | 0.0103 | 0.0123 |
| TurnManager timer processing | 0.0171 | 0.0185 | 0.0166 | 0.0191 |
| Endpoint simulated clock | 300.0 | 300 | 300.0 | 300 |
| First scripted LLM text delta | 0.0098 | 0.0125 | 0.0095 | 0.0115 |
| Deterministic service reply | 0.1379 | 0.1488 | 0.1396 | 0.1485 |
| One fake TTS chunk through completion including first audio | 0.0593 | 0.066 | 0.0586 | 0.0645 |
| Active coordinator cancellation | 0.063 | 0.0701 | 0.0606 | 0.069 |
| Published business lookup | 0.0074 | 0.0078 | 0.0078 | 0.008 |
| Final yes through local appointment commit | 4.8201 | 6.6153 | 4.8027 | 6.1708 |
| Database session and SELECT 1 | 0.4047 | 0.666 | 0.4158 | 0.6145 |
| Redis PING | 0.1384 | 0.1809 | 0.1347 | 0.1889 |
| WebSocket committed turn to first media, mocked providers | 11.15 | 13.2 | 11.10 | 12.2 |

Synthetic signal used 20 frames of 160 samples each at 8 kHz with a μ-law round trip. The WebSocket test separately exercised the real media queue and a fake streaming provider. The TTS row includes completion overhead, so it only bounds first output within the fixture. Interruption timing excludes physical speaker buffers. The largest observed WebSocket sample rose from 13.3 to 16.5 ms. The sample is small and these differences cannot predict handset performance. The user's earlier live ranges were 349–499 ms recognition, 1,540–2,350 ms committed turn to media and 2,200–3,380 ms greeting preparation. No new live measurements were taken. Existing provider selection, transport and latency settings are unchanged.

## Deployment, acceptance and rollback

1. Review the diff and [CI results](https://github.com/Hemanth18-12/JKR-Calling/pull/45/checks). Record the running API and web releases separately. Verify backup recovery, persistent payment-proof storage, live Redis, current Alembic revision and runtime errors privately. Resolve why Render is behind before releasing.
2. Stage the reviewed SHA on an isolated service and web preview. Use a separate pgvector database, restricted runtime role, migration role and Redis. Keep `ENABLE_LIVE_CALLS=false` and `APPOINTMENT_WHATSAPP_ENABLED=false`. Do not copy production customers, credentials, UTRs or pending jobs. No new Vercel variables are required. Keep the API rewrite and public API settings pointed at the same staging service.
3. From services/api run `uv sync --locked --package jkr-api --package jkr-voice-worker --no-dev`, then `uv run --no-sync alembic -c ../../packages/db/alembic.ini upgrade head` using the privileged migration connection. Confirm head `4bc39a338add`. Unset `MIGRATIONS_DATABASE_URL_SYNC` and `DATABASE_URL_SYNC` before serving with the restricted role using the start command in render.yaml. Check /health for the reviewed SHA, /health/db, Redis PING and worker startup. Keep provider probes off.
4. Verify signup, timeout recovery, real Google login and logout on the approved domain and a properly signed Android test device. Publish reviewed service facts. Repeat permission → services → Sunday 5 PM → 6 PM → fee → recap → exact yes in an isolated workspace. Inspect one receipt and one task, then verify a conflicting slot, duplicate callback and an interrupted recap. Review synthetic wallet settlement and a rejected payment without bank activity.
5. Before any optional live test verify the actual business profile and branch pin, production worker and signed callbacks, eligible sender, balance, active session or template and explicit consent. Use only the authorized recipient and a genuinely isolated committed test booking. Reconcile any uncertain SID before considering a retry. Measure voice with a human present and separate authorization. Do not run unattended calls.
6. Obtain explicit approval before merging or deploying. After a coordinated release recheck the SHA on Render and production alias on Vercel, errors, ledger and queue. If needed, stop new dispatch, preserve pending evidence and reconcile in-flight sends and wallet reservations. Restore the previous known-good API and Vercel deployments independently and recheck health. The observed Render deployment lacks #44, so rolling back to it also reintroduces those gaps. No database downgrade or financial reversal is required by this diff. Keep the existing signed Android installation.

## Commits and files

- 8e0a3b7 Exercise current signup, publishing and dry-run in Playwright with local mail capture
- 40e19d5 Check saved contact details and expiry between notification claim and dispatch
- bdb1d53 Protect corrected slots and branch evidence and exercise committed bookings in all five language profiles
- 81d4c3b Match widget markup during hydration and verify web workflows on loopback
- 516149e Prevent proof and payment replays and settle stale connections using recorded exchanges
- 41a80d0 Resolve explicit service and published fact questions and honor Telugu time corrections
- f79e637 Cover Android session recovery, agent and visit navigation, and rotation
- c19a44f Bound stalled web sign-in requests and discard late Google credentials

- `apps/android/app/src/androidTest/java/ai/jkr/calling/NativeTest.kt`
- `apps/web/app/admin/login/page.tsx`
- `apps/web/app/app/widget/widget-studio.tsx`
- `apps/web/app/login/page.tsx`
- `apps/web/app/signup/page.tsx`
- `apps/web/lib/auth-deadline.ts`
- `apps/web/tests/auth-deadline.test.mjs`
- `packages/conversation/jkr_conversation/appointment_confirmation.py`
- `packages/conversation/jkr_conversation/business_answers.py`
- `packages/conversation/jkr_conversation/business_scope.py`
- `packages/conversation/jkr_conversation/engine.py`
- `packages/conversation/jkr_conversation/listening.py`
- `packages/conversation/tests/test_business_answers.py`
- `packages/conversation/tests/test_voice_v5.py`
- `packages/db/jkr_db/appointment_notifications.py`
- `packages/db/jkr_db/business_evidence.py`
- `packages/db/jkr_db/tools_engine.py`
- `packages/db/tests/test_appointment_notifications.py`
- `services/api/app/modules/agents/business.py`
- `services/api/app/modules/coins/router.py`
- `services/api/app/modules/coins/schemas.py`
- `services/api/app/modules/coins/service.py`
- `services/api/app/modules/live_call/inbound.py`
- `services/api/tests/test_live_call_appointment_booking.py`
- `services/api/tests/test_payment_acceptance.py`
- `tests/e2e/local_api.py`
- `tests/e2e/offline-layout.cjs`
- `tests/e2e/offline-workflows.cjs`
- `tests/e2e/playwright.config.ts`
- `tests/e2e/specs/demo-flow.spec.ts`
- `JKR_V5_FINAL_VERIFICATION_REPORT.md`

## Complete automated transcripts

These are engine outputs from the disposable fixtures. They do not represent real clinic information, provider recognition or a recorded call. Each transcript includes the extra closing probe described above.

### en-IN

**Agent**  Hello, I'm an AI assistant from Aaha Dental Care. I’m calling about our services. Is now a good time to talk?

**Caller**  Yes, you can talk now.

**Agent**  Thank you, at Aaha Dental Care, we offer Cleaning, fillings and braces. What would you like to know more about?

**Caller**  What are your services?

**Agent**  We offer Cleaning, fillings and braces.

**Caller**  Which doctors are available?

**Agent**  Here's what I can confirm. Published schedule — Dr Rao on Sundays 3–7 PM

**Caller**  How much does dental cleaning cost?

**Agent**  Here's what I can confirm. Dental cleaning 1000 rupees

**Caller**  Are there any discounts?

**Agent**  I can't verify that information right now.

**Caller**  Where is your hospital located?

**Agent**  Our East address is 10 Fictional Lane, Test City. What day and time would suit you for an appointment?

**Caller**  Can you explain what a root canal is?

**Agent**  A root canal treats the inside of a tooth. Please ask our dentist about your case.

**Caller**  Who is the Prime Minister?

**Agent**  I'm here to help with Aaha Dental Care. What would you like to know about our services or prices?

**Caller**  Why are you calling me?

**Agent**  I'm calling to explain what we offer. You can just ask a question.

**Caller**  I want to book an appointment.

**Agent**  Sure. Which day works best for you?

**Caller**  Sunday works.

**Agent**  Sure. What time on sunday would you prefer?

**Caller**  At 5 PM IST.

**Agent**  Shall I book your appointment for sunday at 5:00 PM IST (03 January)?

**Caller**  Actually, change it to 6 PM.

**Agent**  Shall I book your appointment for sunday at 6:00 PM IST (03 January)?

**Caller**  Before confirming, tell me the consultation fee.

**Agent**  Here's what I can confirm. Consultation 400 rupees

**Caller**  Okay, continue with my appointment.

**Agent**  Shall I book your appointment for sunday at 6:00 PM IST (03 January)?

**Caller**  Yes, I confirm my appointment.

**Agent**  Your appointment is confirmed for 03 January at 6 PM.

**Caller**  Thank you, goodbye.

**Agent**  Thank you, have a good day!

### te-IN

**Agent**  నమస్కారం అండి, నేను Aaha Dental Care నుంచి మాట్లాడుతున్న ఏఐ సహాయకుడిని. మా సేవల గురించి మాట్లాడదామని ఫోన్ చేశాను. ఇప్పుడు మాట్లాడవచ్చా?

**Caller**  మాట్లాడండి

**Agent**  ధన్యవాదాలు అండి, Aaha Dental Careలో పళ్లు శుభ్రం చేయడం, పళ్లకు పూతలు, దంతాల సవరణ అందుబాటులో ఉన్నాయి. దేని గురించి మరింత తెలుసుకోవాలనుకుంటున్నారు?

**Caller**  మీ సేవలు ఏమిటి?

**Agent**  మా దగ్గర పళ్లు శుభ్రం చేయడం, పళ్లకు పూతలు, దంతాల సవరణ అందుబాటులో ఉన్నాయి అండి.

**Caller**  ఏ డాక్టర్లు అందుబాటులో ఉన్నారు?

**Agent**  మా వద్ద ఉన్న వివరాల ప్రకారం, ప్రకటించిన సమయాలు — ఆదివారం మధ్యాహ్నం 3 నుంచి 7 వరకు డాక్టర్ రావు

**Caller**  పళ్లు శుభ్రం చేయడానికి ఎంత ఖర్చు?

**Agent**  మా వద్ద ఉన్న వివరాల ప్రకారం, పళ్లు శుభ్రం చేయడానికి 1000 రూపాయలు

**Caller**  రాయితీ ఉందా?

**Agent**  ఆ వివరాలు ఇప్పుడు నిర్ధారించలేను అండి.

**Caller**  మీ ఆసుపత్రి ఎక్కడ ఉంది?

**Agent**  మా East చిరునామా 10 Fictional Lane, Test City. మీరు రావడానికి ఏ రోజు, ఏ సమయం అనుకూలం అండి?

**Caller**  రూట్ కెనాల్ అంటే ఏమిటి?

**Agent**  దంతం లోపలి భాగానికి చేసే చికిత్స. మీకు అవసరమా అనేది వైద్యుడిని అడగండి.

**Caller**  ప్రధానమంత్రి ఎవరు?

**Agent**  నేను Aaha Dental Care గురించి మీకు సహాయం చేయగలను అండి. మా సేవలు లేదా ధరల గురించి ఏమైనా తెలుసుకోవాలా?

**Caller**  ఎందుకు కాల్ చేశారు?

**Agent**  మా సేవల గురించి చెప్పడానికి ఫోన్ చేశాను. ఏమైనా అడగొచ్చండి.

**Caller**  నాకు అపాయింట్‌మెంట్ కావాలి.

**Agent**  సరే అండి. మీకు ఏ రోజు వీలుగా ఉంటుంది అండి?

**Caller**  ఆదివారం

**Agent**  సరే అండి, ఆదివారం ఎన్ని గంటలకు మీకు వీలవుతుంది?

**Caller**  సాయంత్రం ఐదు గంటలకు

**Agent**  ఆదివారం, 5:00 PM IST (03 January)కి మీ అపాయింట్‌మెంట్ ఖరారు చేయమంటారా అండి?

**Caller**  సాయంత్రం ఆరు గంటలకు మార్చండి.

**Agent**  ఆదివారం, 6:00 PM IST (03 January)కి మీ అపాయింట్‌మెంట్ ఖరారు చేయమంటారా అండి?

**Caller**  ముందు వైద్యుని ఫీజు ఎంత?

**Agent**  మా వద్ద ఉన్న వివరాల ప్రకారం, వైద్యుని ఫీజు 400 రూపాయలు

**Caller**  సరే, నా అపాయింట్‌మెంట్ కొనసాగించండి.

**Agent**  ఆదివారం, 6:00 PM IST (03 January)కి మీ అపాయింట్‌మెంట్ ఖరారు చేయమంటారా అండి?

**Caller**  అవును

**Agent**  మీ అపాయింట్‌మెంట్ 03 January, 6 PMకి ఖరారైంది అండి.

**Caller**  బై అండి

**Agent**  ధన్యవాదాలు అండి, ఉంటాను.

### te-en-IN

**Agent**  హాయ్ అండి, నేను Aaha Dental Care నుంచి మాట్లాడుతున్న AI assistant ని. మా products and services గురించి చెప్పడానికి call చేశాను. ఇప్పుడు మాట్లాడటానికి time ఉందా అండి?

**Caller**  అవును

**Agent**  థాంక్స్ అండి, Aaha Dental Careలో Cleaning, fillings and braces available అండి. మీకు దేని గురించి details కావాలి?

**Caller**  మీ services ఏంటి?

**Agent**  మా దగ్గర Cleaning, fillings and braces available అండి.

**Caller**  ఏ doctors available?

**Agent**  మా details ప్రకారం, Doctor timings — Dr Rao on Sundays 3–7 PM

**Caller**  Dental cleaning ధర ఎంత?

**Agent**  మా details ప్రకారం, Dental cleaning 1000 rupees

**Caller**  Discounts ఉన్నాయా?

**Agent**  ఆ details ఇప్పుడు confirm చేయలేను అండి.

**Caller**  మీ hospital ఎక్కడ ఉంది?

**Agent**  మా East address 10 Fictional Lane, Test City అండి. Appointment కోసం మీకు ఏ రోజు, ఏ time బాగుంటుంది అండి?

**Caller**  Root canal అంటే ఏంటి?

**Agent**  A root canal treats the inside of a tooth. Please ask our dentist about your case.

**Caller**  Prime Minister ఎవరు?

**Agent**  నేను Aaha Dental Care గురించి మీకు help చేయగలను అండి. మా services లేదా prices గురించి తెలుసుకోవాలా?

**Caller**  ఎందుకు కాల్ చేశారు?

**Agent**  మా services గురించి చెప్పడానికి call చేశాను. ఏమైనా అడగొచ్చండి.

**Caller**  Appointment book చేయండి.

**Agent**  సరే అండి. మీకు ఏ date సూట్ అవుతుంది అండి?

**Caller**  Sunday works.

**Agent**  సరే అండి, sunday ఏ time convenient గా ఉంటుంది?

**Caller**  At 5 PM IST.

**Agent**  sunday, 5:00 PM IST (03 January)కి మీ appointment book చేయనా అండి?

**Caller**  6 PM కి మార్చండి.

**Agent**  sunday, 6:00 PM IST (03 January)కి మీ appointment book చేయనా అండి?

**Caller**  ముందు consultation fee చెప్పండి.

**Agent**  మా details ప్రకారం, Consultation 400 rupees

**Caller**  Okay, continue with my appointment.

**Agent**  sunday, 6:00 PM IST (03 January)కి మీ appointment book చేయనా అండి?

**Caller**  Yes, I confirm my appointment.

**Agent**  మీ appointment 03 January, 6 PMకి confirm అయింది అండి.

**Caller**  బై అండి

**Agent**  థాంక్స్ అండి, ఉంటాను.

### hi-IN

**Agent**  नमस्ते, मैं Aaha Dental Care से एआई सहायक बोल रहा हूँ। हमारी सेवाओं के बारे में बात करने के लिए फ़ोन किया है। क्या अभी बात कर सकते हैं?

**Caller**  हाँ बोलिए

**Agent**  धन्यवाद, Aaha Dental Care में दांतों की सफाई, फिलिंग और ब्रेसेज़ उपलब्ध हैं। आप किसके बारे में और जानना चाहेंगे?

**Caller**  आपकी सेवाएं क्या हैं?

**Agent**  हमारे यहाँ दांतों की सफाई, फिलिंग और ब्रेसेज़ उपलब्ध हैं।

**Caller**  कौन से डॉक्टर उपलब्ध हैं?

**Agent**  हमारी जानकारी के अनुसार, निर्धारित समय — रविवार को दोपहर 3 से शाम 7 तक डॉ. राव

**Caller**  दांतों की सफाई का कितना खर्च है?

**Agent**  हमारी जानकारी के अनुसार, दांतों की सफाई 1000 रुपये

**Caller**  कोई छूट है?

**Agent**  अभी मेरे पास इसकी पक्की जानकारी नहीं है।

**Caller**  आपका अस्पताल कहाँ है?

**Agent**  East का पता 10 Fictional Lane, Test City है। आप किस दिन और कितने बजे आना चाहेंगे?

**Caller**  रूट कैनाल क्या है?

**Agent**  यह दाँत के अंदर का इलाज है। अपनी ज़रूरत के बारे में डॉक्टर से पूछें।

**Caller**  प्रधानमंत्री कौन हैं?

**Agent**  मैं Aaha Dental Care से जुड़े सवालों में आपकी मदद कर सकता हूँ। हमारी सेवाओं या कीमतों के बारे में क्या जानना चाहेंगे?

**Caller**  क्यों फोन किया?

**Agent**  मैं हमारी सेवाओं की जानकारी देने के लिए बोल रहा हूँ। आप सवाल पूछ सकते हैं।

**Caller**  मुझे अपॉइंटमेंट चाहिए।

**Agent**  ठीक है। आपको कौन सा दिन सही रहेगा?

**Caller**  रविवार

**Agent**  जी, रविवार कितने बजे आना चाहेंगे?

**Caller**  शाम पाँच बजे

**Agent**  क्या मैं रविवार, 5:00 PM IST (03 January) के लिए आपका अपॉइंटमेंट पक्का कर दूँ?

**Caller**  शाम छह बजे कर दीजिए।

**Agent**  क्या मैं रविवार, 6:00 PM IST (03 January) के लिए आपका अपॉइंटमेंट पक्का कर दूँ?

**Caller**  पहले डॉक्टर की फीस बताइए।

**Agent**  हमारी जानकारी के अनुसार, डॉक्टर की फीस 400 रुपये

**Caller**  ठीक है, मेरी अपॉइंटमेंट जारी रखें।

**Agent**  क्या मैं रविवार, 6:00 PM IST (03 January) के लिए आपका अपॉइंटमेंट पक्का कर दूँ?

**Caller**  हाँ

**Agent**  आपका अपॉइंटमेंट 03 January को 6 PM के लिए पक्का हो गया है।

**Caller**  अलविदा

**Agent**  धन्यवाद, आपका दिन अच्छा रहे।

### hi-en-IN

**Agent**  नमस्ते जी, मैं Aaha Dental Care से AI assistant हूँ। हमारे products और services के बारे में बताने के लिए call किया है। अभी बात करने का time है?

**Caller**  हाँ

**Agent**  थैंक्स, Aaha Dental Care में Cleaning, fillings and braces available हैं। आपको किसकी details चाहिए?

**Caller**  आपकी services क्या हैं?

**Agent**  हमारे यहाँ Cleaning, fillings and braces available हैं।

**Caller**  कौन से doctors available हैं?

**Agent**  हमारी details के मुताबिक, Doctor timings — Dr Rao on Sundays 3–7 PM

**Caller**  Dental cleaning की fees क्या है?

**Agent**  हमारी details के मुताबिक, Dental cleaning 1000 rupees

**Caller**  कोई discounts हैं?

**Agent**  अभी मेरे पास इसकी confirm details नहीं हैं।

**Caller**  आपका hospital कहाँ है?

**Agent**  East branch का address 10 Fictional Lane, Test City है। Appointment के लिए कौन सा दिन और time ठीक रहेगा?

**Caller**  Root canal क्या है?

**Agent**  A root canal treats the inside of a tooth. Please ask our dentist about your case.

**Caller**  Prime Minister कौन हैं?

**Agent**  मैं Aaha Dental Care से जुड़े सवालों में आपकी help कर सकता हूँ। हमारी services या prices के बारे में कुछ जानना चाहेंगे?

**Caller**  क्यों फोन किया?

**Agent**  हमारी services के बारे में बताने के लिए call किया है। आप सवाल पूछ सकते हैं।

**Caller**  मेरा appointment बुक कर दीजिए।

**Agent**  ठीक है जी। आपके लिए कौन सी date सही रहेगी?

**Caller**  Sunday works.

**Agent**  बिल्कुल, sunday आपको कौन सा time convenient रहेगा?

**Caller**  At 5 PM IST.

**Agent**  क्या मैं sunday, 5:00 PM IST (03 January) के लिए आपका appointment book कर दूँ?

**Caller**  6 PM कर दीजिए।

**Agent**  क्या मैं sunday, 6:00 PM IST (03 January) के लिए आपका appointment book कर दूँ?

**Caller**  पहले consultation fee बताइए।

**Agent**  हमारी details के मुताबिक, Consultation 400 rupees

**Caller**  Okay, continue with my appointment.

**Agent**  क्या मैं sunday, 6:00 PM IST (03 January) के लिए आपका appointment book कर दूँ?

**Caller**  Yes, I confirm my appointment.

**Agent**  आपका appointment 03 January को 6 PM के लिए confirm हो गया है।

**Caller**  अलविदा

**Agent**  थैंक्स, आपका दिन अच्छा रहे।
