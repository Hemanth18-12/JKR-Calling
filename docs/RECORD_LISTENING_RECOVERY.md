# Record transport listening recovery

Twilio's Record action is sent when capture finishes, but the associated media can still be unavailable when the webhook arrives. Its voice webhook has a 15-second response cap. A turn previously waited in that one request for audio publication, transcription, reply generation, tools and speech synthesis.

This change keeps the fast path (up to two seconds of backend processing) and otherwise returns a one-second Pause and authenticated POST Redirect to a reply endpoint. The matching recording's result is reused on callback retries to avoid duplicate provider calls. The processing deadline is 28 seconds, after which the call reports a technical issue rather than looping indefinitely. Redis stores transient TwiML results, not recording audio. Worker restart during a pending turn is handled by the bounded timeout; this is not a durable background queue.

Record capture has a four-second silence threshold and explicit # DTMF terminator instead of every digit; that helps callers who pause before answering, but the same threshold applies to trailing silence. Record fetch retries with a ten-second total deadline after transient errors or unavailable media. A genuine speech exchange is required before labeling a connected call a completed conversation; provider hangup during speech preparation will stop additional business actions.

References:
- https://www.twilio.com/docs/voice/twiml/record
- https://www.twilio.com/docs/api/errors/31408
- https://www.twilio.com/docs/usage/webhooks/webhooks-connection-overrides

## Verification

Only mocked/offline unit tests were run. No real phone call, transcription, synthesis or message was requested. To manually test after deployment, publish an agent, choose the requested language, place **one** authorized test call to your own phone, wait for the beep and answer with a natural short sentence. Check that the call records a Customer turn, then an assistant reply. If not, use the actual audio-input diagnostic event in the resulting call details to see whether capture, decoding, or speech recognition failed. Do not keep redialing if the cause is provider configuration or quota.

The existing Record transport cannot meet a guaranteed 1–2-second full reply latency because it records a clip and waits for silence before backend processing. The existing opt-in Media Streams transport is the path for live barge-in and lower latency, but requires a separate user-authorized live validation before switching production. No production transport setting is changed here.
