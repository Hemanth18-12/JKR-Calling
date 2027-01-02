# JKR Calling Voice Intelligence V5

Branch `fix/voice-intelligence-v5` starts at `origin/main` commit `1a6ccd4`. Validation ran locally on 2 January 2027. No live calls, paid requests, customer recordings, merges or deployments were used. No provider, environment, schema, billing, authorization, inbound routing, WhatsApp, web or Android configuration changed.

## What the failures tell us

The following defects reproduce in code. We cannot determine which path an individual call took from screenshots alone.

* The opening gate kept a question mark on “Yes?” and missed the permission rule. A bare “yes” could also wait the entire hybrid backchannel timeout before the first turn. Only the opening gate now accepts question intonation. A question is never booking consent.
* Standalone gratitude, requests to think and confusion could fall through to extraction or another sales prompt. The first thanks gets a brief acknowledgement. Repeated thanks or thanks at closing ends the exchange. A pause preserves collected details. Repeated confusion receives a different explanation.
* “Sunday works” and “On Sunday, 5 p.m. IST” missed strict standalone patterns. The clock parser matched the digit without the dotted meridiem. Two dates in a correction looked like competing choices. Scheduling now normalizes these forms and retains the other field. The missing-time question names the day. The recap uses the resolved calendar date and local time. An unclear “next Sunday” or a conflicting IST/workspace timezone requires clarification.
* The exhausted booking-field path used human handoff, which can create a callback. It now pauses without creating a tool request. An explicit callback request remains separate. The existing calendar check, fresh confirmation, transactional exact-slot receipt, idempotency and spoken failure guards remain in place.
* A final could commit after a backchannel decision, cutting off playback. The old cancellation order waited for the obsolete response task before initiating telephone clear. Also, the fragment join window could expire while the turn manager was still waiting for a continuation. These are independent of provider accuracy.
* The reported acronym strings have no paired audio or provider capture. They do not establish a recognition failure. During scheduling, unexplained consecutive uppercase initialisms prompt clarification without changing the slot. Verify incoming audio, speech boundaries, actual language/profile, raw provider final, normalization and the planner decision separately on authorized samples. Never substitute a guessed name, business or time.

## Production path and behavior coverage

The live path audited is the API Twilio WebSocket, streaming bridge, existing turn manager and playback coordinator. The separate worker is covered by regression tests. Runtime branches depend on the existing settings. No extra provider call or audio buffer was introduced.

| Behaviors | Handling |
|---|---|
| 1–2 Listening and interruption | Receive and forward audio while responding. Critical and explicit cues can interrupt on a partial. Preserve the customer stream. Cancel the old response, use the coordinator's response ID, cancellation token, playback epoch, clear and mark accounting, then limit cleanup wait. Also handle cached greetings and unacknowledged playback after generation finishes. |
| 3–4 Turn completion | Keep balanced endpoint timing for complete answers. Allow a continuation through the thinking window for unfinished phrases such as “Sunday at”. Recover pending text after an empty burst. |
| 5–6 Noise and echo | Use a bounded history of frame RMS values for quiet modulation and steady hum. Suppress matching playback phrases of at least five words and short fillers during active playback. Preserve critical cues and answers to pending questions. |
| 7–8 Confidence and short speech | Treat low transcript confidence or closely competing scored alternatives as uncertain when supplied. Ask for the missing day, time or last part. Preserve direct multilingual yes/no, okay, wait and stop. |
| 9–12 Memory, intent, corrections and time | Keep fields across pauses and questions while invalidating stale consent. Handle explicit replacements, relative dates, weekday and calendar dates, local timezone, native digits, spoken hours, dotted and spaced AM/PM. |
| 13–16 Language, confusion, clarification and brevity | Five existing profiles. Deterministic short responses, alternate explanations, targeted slot prompts, up to three examples for simple service lists. The published catalog remains intact. |
| 17–19 Control, questions and closing | Acknowledge requests to pause. Honor busy, rejection and goodbye. Retain the existing scoped business answers and unrelated-question redirect. Avoid a new sales prompt on gratitude. |
| 20 Truthful actions | A recap requests consent. Only the existing successful committed booking receipt can produce spoken success. Tests cover unavailable slots, failed tools, repeated requests and workspace isolation. |

### Audio and provider audit

The start handler checks stream identity and mono 8 kHz audio/x-mulaw. Inbound base64 media decodes to signed PCM16. Streaming forwards linear16 at 8 kHz without resampling. Batch preparation handles WAV conversion and 16 kHz resampling separately. Media chunk numbers now discard replays and late frames and report gaps without inserting artificial silence. Marks are separate from media numbering. The continuous stream preserves leading and trailing audio independently of the optional local detector. The existing bounded queues, connect deadline, reconnect generation, retry and batch fallback remain. Frames already in flight at disconnect can be lost.

Sarvam streaming retains pinned language, transcribe for single language profiles and codemix for mixed speech. Existing short-turn settings use 120 ms speech and 400 ms silence when enabled. Provider partials inform interruption, finals feed the turn manager. Older indexed events are discarded within a connection. Fresh unindexed speech can repeat a previous answer. The adapter currently supplies no transcript confidence or scored alternatives. Language confidence and speech activity probability are distinct. The optional prompt field remains unset in the live bridge. Existing workspace-scoped downstream vocabulary and approved business knowledge remain in use. Names and specialized terminology still need real audio evaluation. No trusted Silero model was supplied with the fixtures. Its optional path and fallback remain unchanged.

## Offline comparison

Run `tests/tools/voice_v5_offline.py ../JKR-voice-samples` with Python 3.12 from the V5 root and PYTHONPATH pointing at each revision's services/api, packages/conversation and packages/db. Use the same V5 test fixtures for both runs. Baseline source came from a git archive of 1a6ccd4. Local samples are synthetic voice examples, never customer calls.

| Measure | Main | V5 |
|---|---:|---:|
| Exact date and time parsed from fixed transcripts | 8/20 | 20/20 |
| Correct opening routes from fixed short transcripts | 9/10 | 10/10 |
| Missed local speech starts, five synthetic μ-law clips at 100%, 25%, 10%, 5% amplitude | 4/20 | 0/20 |
| False starts on unmodulated tones | 8/10 | 0/10 |
| Starts on amplitude-modulated tones, synthetic envelope probe | 0/10 | 10/10 |
| WER, CER and actual provider speech-end to final | unavailable | unavailable |

All five 8 kHz mono decodes matched reference μ-law conversion byte for byte. The detector measures whether a clip triggered at least once. Modulated tones are not human speech and illustrate why activity alone cannot identify a speaker. The API tests use scripted recognition. Scoring their words against themselves would not measure WER or CER. No authorized paired reference transcripts and provider hypotheses were available.

### Local latency

Times in ms, p50 / p95. The opening path excludes network calls. Clear timing starts at the confirmed decision and stops at invocation of the fake telephone clear callback, with 50 ms artificial response cleanup and mock TTS. Every cancellation produced one clear and one provider cancel. This does not include acoustic detection, remote acknowledgment or device playout.

| Stage | Main | V5 |
|---|---:|---:|
| Frame detector, 9,628 frames | 0.0003 / 0.0003 | 0.0003 / 0.0016 |
| Opening engine, 200 measured after 10 warmups | 0.0767 / 0.0828 | 0.0731 / 0.0816 |
| Decision to local clear, 30 responses per revision | 52.18 / 52.76 | 0.19 / 0.33 |
| Commit to first media over local WebSocket, 20 runs per revision | 10.7 / 10.9 | 10.9 / 11.4 |

Alternated revision order in fresh processes running the cold `test_streaming_stt_round_trip_reaches_real_engine_exactly_once[False]` with PostgreSQL, Redis and fake speech. Zero failures in 40 runs. Baseline range 10.3–10.9 ms, V5 10.6–11.5 ms. The small increase is local overhead. No provider optimization or speed claim is warranted.

Synthetic clock replay at 50 ms ticks with balanced hybrid endpointing gave 2900 → 300 ms from final “yes” to commit after the opening, 300 → 300 ms for “Sunday works”, and 300 → 2900 ms for the incomplete “Sunday at” if no continuation ever arrives. When “5 PM” follows at 1.7 s, V5 retains both fragments. Actual provider finalization, handset latency, the 200–400 ms interruption target and the 1.5–2.5 s backend target require live validation.

## Verification

| Final local suite | Passed | Failed | Skipped |
|---|---:|---:|---:|
| Conversation | 521 | 0 | 0 |
| API including WebSocket, barge-in, speech, replay and booking | 826 | 0 | 0 |
| Database including migrations | 121 | 0 | 0 |
| Voice worker | 25 | 0 | 0 |
| Total excluding repeated benchmarks | 1493 | 0 | 0 |

The V5 regression matrix includes 20 partial interruption cases, 20 synthetic envelope cases, 20 date/time variants, 20 interrupted scheduling sequences, 20 multilingual openings, 10 closing cases and 10 confusion cases. Separate tests cover reported strings, replay, gaps, delayed finals, greeting, echo, uncertainty and timezone isolation. Existing integration suites exercise disconnect recovery, in-progress TTS cancellation, late output suppression, persisted receipts and cross-workspace access. The API run emitted eight warnings, including existing deprecation warnings. The application targets Python 3.12 and relies on audioop.

Used isolated disposable PostgreSQL 16 and Redis, with the application role for runtime and an admin connection for migrations. Alembic upgraded to head. The Render build command `uv sync --locked --package jkr-api --package jkr-voice-worker --no-dev` succeeded in a separate environment. Local Uvicorn returned HTTP 200 from /health and /health/db and shut down normally. CI results are tracked on the pull request.

## Limitations and telephone acceptance

Energy and transcript matching cannot reliably separate a TV, overlapping speakers, traffic or distorted playback. Exact matching may suppress a verbatim customer repetition. Quiet and steady-sound thresholds need handset calibration. Conflicting timezone expressions require restatement in workspace time. Short response rules are intentionally limited. The batch fallback lacks streaming partials. Nothing here validates production recognition or naturalness.

Use consented test calls after review. Keep audio and transcripts private. Compare with the same handset, network, workspace, voice profile and cache conditions.

- [ ] Try all five profiles. Answer the opening with yes, okay and native equivalents. Check introduction length, correct business details and language.
- [ ] Interrupt cached and uncached greetings and long answers. Check stop, wait, corrections, short fillers, echo, no stale audio, full first and last syllables, and a contextual reply.
- [ ] Try quiet speech, fan, traffic, metro and nearby voices. Pause after “Sunday at”. Verify no action from noise. For authorized recordings, label reference words and characters, score actual STT output and compare language, frame gaps and speech-end to final timings.
- [ ] Book Sunday at 5 p.m. IST, change days, ask a business question, resume and confirm. Check the calendar date, availability and one committed receipt. Exercise an occupied slot and failed tool. Confirm no invented booking or callback and unchanged consented WhatsApp behavior.
- [ ] Try confusion twice, gratitude twice, busy, rejection, unrelated questions and opt-out. Verify fresh consent after interruptions and no pressure to book.
- [ ] Compare backend STT, first token, commit to media and greeting separately. Collect p50/p95 and failures. Measure handset playback independently. Check 200–400 ms interruption stop and 1.5–2.5 s backend first media under comparable conditions.

## Rollback

Before merge, close the PR. If merged later, revert the V5 change through a reviewed PR against current main, run the speech and conversation suites, and release the previously verified API revision through the normal process. Drain active calls before switching revisions. No migration, provider or environment rollback is required. Never undo committed customer bookings or replay existing calls.

## Changed files
- `.github/workflows/spoken-language-regression.yml`
- `packages/conversation/jkr_conversation/appointment_confirmation.py`
- `packages/conversation/jkr_conversation/business_answers.py`
- `packages/conversation/jkr_conversation/engine.py`
- `packages/conversation/jkr_conversation/listening.py`
- `packages/conversation/jkr_conversation/prompt_builder.py`
- `packages/conversation/tests/test_voice_v5.py`
- `services/api/app/modules/live_call/transport/streaming_bridge.py`
- `services/api/app/modules/live_call/transport/transitional_bridge.py`
- `services/api/app/modules/live_call/transport/twilio_media_stream.py`
- `services/api/app/modules/live_call/turns/interruption_policy.py`
- `services/api/app/modules/live_call/turns/manager.py`
- `services/api/app/modules/live_call/turns/semantic.py`
- `services/api/app/modules/live_call/turns/vad.py`
- `services/api/tests/test_audio_v5.py`
- `tests/tools/voice_v5_offline.py`
- `VOICE_INTELLIGENCE_V5_REPORT.md`
