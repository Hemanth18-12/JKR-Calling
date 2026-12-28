# Database and integration readiness

## Database deployment

The original Alembic chain attempted to alter coin transaction and top-up tables
that it had not created. Historical revisions now ensure the missing legacy
schema exists, and the new repair revision `af410c52bb18` also repairs databases
already stamped at the previous head. The repair is additive: it preserves
existing balances, transactions, top-ups, and verification records. It does not
enable RLS on legacy coin tables or replace existing application authorization.
Duplicate legacy transaction identifiers are reconciled before adding the unique
constraint; review historic duplicate records during staging validation.

Before deploying:

1. Back up PostgreSQL and verify the restore procedure.
2. Clone production to an isolated staging database. Run the existing deployment
   migration command (`alembic upgrade head`) using the migration owner's
   connection, not the restricted application role.
3. Check `alembic current` against head `af410c52bb18`, and verify the application
   can access its tables. Compare existing wallet balances, top-ups, and OTP flows
   with the backup. Inspect logs rather than assuming deployment success.
4. Repeat on production only after staging review. The repair's downgrade
   deliberately retains recovered tables/data; use a verified backup if rollback
   of data is necessary. No production database was accessed for this change.

Regression coverage uses actual disposable PostgreSQL databases, a fresh complete
migration, older schemas with existing coin data, and an already-stamped schema.

## Manual integration acceptance checklist

Use a staging workspace, synthetic contacts, and test destinations. Do not send
unsolicited real messages or point tests to production automation.

| Integration | Acceptance test |
|---|---|
| Google sign-in | Existing Firebase login is unchanged. |
| Calendar / Sheets | Built-in calendar links and CSV remain available without OAuth. For automatic provider sync, configure the separate Google OAuth client variables `GOOGLE_INTEGRATIONS_CLIENT_ID` / `GOOGLE_INTEGRATIONS_CLIENT_SECRET`; register `APP_BASE_URL/api/v1/integrations/google/callback` as the exact redirect. Authorize a test Google account, select a writable target, confirm an actual event or sheet row, then disconnect. Do not reuse or alter the Firebase login setup. |
| Webhooks | Save a public HTTPS test receiver and signing secret, click Test, confirm that the real signature verifies and that the payload is a test event; confirm delivery on a sandbox completed call. Unsaved receiver tests are unsigned. Private/local destinations are rejected; avoid URL secrets and configure outbound network controls as defense in depth. |
| n8n | Activate a test workflow with a production webhook URL (not the temporary webhook-test URL). Connect using the instance URL and receiver URL. Confirm a synthetic integration.test event, followed by a completed-call event. The test can trigger the workflow, so use an isolated test workflow. |
| HubSpot / custom CRM | Use a test CRM or receiver. Connect and inspect the synthetic verification contact/event. Complete a test call for an opted-in, nonsuppressed qualified contact and verify the record is created or updated. Repeat to check deduplication and inspect last-error status on rejection. |
| Calendar download / CSV | Download the signed ICS link and confirm calendar details, expiration, and access boundaries. Export a known UTC appointment and verify its IST time and safe spreadsheet text. |
| Meta Lead Ads | Verify the Page identity with a valid token. This is account verification only; automated inbound lead ingestion and webhook subscription are not implemented. |
| Meta WhatsApp | Verify the WABA identity with a valid token. This is account verification only; workspace-specific Meta template delivery and inbound processing are not implemented. Existing separate Twilio delivery is not validated here. |

Provider requests in automated tests use mocks. Live Google OAuth, CRM, n8n,
Meta credentials and provider delivery need manual staging verification. Database
tests and mocked integrations do not constitute production readiness.
