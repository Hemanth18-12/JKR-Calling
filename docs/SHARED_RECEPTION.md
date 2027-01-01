# Shared Twilio reception

This is an opt-in release candidate. Keep production routing on JKR LiveKit Trunk until the owner approves a release and a cutover. The existing [dedicated route](INBOUND_CALLING.md) remains available. No new telephone number, SIP trunk, Android build, or outbound allowlist entry is needed for shared inbound calls.

## Operator setup

1. Back up the database and record the current US1 number configuration, trunk assignment, webhook URLs, methods, fallback and status settings. Keep the trunk itself. Start with an isolated database, Redis 7 and staging deployment, with shared reception disabled.
2. Use the existing Render build and startup commands from render.yaml under services/api. Run `uv run --no-sync alembic -c ../../packages/db/alembic.ini upgrade head` with the schema owner connection. Verify `alembic current` shows 4bc39a338add. Revision 21c47d8a1f32 adds forced-RLS incoming_agents, indexed names and the restricted incoming_candidates function. Revision 4bc39a338add adds forced-RLS single-use reception_tickets. Use a separate, non-owner runtime role jkr_app without BYPASSRLS. Never use the migration credentials for serving traffic.
3. Check /health and /health/db, then test signed synthetic forms against staging. Unsigned POSTs to all three endpoints must return 403. Verify the agent settings endpoint requires authentication and agents:publish. Keep staging isolated from real providers.
4. In the agent's Incoming Calls tab choose an active published agent, shared number, unique public display name and approved aliases including local-script spellings. Add local answering windows for each open day, split overnight shifts at midnight and verify workspace time zone. Choose 30–3600 seconds, callback preference, and closed-hours policy. Save explicitly. An agent has one mode. An existing dedicated route works without a settings row. Once saved, dedicated mode needs both the assigned operator number and the operator route, and both schedules must allow the call. A disabled row blocks it.
5. After approval, keep the existing voice configuration. Set the following on the Render API service when ready to enable the shared number. The array below assumes the current array is empty. If other dedicated routes exist, append this object once to their array. Duplicate numbers fail closed.

```dotenv
TWILIO_INBOUND_ROUTES=[{"mode":"shared","number":"+19453058074"}]
SHARED_RECEPTION_ENABLED=true
ENABLE_LIVE_CALLS=true
TWILIO_VOICE_TRANSPORT=media_stream
PUBLIC_WEBHOOK_BASE_URL=https://jkr-api.onrender.com
AUTO_START_VOICE_WORKER=false
```

Only the first two entries are reception-specific. Verify existing TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN for the number's account, a stable random SESSION_SECRET of at least 32 characters, DATABASE_URL, MIGRATIONS_DATABASE_URL_SYNC and REDIS_URL. Preserve TWILIO_FROM_NUMBER, AUTHORIZED_TEST_NUMBERS, the current provider credentials, STT_MODE, TTS_MODE, LLM_RESPONSE_MODE and existing signed WebSocket configuration. The API derives wss://jkr-api.onrender.com from the public HTTPS origin. No Vercel variable change. Enabling live calls also affects outbound flows. Keep all existing authorization gates. Configuration checks cannot verify paid provider access.

## Twilio console after separate approval

In the correct account and US1 region open Phone Numbers → Manage → Active numbers → +19453058074. Under Voice configuration change the number from SIP Trunk to Webhook routing, clearing its trunk association and any Voice Application override. A trunk takes precedence over the voice URL. Keep the previous settings for rollback.

| Event | Method | URL |
| --- | --- | --- |
| A call comes in | POST | https://jkr-api.onrender.com/api/v1/live-call/webhooks/twilio/inbound |
| Call status changes | POST | https://jkr-api.onrender.com/api/v1/live-call/webhooks/twilio/inbound/status |

Save and verify both methods and the exact URLs without trailing slashes, redirects or query strings. Do not point a fallback back to the same handler. Leave messaging settings untouched. The server generates the gather action under /inbound/select/{nonce} and the signed Media Streams URL. Never paste those into the dashboard. Verify the actual callback fields, including inbound direction, AccountSid, To, From and CallSid, and the account's available recognition languages before rollout.

References: [Twilio number routing](https://www.twilio.com/docs/phone-numbers/api/incomingphonenumber-resource), [Gather](https://www.twilio.com/docs/voice/twiml/gather), [Connect and Stream](https://www.twilio.com/docs/voice/twiml/stream), [webhook validation](https://www.twilio.com/docs/usage/webhooks/webhooks-security).

## Routing, costs and failure handling

- JKR pays for the initial Twilio connection, Say and Gather. No workspace, wallet, transcript or contact is created during selection. Twilio can charge for unsuccessful attempts. Opening instructions are English. Speak the name or choose 1 English, 2 Telugu-English, 3 Hindi-English, 4 Telugu or 5 Hindi, then say the name. A digit counts as a gather attempt. Without a language selection, initial recognition is en-IN and handoff uses the agent default. Mixed profiles use the corresponding base language for Gather. Verify recognition in the actual Twilio account. Enter Telugu and Hindi aliases explicitly. No automatic transliteration is guaranteed.
- Each action uses a signed unique URL, a locked database ticket, destination and caller binding. Reception allows three gathers, four seconds of silence per prompt and a 35-second server admission deadline. Twilio can continue listening to ongoing speech for up to 60 seconds in a gather. The deadline rejects late callbacks and does not cut off provider audio already in progress. Redis limits starts to three per caller per minute, 30 total per minute, 100 per 24 hours, and 90 actions per minute per deployment secret. These are fixed windows and reset on cache loss. Withheld identities share a bucket. Set operator budget alerts separately. Do not rotate the signing secret during calls.
- Search uses normalized names, approved aliases and bounded fuzzy comparisons. More than 64 indexed candidates or more than five matches fails closed. Two or three distinct matching names allow explicit keypad selection. Other ambiguous cases ask for a fuller name. A shared number cannot authenticate business ownership. Operators should review duplicate and misleading listings. Do not use private data in aliases.
- Once selected, the server checks active publication, profile, time zone, hours, speech configuration and wallet under the selected workspace. It connects the same CallSid to the existing Media Streams handler with a scoped token. No cross-workspace switch is supported. Call again to change business. The selected published version supplies the objective, profile, knowledge scope and policy. No stored customer history is read into the prompt.
- Only the selected wallet is reserved. One call per wallet, existing trial rules, shortest of wallet seconds, policy duration and configured maximum. Metering begins at business media answer. A terminal status never charges the full shared Twilio duration. Existing locked settlement charges zero for failed or greeting-only calls. Verify the ledger after disconnect. If both disconnect and status are lost, use the billing manager's wallet reconciliation after the 15-minute threshold and configured call limit. POST /api/v1/coins/reconcile checks stale calls. For configured inbound sessions it caps usage at the last recorded customer turn. Terminal callbacks clear ticket data and retain a keyed SID fingerprint against replay. Missing terminal callbacks can leave expired data in PostgreSQL. Monitor retention and storage.
- Existing confirmed appointments require staff identity verification for changes. Caller ID alone cannot authorize modification. A caller can change a proposed time before confirmation. A callback requires the configured preference, contactable caller, supported handoff policy and request. No direct live transfer or automatic existing-appointment edits.

## Manual acceptance and rollback

1. Before any live test, use the text preview to check a business fact, related definition, unrelated programming question, proposed slot correction and decline. Check two workspaces with distinct profiles, hours and credentials.
2. After release approval use one authorized inbound test. Select the intended alias, check the greeting, address and fee, interrupt a reply and ask a follow-up. Verify only that workspace receives the call log. If testing booking, use a test workspace with notifications disabled, authorize an exact available slot and verify a single stored receipt. Check wallet release, business-only duration and no duplicate debit.
3. During staged validation also check unknown and similar names, closed and disabled businesses, insufficient balance, early hangup, language selection and duplicate signed callbacks. Verify an outbound Test Lab call still uses its published profile and never repeats the interest gate after booking intent. Compare real audio onset separately from local timings.
4. Roll back by restoring the number's original US1 JKR LiveKit Trunk assignment and prior status configuration first. Set SHARED_RECEPTION_ENABLED=false. Retain the route, credentials and callback handler while existing calls drain. Check for open reservations and reconcile if necessary. Restore TWILIO_INBOUND_ROUTES=[] if originally empty, or the original dedicated array. Restore the previous application deployment if needed. Leave the additive tables intact. A schema downgrade destroys settings and replay protection.
