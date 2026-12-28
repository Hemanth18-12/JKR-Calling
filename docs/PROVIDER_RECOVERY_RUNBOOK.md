# Speech provider and Render recovery

This change responds to production logs showing Cartesia TTS HTTP errors, an OpenAI TTS ValueError, Sarvam STT and Whisper HTTP errors, missing minio, and an unresolved migration database hostname. It does not prove provider credentials work.

## Before deploying

1. Back up the existing PostgreSQL database. Check /health/db and the Render environment. Confirm DATABASE_URL is the working application database, and MIGRATIONS_DATABASE_URL_SYNC or DATABASE_URL_SYNC (if set) points to that same database with the correct DDL-capable role. Remove a stale override only if the remaining connection is the intended migration connection and has the required privileges. Use the actual Render internal URL for same-region/same-account services, or the documented external URL with TLS otherwise. Do not guess a hostname or switch databases blindly.
2. The blueprint no longer ignores migration errors or automatically seeds demo users. A deployment will fail until the migration database is reachable and authorized. If the Render service has a manually configured start command, update it to match the blueprint after checking the database. Do not remove the migration gate to mask an error.
3. Check configured provider credentials in Render privately. TTS_PROVIDER=sarvam is the preferred blueprint setting; the runtime respects the actual environment. Add CARTESIA_API_KEY only if the account has one. Do not share secrets in chat or logs. Check each provider's account access and usage. A 400/422 may indicate a request/voice issue, 401/403 may indicate authentication/access, 429 may indicate quota or rate limits; use the provider dashboard to distinguish the specific reason.
4. Run `uv sync --package jkr-api --package jkr-voice-worker --no-dev` (regenerate and commit uv.lock from an environment with package-index access before enforcing a frozen build). MinIO is now a declared dependency and lazy-loaded. Real call audio is not fabricated if recording persistence is unavailable. Configure S3 credentials/endpoint separately if archival storage is required.
5. First run `uv run --package jkr-api python -m app.live_providers.preflight --check-config` on a trusted environment. This mode makes **no network requests** and prints only route names, missing configuration labels, warnings, and effective transport/modes; it does not print keys, phone numbers or callback URLs. A successful exit indicates configuration presence only, not credential authentication, account balance, webhook reachability, or actual latency. Obvious missing speech routes and invalid callback configuration now block a live test before dialing.
6. On a trusted local or staging environment with the same provider settings, run `uv run --package jkr-api python -m app.live_providers.preflight --allow-billable`. This explicitly makes billable synthetic TTS/STT API requests, does not dial any number, and prints outcome/latency without customer text or keys. It checks Sarvam and OpenAI recognition independently and reports a synthetic text similarity score, not real-call pronunciation or accuracy. Use `--language te-IN` for a single language. The process exits nonzero when no provider pair achieves the synthetic threshold. Do not run it without authorization to use those accounts.
7. Run the new regression suite and all API, DB, conversation tests. Verify `/health` reports `voice_pipeline_revision: provider-recovery-v2` before placing a consenting test call. Run at least one full call each in English, Telugu and Hindi; verify a real response appears in the transcript, actual end-of-speech-to-first-audio latency, one saved appointment, and real consented WhatsApp receipt.
8. Rotate any exposed demo account passwords and remove demo users from production if not needed; do not delete existing users or data without review.

## What changed
- Batch voice generation tries the selected provider, the other configured native provider, then OpenAI. Provider-specific voice IDs are not passed across providers.
- OpenAI fallback requests signed 16-bit mono PCM, then creates a complete WAV header locally.
- Speech provider errors log provider, exception type and HTTP status, not raw bodies or credentials.
- Record-mode Telugu/Hindi calls fail before dialing if greeting synthesis fails.
- Optional storage failure does not block the post-call pipeline, and real calls no longer receive synthetic audio as their recording.
- Production migrations fail visibly instead of being ignored; existing database data is not changed by this PR.

No live provider calls, production deployment, full repository test or database migration were executed from the development environment. Eight isolated tests passed against byte-identical recovery and diagnostic modules plus the new test file, with network providers stubbed. Full lockfile regeneration is blocked by DNS/network access.

## Automated checks
The speech-recovery workflow runs on pull requests using Python 3.12 with workspace dependencies. It exercises audio regressions, recovery routes, mocked HTTP request contracts and the MinIO/post-call imports. No provider credentials or real customer calls are used by CI. Check the actual job conclusion before merging.
