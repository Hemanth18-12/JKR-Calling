# Internal tool callbacks and safe Test Lab

The Dograh callback routes `/internal/tools/*` and `/api/v1/internal/tools/*`
are authenticated service-to-service endpoints, not public browser controls.
Every call must include the `X-Internal-Token` header, the workspace UUID
(`workspace_id`) and the active call UUID (`call_session_id`). The API looks
up the attached contact and agent version; it never selects a default
workspace, invents a contact or accepts another recipient's phone number.

In deployments, configure the same high-entropy `INTERNAL_SERVICE_TOKEN`
(at least 32 characters, not the known development value) in the API and
voice worker, plus the explicit trusted `JKR_API_URL` for the worker. Store
tokens in environment secrets, never in frontend code, source control,
workflow JSON or service logs. A missing/weak production value fails closed.
For external Dograh workflow deployments, the request adapter must supply
the header and valid call context too. These repository changes do not
configure your live environment.

Real booking must succeed using the exact confirmed date/time before the
agent says it succeeded. The WhatsApp callback reports pending only and
never sends arbitrary message text; actual notification routing occurs in
the consent-checked post-call pipeline. The transfer callback reports a
request, not a completed transfer.

Test Lab runs are simulations: no fabricated contact/phone, actual booking,
outbound WhatsApp/SMS, callback creation, or customer suppression. A
selected existing contact may be used as conversational context, not as a
messaging target.

The appointment integration tests require an explicitly provisioned local
disposable PostgreSQL database supplied as `JKR_TEST_DATABASE_URL`; they
skip rather than connect to an inherited or hosted URL. Credentials once
committed to history may remain exposed after removal from the current
file; rotate/revoke these using the database provider after coordinating
the production connection update.
