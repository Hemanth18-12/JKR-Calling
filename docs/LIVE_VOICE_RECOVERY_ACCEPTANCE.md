# Live voice recovery: staging acceptance checklist

This branch fixes recording input, single greetings, call startup ordering, audio expiry, and technical-failure classification. It does not establish live audio quality or a sub-3-second SLA.

## Verify deployment first
Open /health on the deployed API. Confirm voice_pipeline_revision is audio-recovery-v1, git_commit matches the deployed branch/merge, and voice_transport matches the intended test. Do not compare an old call transcript to a new release.

## Run tests
From repository root, using its pinned Python 3.12 environment:
```sh
uv sync --all-packages
uv run --package jkr-api pytest services/api/tests/test_live_audio_quality.py -q
uv run --package jkr-api pytest services/api/tests -q
```
Also run the conversation and database suites with a disposable database. Do not run against production customer data.

## Real-time staging configuration (not enabled by this PR)
Use an isolated staging deployment, valid provider credentials and only consenting authorized test recipients. Start with:
```dotenv
TWILIO_VOICE_TRANSPORT=media_stream
STT_MODE=streaming
TTS_MODE=streaming
TURN_DETECTION_MODE=provider
LLM_RESPONSE_MODE=complete
CONVERSATION_ENGINE_MODE=legacy
STT_STREAM_FAILURE_POLICY=batch_next_turn
TTS_STREAM_FAILURE_POLICY=batch_fallback
BARGE_IN_ENABLED=false
```
Do not enable automatic interruptions or streamed pre-tool speech until safety and confirmation parity are verified. Record transport remains the default. Test the record baseline first; then compare streaming using the same agent, language, and scripted utterances.

## Acceptance
- One introduction and no unapproved promotion, duplicate greeting, or spoken punctuation.
- Real caller replies appear in transcript, including short yes/no and quiet speech.
- English, Telugu and Hindi: test product interest, a product question, decline, confirmed appointment and unavailable slot. Support agent should ask what help is needed, not automatically offer a sales appointment.
- Check actual call audio; synthetic WAV tests are not pronunciation tests.
- Measure from the last caller speech sample to the first audible reply, not only server processing or total TTS completion. Report p50 and p95 over at least 20 turns per language, including provider fallbacks; target 1–2 seconds median and p95 under 3 seconds, not yet achieved or guaranteed.
- Confirm a single saved appointment, correct local date/time, and actual provider delivery receipt for a consented WhatsApp notification. No message for a declined or nonexistent booking.
- On a failed recording/STT request, inspect audio_input_diagnostic events (no audio or customer text in payload), verify the call is not treated as a nonresponsive lead, and do not count AI-only prompts as a customer exchange.
- Validate audio playback URL expiration, fast-answer call startup, duplicate callback handling and no customer-facing regressions before merge.
