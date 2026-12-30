# Provider configuration and cost review

Production settings, keys, entitlements, invoices and retention agreements were not inspected. The owner reported enabling Twilio streams, streaming STT, next-turn batch fallback, streaming TTS and LLM, hybrid endpointing, local VAD, interruptions and Saaras v4. Verify the active revision and effective routes on each test call. All external providers were mocked or disabled locally.

| Capability | Implementation and activation | Evidence and open gate |
| --- | --- | --- |
| Twilio | Record default, bidirectional Media Streams opt-in. Dedicated inbound mapping disabled by default. | Signed local fixtures, mulaw 8 kHz playback, clear and mark tests. Verify regional number, concurrency, WSS and call duration. |
| Sarvam STT | Saaras v3 realtime compatibility and optional v4. Batch recovery uses the next eligible utterance. | Mocks only. Pin Telugu-English to te-IN with codemix, Hindi-English to hi-IN with codemix. Pure profiles transcribe. Verify requested language and actual transcript after switching languages. |
| Groq STT | Optional batch fallback only. Select whisper-large-v3-turbo or whisper-large-v3. | Mocked. Compare exact names, numbers, switches and short responses on authorized audio before deciding. |
| EnergyVAD and Silero | Energy default when enabled. Optional CPU-only local ONNX model via SILERO_ONNX_PATH. | Local synthetic comparison in [voice measurements](VOICE_PERFORMANCE.md). Validate model provenance, pin dependencies and monitor event-loop lag and memory per concurrent call. |
| OpenAI | Existing extraction and generation client. TURN_UNDERSTANDING_MODEL and CONVERSATION_RESPONSE_MODEL default to gpt-4o-mini. | Mocked. Published fact paths avoid model calls. Test actual language and tools. |
| Groq GPT-OSS | Optional openai/gpt-oss-20b streaming only with low reasoning. OpenAI extraction remains available. | Mock reasoning suppression. Verify actual model limits and multilingual answers. |
| Sarvam and Cartesia TTS | TTS_PROVIDER chooses sarvam or cartesia when configured. Bulbul v3 or configured Sonic voice. Recovery can select another configured route. | Streaming mocks and local WAV fixtures. Verify pronunciation, selected speaker and voice fallback rights. |
| Twilio WhatsApp | Opt-in worker and approved content templates. | Mocked delivery lifecycle. See [setup](WHATSAPP_SETUP.md). |
| Google | Existing Firebase login, separate OAuth for Calendar and Sheets. | Local login and export fixtures. External tokens, consent and revocation require staging. |
| Gemini, Whisper.cpp | No new dependency or route. | Reassess only with comparative quality, resources and cost evidence. |

[Realtime STT](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/realtime-streaming) supports mono linear16 at 8 or 16 kHz and codemix on final transcripts. The bridge decodes Twilio mulaw to 8 kHz PCM16. It commits final transcripts. A short or quiet turn, provider rejection, missing final, timeout or dropped connection can all prevent recognition. The supplied failed calls have no provider error trace proving one cause. Record response category and timings without logging raw audio, tokens or phone numbers. See [Twilio events](https://www.twilio.com/docs/voice/media-streams/websocket-messages), [Bulbul](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/web-socket), [Cartesia](https://docs.cartesia.ai/2024-11-13/api-reference/tts/websocket), [Silero](https://github.com/snakers4/silero-vad) and [Groq reasoning](https://console.groq.com/docs/reasoning).

## Indicative metering

- [Sarvam pay as you go](https://www.sarvam.ai/api-pricing) lists ₹0.49 per STT minute and ₹3 per 1,000 Bulbul V3 WebSocket characters. One minute of audio and 500 generated characters would be ₹1.99 before telephony, model use and tax.
- [Groq models](https://console.groq.com/docs/models) lists $0.04 per audio hour for Turbo and $0.111 for full V3. GPT-OSS 20B costs $0.17 per million input tokens and $0.36 per million output tokens. A 1,000 input and 200 output token example is $0.000242. Developer limits listed for the two speech models are 400 and 300 requests per minute respectively with 100 MB maximum files. Account quotas, minimum billing and model access must be checked separately.
- [Twilio India](https://www.twilio.com/en-us/voice/pricing/in) lists $0.0496 per outbound mobile minute. Confirm origination restrictions, number rental, media streaming, recording and transfer costs separately. [WhatsApp](https://www.twilio.com/en-us/whatsapp/pricing) adds $0.005 per inbound or outbound message plus applicable Meta template fees. Review the actual OpenAI and Cartesia contracts when selected.

Prices can change. No free quota is assumed. Existing wallet conversion remains one coin per second. Before launch approve the processors for audio, transcripts, prompts, phone numbers and optional customer data, including their regions, retention, deletion, service tiers and training policies. Review [Groq data controls](https://console.groq.com/docs/your-data) and each account's signed terms. Disable unapproved fallback routes by withholding credentials.
