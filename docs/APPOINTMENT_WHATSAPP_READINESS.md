# Appointment and WhatsApp confirmation

JKR records the booking first. A call-linked appointment confirmation is handled
by post-call intelligence after the voice interaction, not synchronously while
the caller is waiting. A manual appointment creates a follow-up record itself.
Both paths require the same enabled WhatsApp tool, workspace/contact ownership,
and recorded WhatsApp opt-in with an appropriate, unexpired consent purpose.
Creating a contact or accepting a phone call does not silently grant opt-in.

## Render configuration

Set these on the API service (and intelligence worker, if one is deployed).

| Variable | Required value |
| --- | --- |
| `TWILIO_ACCOUNT_SID` | Your own Twilio Account SID |
| `TWILIO_AUTH_TOKEN` | Your account's auth token (secret) |
| `TWILIO_WHATSAPP_FROM` | Your approved WhatsApp sender in E.164 format, or your joined Twilio sandbox sender when testing |
| `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN` | Approved English Content SID beginning with HX |
| `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE` | Optional approved Telugu Content SID |
| `TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_HI` | Optional approved Hindi Content SID |
| `API_BASE_URL`, `SESSION_SECRET` | Existing API origin and signing secret for optional signed calendar links |

The English Content SID can also be set as
`TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID`. Without an approved template,
a real appointment confirmation fails safely and stays visible as a failed
follow-up; it is not silently marked delivered. If a localized SID is absent,
JKR uses the configured English template.

### Create the content template in Twilio

In the Content Template Builder, choose WhatsApp text content and submit it
for WhatsApp approval (utility category, subject to Meta's review and rules).
Use the four variables in order. The same placeholders are used in each language.

English:

> Your appointment with {{1}} is confirmed. Date: {{2}}. Time: {{3}}. Location: {{4}}. Thank you.

Telugu:

> {{1}} నుండి మీ అపాయింట్‌మెంట్ నిర్ధారించబడింది. తేదీ: {{2}}. సమయం: {{3}}. స్థలం: {{4}}. ధన్యవాదాలు.

Hindi:

> {{1}} की ओर से आपकी अपॉइंटमेंट की पुष्टि हो गई है। तारीख: {{2}}। समय: {{3}}। स्थान: {{4}}। धन्यवाद।

Variables: workspace/business name, appointment date, workspace-local time
(including timezone), and known location. No fictitious clinic is inserted.
The approved template must be used with the actual sender/account. A voice call
is not evidence of a WhatsApp customer-service session. See [Twilio's
template delivery documentation](https://www.twilio.com/docs/content/send-templates-created-with-the-content-template-builder)
and [error 63016](https://www.twilio.com/docs/api/errors/63016).

### Manual acceptance check (using only your own test phone)

1. Redeploy the API, verify /health and /health/db.
2. Enable the send WhatsApp tool in the workspace and the relevant agent.
3. Record the test recipient's genuine WhatsApp opt-in in Contacts/Consent,
   with purpose appointment reminder, transactional, or service. Revoked,
   expired, or suppressed contacts must not receive a message.
4. In a live test call, confirm an exact future appointment date and time.
   Verify that the appointment row exists, the call ends, and one follow-up
   appears. A cancelled or unpersisted appointment cannot produce a
   confirmation. A test/simulated call does not send real provider messages or
   sync external calendar, sheets, CRM or n8n events.
5. Inspect the follow-up status and Twilio Message SID in the provider console.
   Confirm only one message arrived with the correct time and location.
6. Verify the calendar links in the follow-up payload. A signed .ics link is
   generated when API_BASE_URL and SESSION_SECRET are configured.

### Meaning of the statuses

- `submitted`: Twilio accepted the request; the follow-up remains pending.
  This is not delivery confirmation.
- `sent`: Twilio reported sent, delivered or read in its initial API response.
  The exact handset delivery/read status must still be checked in Twilio.
- `mock_sent`: explicit local simulation, no provider traffic.
- `failed`: blocked or unsuccessful, with a diagnostic in the follow-up.
  Do not automatically send a text through a different channel.

General non-appointment WhatsApp sends require a separately recorded marketing
opt-in, and free-form text is still subject to the provider's session window.
Additional approved templates are necessary for out-of-session lead marketing.
This change does not implement asynchronous Twilio delivery-status callbacks or
a durable transactional outbox; provider-accepted requests and database writes
cannot be atomic across a crash. The call-row lock, stable appointment tool key,
and existing task check prevent ordinary concurrent/repeated post-call
processing from submitting duplicates. Verify an uncertain provider outcome
before manual retrying. No live recipient or provider was contacted by these
automated tests.
