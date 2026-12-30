# Staging, rollback and release gates

For the workspace number-management revision, read [Test Lab verification and rollback](TESTLAB_NUMBERS.md). Keep TESTLAB_VERIFIED_NUMBERS_ENABLED=false during offline checks. Never downgrade past 7bc612ae9031 without backing up workspace grants.

## Render staging settings for PR #28

Use a separate service, empty queues, isolated Redis and a disposable PostgreSQL database. The following values describe the locally checked configuration. Compare against the Render dashboard manually. Existing services can retain old variables and custom start commands. Keep provider credentials absent on offline staging and block external provider traffic. Disable real Firebase, email, payment and Google integrations for fixture tests. The live call switch alone does not guard every provider endpoint.

```dotenv
APP_ENV=production
ENABLE_LIVE_CALLS=false
AUTHORIZED_TEST_NUMBERS=
TWILIO_INBOUND_ROUTES=[]
APPOINTMENT_WHATSAPP_ENABLED=false
APPOINTMENT_REMINDERS_ENABLED=false
DEFER_CALL_CALENDAR_SYNC=false
TWILIO_VOICE_TRANSPORT=media_stream
STT_MODE=streaming
STT_STREAM_FAILURE_POLICY=batch_next_turn
TTS_PROVIDER=sarvam
TTS_MODE=streaming
TTS_STREAM_FAILURE_POLICY=batch_fallback
LLM_RESPONSE_MODE=streaming
TURN_DETECTION_MODE=hybrid
LOCAL_VAD_ENABLED=true
BARGE_IN_ENABLED=true
SARVAM_REALTIME_V4_ENABLED=true
CONVERSATION_ENGINE_MODE=fast
VOICE_SHORT_TURNS_ENABLED=true
VOICE_GREETING_CACHE_ENABLED=true
GROQ_STT_FALLBACK_ENABLED=false
GROQ_STREAMING_LLM_ENABLED=false
```

- Use `DATABASE_URL=postgresql+asyncpg://jkr_app:<encoded-password>@<host>:5432/<database>` and `MIGRATIONS_DATABASE_URL_SYNC=postgresql+psycopg://<migration-owner>:<encoded-password>@<host>:5432/<database>` with the appropriate TLS settings. Remove stale DATABASE_URL_SYNC. Use the same physical database. The Blueprint unsets both migration overrides before starting Uvicorn. Prefer a separate migration job with the owner secret scoped only to that job where supported.
- Set REDIS_URL to the isolated internal connection string. Set API_BASE_URL and PUBLIC_WEBHOOK_BASE_URL to the same staging HTTPS API origin, APP_BASE_URL to the staging web origin and VOICE_WORKER_BASE_URL to http://127.0.0.1:8100 for the bundled worker. Use independent SESSION_SECRET, CSRF_SECRET and CREDENTIALS_ENCRYPTION_KEY for a new environment. Preserve existing keys when updating a service.
- Leave SILERO_ONNX_PATH unset on the stock build. LOCAL_VAD_ENABLED alone uses energy detection. Evaluate provider fallback costs before enabling live traffic. Use TTS_STREAM_FAILURE_POLICY=fail and STT_STREAM_FAILURE_POLICY=fail to disable switching from streaming to batch. Batch providers may have their own recovery behavior.
- Use the build and start commands in [render.yaml](../render.yaml) from services/api. Confirm the intended revision with Alembic and check /health for business-v3, media_stream, both streaming modes, hybrid and barge-in. Check /health/db and the internal worker /health. Health reports configuration and connectivity only. Verify cached playback and provider selection per call using traces.
- Keep AUTHORIZED_TEST_NUMBERS empty during offline checks. Before an approved live test set only exact, consented E.164 destinations separated by commas. Any wildcard or malformed number blocks the list. Review all stored overrides before enabling calls. Inbound numbers use a separate signed route configuration.

## Before enabling traffic

1. Inspect the draft diff. Back up PostgreSQL and rehearse recovery on a disposable copy. Use the deployment migration owner with MIGRATIONS_DATABASE_URL_SYNC and the application role with DATABASE_URL. From the repository root run `python -m alembic -c packages/db/alembic.ini upgrade head` then `python -m alembic -c packages/db/alembic.ini current`. Expect 7bc612ae9031 on the Test Lab branch and 0ba34bc791d1 on PR #28. Verify pgvector and both exact widget lookup policies. Confirm jkr_app has neither superuser nor BYPASSRLS. Never use the migration URL in a running web service.
2. Configure Render with APP_ENV, DATABASE_URL, REDIS_URL, API_BASE_URL, PUBLIC_WEBHOOK_BASE_URL, APP_BASE_URL, SESSION_SECRET, CSRF_SECRET, CREDENTIALS_ENCRYPTION_KEY, FIREBASE_PROJECT_ID, email sender and required worker/storage settings. Use separate credentials per environment. Set allowed origins and configure HTTPS/WSS. Keep ENABLE_LIVE_CALLS=false and messaging off during offline checks.
3. Set Vercel API_BASE_URL, NEXT_PUBLIC_API_BASE_URL, NEXT_PUBLIC_APP_ENV and NEXT_PUBLIC_FIREBASE_API_KEY, NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN, NEXT_PUBLIC_FIREBASE_PROJECT_ID, NEXT_PUBLIC_FIREBASE_APP_ID, NEXT_PUBLIC_FIREBASE_MESSAGING_SENDER_ID and NEXT_PUBLIC_FIREBASE_STORAGE_BUCKET. Register the authorized Firebase origin. Root vercel.json builds with `pnpm --filter web build` and serves apps/web/.next. Use server credentials only on Render.
4. For authorized testing configure AUTHORIZED_TEST_NUMBERS, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM_NUMBER, SARVAM_API_KEY, SARVAM_TTS_API_KEY, TTS_PROVIDER and OPENAI_API_KEY. If using Cartesia configure CARTESIA_API_KEY, CARTESIA_VOICE_ID and CARTESIA_MODEL. See [provider decisions](PROVIDER_CONFIGURATION.md) and [inbound mapping](INBOUND_CALLING.md). Leave TWILIO_INBOUND_ROUTES empty without approved dedicated numbers.
5. Compare these settings against the actual call detail. Enable each experiment in isolation after the baseline.

```dotenv
TWILIO_VOICE_TRANSPORT=media_stream
STT_MODE=streaming
STT_STREAM_FAILURE_POLICY=batch_next_turn
TTS_MODE=streaming
LLM_RESPONSE_MODE=streaming
TURN_DETECTION_MODE=hybrid
LOCAL_VAD_ENABLED=true
BARGE_IN_ENABLED=true
SARVAM_REALTIME_V4_ENABLED=true
```

Optional experiments include CONVERSATION_ENGINE_MODE=fast, VOICE_SHORT_TURNS_ENABLED=true and VOICE_GREETING_CACHE_ENABLED=true. For Silero install reviewed NumPy and ONNX Runtime CPU packages, mount a trusted 8 kHz compatible model and set SILERO_ONNX_PATH. Model loading or inference failures revert to energy detection. GROQ_API_KEY plus GROQ_STT_FALLBACK_ENABLED=true enables GROQ_STT_MODEL=whisper-large-v3-turbo or whisper-large-v3. GROQ_STREAMING_LLM_ENABLED=true separately selects GPT-OSS streaming. Check permissions and spending caps before enabling any provider.

## Google and WhatsApp

Use GOOGLE_INTEGRATIONS_CLIENT_ID and GOOGLE_INTEGRATIONS_CLIENT_SECRET with the correct OAuth redirect and workspace-level Calendar and Sheets grants. With DEFER_CALL_CALENDAR_SYNC=true, a call booking writes a pending event before commit. The API worker checks current slot and tenant, claims once, then runs connected exports. Polling is sequential every ten seconds plus processing time. Inspect appointment_sync_pending, appointment_sync_sending, appointment_sync_skipped and appointment_sync_checked events. Unavailable and failed are distinct from confirmed. Reconcile interrupted exports manually. Local slots remain authoritative. External free/busy, updates and cancellations require staff reconciliation. Manual creation retains the existing synchronous integration. Follow [messaging setup](WHATSAPP_SETUP.md) separately.

## Rollback

Stop admissions and drain active calls, reservations, delivery callbacks and exports. Preserve event records. Disable new worker flags only after reconciling pending work. Keep routes for outstanding callbacks. Restore Record with TWILIO_VOICE_TRANSPORT=record, STT_MODE=batch, TTS_MODE=batch, LLM_RESPONSE_MODE=complete, CONVERSATION_ENGINE_MODE=legacy and TURN_DETECTION_MODE=provider. Disable local VAD, barge-in, cache, short turns, v4 and Groq overrides. Roll back API and web together. The additive widget directories may stay in place. Downgrade to 8d1c295e742b only after dependent code is removed and backups verified. This reintroduces the older restricted widget lookup limitation. Do not reset wallets, grant replacement trials or replay external sends.

Release requires [manual acceptance](MANUAL_ACCEPTANCE_TESTS.md), operator review of privacy and consent, reconciliation procedures for missing callbacks and refund cases, and [Android review](../apps/android/PLAY_REVIEW.md). No release approval is implied.
