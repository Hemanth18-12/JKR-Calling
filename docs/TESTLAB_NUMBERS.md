# Workspace Test Lab numbers

## Diagnosis

On the initial read the Render API public health response reported commit dd979ed and business-v3, matching main after PR #28. GitHub also recorded a production deployment at that SHA. Neither reveals the dashboard variables. Check the API origin used by the web rewrite and compare its /health git_commit to the desired release before debugging a deployment.

The old form sent to_number. The server normalized the destination, then compared it against the whole validated AUTHORIZED_TEST_NUMBERS list. A wildcard, missing plus or malformed sibling invalidated every entry. Literal enclosing quotes pasted into Render also caused a mismatch. Whitespace around entries and trailing empty fields already worked. A second readiness check independently required a valid nonempty list. The exact private value behind the reported rejection was unavailable.

Pydantic reads process variables ahead of the repository .env file. Settings are cached for the process lifetime. Check the API service and environment, remove stale overrides and restart it after configuration changes. A single matching pair of outer CSV quotes is now tolerated. Use plain ASCII E.164 numbers separated by commas. Never add a wildcard. A malformed list still grants nothing. Test Lab reports that problem without returning the list. A workspace verification can independently authorize the destination when enabled. A missing or invalid administrator list then becomes a readiness warning. Readiness alone grants no permission.

## Deployment and rollback

1. Back up the target database. Use a disposable staging database and separate Redis. Keep ENABLE_LIVE_CALLS=false and TESTLAB_VERIFIED_NUMBERS_ENABLED=false. Omit provider credentials for offline testing. The API never edits Render.
2. Using the DDL owner in MIGRATIONS_DATABASE_URL_SYNC from the repository root, run `uv run --package jkr-api alembic -c packages/db/alembic.ini upgrade head` followed by `uv run --package jkr-api alembic -c packages/db/alembic.ini current`. Expect 7bc612ae9031 after 0ba34bc791d1. The normal Render start command already upgrades head. Ensure DATABASE_URL uses restricted jkr_app without superuser or BYPASSRLS. Confirm FORCE ROW LEVEL SECURITY and the workspace policy on test_destinations.
3. Deploy the API before the web revision when approved. Android uses the same hosted Test Lab through its Trusted Web Activity. No SMS-reading permission or native secret is required. No new Vercel variable is required. Keep API_BASE_URL pointed to the matching API.
4. For rollback first disable verification and calls. Leave the additive table intact. Roll back the web and API together. Downgrading to 0ba34bc791d1 drops all workspace grants and challenges. Only do so with an approved backup and recovery plan.

## One-time Render API settings

```dotenv
TESTLAB_VERIFIED_NUMBERS_ENABLED=false
TESTLAB_OTP_SECRET=
TESTLAB_SMS_SERVICE_SID=
TESTLAB_SMS_REGIONS=
AUTHORIZED_TEST_NUMBERS=
ENABLE_LIVE_CALLS=false
```

Preserve any valid administrator list. Keep the existing DATABASE_URL, REDIS_URL, SESSION_SECRET and V3 configuration. When live SMS spending is approved, set a new independent random secret of at least 32 characters (for example, the output of `openssl rand -hex 32`), a Twilio Messaging Service SID beginning with MG, and permitted ISO region codes such as IN,US. Confirm TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN, sender registration, geographic permissions, fraud protection, budget alerts and template eligibility for each country. Set TESTLAB_VERIFIED_NUMBERS_ENABLED=true only after these checks. SMS can incur charges independently of ENABLE_LIVE_CALLS. Do not enter example placeholders as credentials. No provider-side costs or delivery rates were tested. See the [Twilio Messages API](https://www.twilio.com/docs/messaging/api/message-resource).

To pause new SMS while keeping existing grants usable, clear TESTLAB_SMS_REGIONS. That also pauses code checks. Turning the feature flag off disables both new verification and use of existing workspace grants. It leaves administrator grants intact. Rotating the secret invalidates pending codes and changes Redis quota keys. Coordinate rotation with a pause in requests.

## Access and safety

- All destination endpoints require calls:test and workspace membership under the existing permission system. A verified number is shared with this workspace's testers. Only the requester can verify or resend that challenge by ID. Access to workspace test calls does not grant campaign consent, marketing permission or a suppression override.
- POST /api/v1/live-call/destinations accepts phone with country code and consent=true, or destination_id and consent=true for resend. GET lists masked numbers. POST /api/v1/live-call/destinations/{id}/verify accepts a six-digit code string. DELETE /api/v1/live-call/destinations/{id} removes the workspace record. Supply workspace_id as a query parameter. For calls supply exactly one of destination_id and to_number with agent_id. Manual input must include the international prefix.
- Six-digit codes expire in five minutes and allow five attempts. HMAC binds the code to the actor, workspace, record, phone and expiry. Row locks serialize checks. Success clears the digest. A new challenge replaces the prior one. Redis limits dispatch to one per minute and three per hour per destination across workspaces, six hourly per user, twelve per workspace and sixty per deployment sharing the secret and Redis. Failures consume quota. Redis failure blocks dispatch. No automatic SMS retries.
- Test calls have a 30-second destination cooldown, ten requests per destination per hour and thirty per workspace per hour. A failed admission can consume quota. Call admission still checks live enablement, published agent, provider readiness, suppression, active call and wallet reservation. Removal prevents subsequent use of the workspace grant. It cannot cancel an admitted call or revoke an independent administrator entry.
- The database stores the canonical phone for dialing. The UI receives a masked label and opaque ID. Audit events include actor, workspace, resource ID and outcome. Restrict database and backup access, disable sensitive request-body logging, and review retention. Expired records appear failed. Records persist until removed or the workspace is deleted. Revoke numbers that change owners. A submitted SMS does not establish delivery. SMS possession alone cannot prevent a SIM swap or a shared device.

## Manual acceptance

1. Run `services/api/tests/test_lab_destinations.py` with pytest against disposable local PostgreSQL and Redis. Set JKR_TEST_DATABASE_URL and DATABASE_URL to the same restricted asyncpg URL, REDIS_URL to local Redis, and APP_ENV=test. Tests replace delivery with a fake sink. The separate HTTP adapter test uses MockTransport. Never use real credentials.
2. Use the offline browser harness in tests/e2e/offline-layout.cjs with a local web build pointing to the fixture API on port 18980 and the web server on 18981. At desktop and phone widths open Test Lab, add an international number, grant permission, enter the wrong code and then the fixture code. Confirm verified selection, separate call consent and removal. Fixture codes are only recognized by the browser fixture.
3. Verify a second workspace cannot list, verify, select or remove the first workspace's destination. Check replay, expiration, resend cooldown, duplicate submission, suppression, empty wallet and disabled calling. Confirm a valid exact admin entry still works when verification is off.
4. After separate approval only, confirm actual SMS receipt, device keyboard behavior, Android sign-in, and a single consenting call with a spending cap. Check wallet settlement and revoke the number. These live checks remain outstanding.
