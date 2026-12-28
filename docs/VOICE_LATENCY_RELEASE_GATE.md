# Voice latency and reliability release gate

Target: the caller should hear the first meaningful response in one to two
seconds, with three seconds as the desired upper bound. No simulated,
provider-internal timing or local test result establishes that target on
a real phone call.

## Verified changes

- Serial batch STT and TTS recovery use a six-second operation deadline.
  A preferred route has at most 2.5 seconds while other configured routes
  remain; the final route can use the remaining budget. External call
  cancellation propagates, and calls are not raced against one another,
  avoiding intentionally duplicated billable requests.
- Streaming STT opening/reconnect waits are bounded to 2.5 seconds per
  handshake and six seconds per outage, including retry backoff. Missing
  STT credentials immediately follow the configured batch/stop policy.
  The call-start configuration guard prevents dialing when no recognized
  speech route is configured; configuration presence is not provider health.
- A streaming TTS connection that takes over three seconds to establish
  falls back to batch. A reply with no audio after three seconds of
  waiting after flush fails over rather than waiting the entire existing
  30-second completion allowance. Empty provider audio and marker-only
  completion are not treated as speech. A no-audio failure retires the
  old streaming provider for the rest of the call, preventing late
  connection-scoped audio from being attributed to future turns.
- Batch Media Stream recognition now uses the same 16kHz mono PCM
  preparation as Record. Provider errors and unusable transcripts use
  localized English, Hindi or Telugu retry prompts instead of fabricating
  customer turns. After three successive failures the audio failure is
  recorded distinctly from a successful completed call.
- The WebSocket supervisor watches sender, receiver, processor, and
  watchdog tasks; unexpected errors and prior failed-close status are
  reflected in call finalization. Log entries carry error types rather
  than provider response bodies.

These are failure ceilings, not normal-response performance guarantees.
Streaming provider opening and fallback may consume more than three
seconds, in addition to LLM, database, PSTN, and endpointing latency.
Record mode still has a two-second silence endpoint plus sequential API
round-trips. The existing default transport is intentionally preserved;
do not enable untested streaming or automatic barge-in for all callers.

## Staging plan

1. Resolve deployment/database and speech provider configuration first.
   Use the no-dial synthetic TTS/STT preflight in `docs/PROVIDER_RECOVERY_RUNBOOK.md`
   only with an authorized, funded provider account. Test all three
   languages. Review each provider's own dashboard and quota before calls.
2. On a staging instance, preserve the old environment values and
   test a small consenting sample using:
   - `TWILIO_VOICE_TRANSPORT=media_stream`, `STT_MODE=streaming`,
     `STT_STREAM_FAILURE_POLICY=batch_next_turn`.
   - `TTS_MODE=streaming`, `TTS_STREAM_FAILURE_POLICY=batch_fallback`,
     and `LLM_RESPONSE_MODE=streaming`.
   - Start with `TURN_DETECTION_MODE=provider`. Evaluate
     `TURN_DETECTION_MODE=hybrid`, `TURN_PROFILE=balanced`, and
     `LOCAL_VAD_ENABLED=true` only against recordings with permission.
     Keep `BARGE_IN_ENABLED=false` until interruptions have their own
     real-audio validation. Compare `CONVERSATION_ENGINE_MODE=fast` with
     the current mode for response and appointment-flow parity.
3. For each language, make at least 10 consented staging calls with
   quiet and normal background-noise conditions. Speak a short reply,
   a longer question, a real product question, an objection, a date/time,
   and an interruption. Include Telugu/Hindi native-script and code-mixed
   product terms. Confirm humans can understand pronunciation; synthetic
   transcript similarity alone does not evaluate naturalness or grammar.
4. Measure speech-end to first **audible** response with a recording
   captured by the consenting test caller. Record separate backend traces:
   STT route elapsed time, LLM first token, first speakable chunk, TTS
   first validated audio chunk, and Twilio mark acknowledgment. A mark
   acknowledges playback completion, not first audible sound. Compute
   per-language p50/p95; if p95 exceeds three seconds, treat the release
   as failing the latency target rather than dropping slow samples.
5. Confirm booking only after an explicit customer confirmation and
   a successful booking tool result. Verify persisted appointment and
   real authorized confirmation delivery in the dashboard. Ensure
   provider-failure retries do not generate appointments or claim
   a business action succeeded. Roll back staging settings if a
   failure causes silence, duplicate speech, language switching, or
   premature hangup.

Provider contracts: [Sarvam REST TTS](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/rest-api)
and [Cartesia Sonic 3.6](https://docs.cartesia.ai/build-with-cartesia/tts-models/latest)
document English, Hindi and Telugu support; actual voice availability and
account entitlements are independent of this implementation.

## Verification limits

234 isolated Python tests passed locally. This includes mocked HTTP
contracts, cancellation and timeouts, localized error recovery, streaming
routing, replay-protection and voice-persona behavior. PostgreSQL/Redis
integration scenarios and real provider authentication, audio quality,
customer-perceived latency and delivered WhatsApp messages have not been
verified here. No customers were dialed.
