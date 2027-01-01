# Appointment confirmations on WhatsApp

A successful booking saves one notification task in the same transaction. The API worker can only claim committed work. The voice conversation never waits for Twilio. No database migration is required.

## Before enabling delivery

- Enable the workspace send_whatsapp tool and allow it on the booking agent. Keep simulation enabled for offline tests.
- Obtain explicit permission to send transactional WhatsApp messages. An operator records it in Contacts through POST /api/v1/contacts/{contact_id}/consent with source `whatsapp_opt_in` and purpose `appointment_reminder`, `service` or `transactional`. Record real evidence and expiry where applicable. A phone call or Sandbox join alone does not grant consent. A blocked booking with delivery state `awaiting_consent` can resume when this opt-in is recorded. Suppression, expiry, current slot and ownership are checked again before submission.
- Publish the correct public branch name, address and Google Maps share URL in the agent business profile. Verify the pin yourself. The app checks the URL and snapshots a unique branch at booking. Ambiguous or conflicting branches, unverified free-text locations and appointments without a published branch omit the link. A template uses a dash for absent location data. Appointment notes and medical reasons are never template variables.
- Configure the API on Render. Keep existing TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN from the sender project. Use WHATSAPP_PROVIDER=twilio and PUBLIC_WEBHOOK_BASE_URL=https://jkr-api.onrender.com for this deployment. Preserve WHATSAPP_WEBHOOK_SECRET for the separate webhook integration. Twilio appointment status callbacks use the auth token and X-Twilio-Signature over the exact public URL and form.
- Leave APPOINTMENT_WHATSAPP_ENABLED=false until review. Reconcile pending work before enabling. Setting it to true starts the asynchronous worker and may incur charges. Roll back by disabling the flag and reconciling sending or submitted tasks against Twilio before any retry.

## Sandbox in isolated staging

1. Follow the [Twilio Sandbox instructions](https://www.twilio.com/docs/whatsapp/sandbox). Check that the authorized number is listed under Sandbox Participants. Use the exact join code for this account.
2. Set TWILIO_WHATSAPP_FROM=whatsapp:+14155238886, TWILIO_WHATSAPP_SANDBOX_RECIPIENT to that single E.164 recipient without a prefix, and TWILIO_WHATSAPP_SANDBOX_JOINED_AT to the actual received timestamp in ISO 8601 with offset. Never advance it without a new successful join. Clear these settings immediately if the user leaves. Membership is operator-attested, not polled.
3. The worker skips other recipients and pre-join jobs. Within 24 hours of the join it uses localized free-form text. After that, until the three-day enrollment expires, only booking/reminder jobs can use TWILIO_WHATSAPP_SANDBOX_REMINDER_CONTENT_SID. Copy the pre-approved appointment reminder HX identifier from Twilio if available. Its two variables are date and time. It cannot include a custom link. Leave unset to fail closed. Never submit a custom Sandbox template.
4. Keep the worker off until a billable test is authorized. Use an isolated database and a single authorized future booking. Check one submission and its signed delivery update. A submitted or sent message has no delivery guarantee.

## Registered production sender

Follow [Twilio sender registration](https://www.twilio.com/docs/whatsapp/self-sign-up) for your own business or [ISV onboarding](https://www.twilio.com/docs/whatsapp/isv/register-senders) when registering customers. This worker has one configured sender per environment. Do not use it across unrelated businesses without appropriate registration and sender routing. Replace TWILIO_WHATSAPP_FROM with whatsapp:+ followed by the registered international number. Remove all Sandbox-only settings.

Open Messaging → Content Template Builder → Create new → Text. Create one utility template per language. Supply non-sensitive sample values, submit for WhatsApp approval and check the approved language, sender account and variable order in Console. Set each approved Content SID (HX followed by 32 hex characters) on Render. Syntactic checks cannot establish remote approval. Follow [Twilio variable rules](https://www.twilio.com/docs/content/using-variables-with-content-api).

| Render key | Suggested template text |
| --- | --- |
| TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_EN | Your appointment at {{1}} is confirmed for {{2}} at {{3}}. Location and directions — {{4}}. Booking reference — {{5}}. Thank you, {{6}}. {{7}} Please keep this confirmation. |
| TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_TE | {{1}}లో మీ అపాయింట్‌మెంట్ {{2}} తేదీన {{3}}కు ఖరారైంది. చిరునామా, దారి — {{4}}. బుకింగ్ నంబర్ — {{5}}. ధన్యవాదాలు {{6}} గారు. {{7}} ఈ సందేశాన్ని భద్రపరచుకోండి. |
| TWILIO_WHATSAPP_APPOINTMENT_CONTENT_SID_HI | {{1}} में आपकी अपॉइंटमेंट {{2}} को {{3}} पर पक्की हो गई है। पता और रास्ता — {{4}}। बुकिंग नंबर — {{5}}। धन्यवाद, {{6}}। {{7}} यह संदेश संभाल कर रखें। |

Use line breaks after the location variable to keep punctuation outside the link. The seven variables are business, date, workspace-local time with zone, branch/address/Maps link, reference, customer and instructions. Route replies to staff before inviting reschedule requests. The approved English template is the fallback for missing localized templates. For other actions replace APPOINTMENT_CONTENT with APPOINTMENT_RESCHEDULED_CONTENT, APPOINTMENT_CANCELLED_CONTENT or APPOINTMENT_REMINDER_CONTENT. Use matching action wording and an action label in field seven. Never reuse a confirmation template for cancellation.

Separate requested directions use TWILIO_WHATSAPP_LOCATION_CONTENT_SID_EN, TWILIO_WHATSAPP_LOCATION_CONTENT_SID_TE and TWILIO_WHATSAPP_LOCATION_CONTENT_SID_HI with three fields in order — branch name, address and Maps link. No separate location message is required for a booking.

## Delivery verification

Check the signed POST to /api/v1/appointments/whatsapp/status/{workspace_id}/{task_id}. Match the stored provider message ID, workspace and task. A failed booking must produce no message. Confirm stale jobs are superseded on changes. Only explicit HTTP 429 rejections are retried, at most twice. Investigate timeouts and interrupted sends before manual intervention.
