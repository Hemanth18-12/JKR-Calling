# Inbound calls and public widget isolation

See [shared receptionist setup](SHARED_RECEPTION.md) for separately opted-in shared numbers.

## Dedicated inbound numbers

Inbound calls are disabled by default. They require a separately authorized, voice-capable Twilio number controlled by the business. A shared outbound caller ID does not select a tenant. No number was purchased and no provider endpoint was called during development.

1. An administrator verifies the business controls the dedicated number on the configured Twilio account. In the target workspace provision a unique active `phone_numbers.number_e164` with the `voice` capability and assign its ID to the published, active agent's `active_phone_number_id`. Use the workspace's IANA timezone. Ensure the business has approved the AI disclosure and consent process. The route flag is an operator attestation, not a provider ownership check.
2. Configure `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, a random `SESSION_SECRET` of at least 32 characters, `PUBLIC_WEBHOOK_BASE_URL` (HTTPS), `TWILIO_VOICE_TRANSPORT=media_stream`, configured speech providers, and `ENABLE_LIVE_CALLS=true` only after authorization. Keep outbound settings restricted. `AUTHORIZED_TEST_NUMBERS` governs outbound test calls only.
3. Set `TWILIO_INBOUND_ROUTES` to a JSON array. Each number may appear once. This fictional example accepts Monday and Tuesday calls between 09:00 and 17:00 local time, with a Monday lunch break.

```json
[{
  "number": "+12025550127",
  "workspace_id": "00000000-0000-4000-8000-000000000001",
  "agent_id": "00000000-0000-4000-8000-000000000002",
  "branch": "Example branch",
  "hours": {"0": ["09:00-12:00", "13:00-17:00"], "1": ["09:00-17:00"]}
}]
```

4. After approval configure Twilio to POST incoming voice requests to `/api/v1/live-call/webhooks/twilio/inbound` and terminal status events to `/api/v1/live-call/webhooks/twilio/inbound/status` on the exact public origin. Confirm both signatures, account, direction, destination, CallSid and the secure WebSocket handshake on staging. Keep the route and credentials in place until active calls settle. To stop ingress, disconnect the provider voice webhook first, drain calls, then set `TWILIO_INBOUND_ROUTES=[]`.

The signed destination selects a server-owned mapping, then RLS-scoped checks verify number, agent and version. A caller's number can associate a contact for booking but cannot reveal prior history. Withheld caller IDs have no linked contact. An authorized operator must verify identity before disclosing private details or changing prior bookings. No automated history disclosure, live transfer, voicemail, after-hours callback or missed-call messaging is enabled. Closed hours, ambiguous routing, missing credit, duplicate CallSid and active wallet reservations reject the call.

The same workspace reservation covers the stream. Its deadline is the minimum of available seconds, policy duration (default 300 seconds) and one hour. Normal disconnect, expiry and signed status processing use the existing locked finalizer. Calls without a customer turn release the reservation at zero usage. A provider may charge separately even when app usage is zero. Test missing callbacks, reconnects and carrier disconnect timing on staging before rollout. If neither a stream nor terminal callback arrives, review the existing stuck-call reconciliation procedure. Do not remove a route while callbacks are pending.

## Public website widget

Apply Alembic revision `0ba34bc791d1` using a migration owner distinct from `jkr_app`. No runtime BYPASSRLS privilege is needed. Foreign-key-backed UUID directories contain only resource ID and workspace ID. A transaction-local exact lookup selects one route, then tenant-scoped queries recheck ownership, published version and session type. A new publication ends sessions on older versions on their next message. Existing embed URLs work for active, published agents. The anonymous session UUID is a bearer capability. Keep it out of logs and third-party analytics. Apply edge rate limits and review anonymous booking permissions before exposing a widget. A public widget is not proof of customer identity.

Roll back the API before downgrading to `8d1c295e742b`. Downgrade drops only the directories, triggers and related functions. Prior restricted-role widget lookup will again fail closed.
