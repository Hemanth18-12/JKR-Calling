# Google sign-in and AI reliability review

Base revision: b06d4e5. This is a targeted reliability and security pass,
not a complete production audit.

## Deploying the Google sign-in fixes

1. In Vercel, set API_BASE_URL to the deployed API origin (without /api/v1).
   The existing deployment defaults to https://jkr-api.onrender.com.
2. In Firebase Authentication, enable Google as a sign-in provider and add
   the frontend hostname to Authorized Domains. Ensure the frontend project ID
   and the backend FIREBASE_PROJECT_ID match.
3. For browsers that block third-party storage, the Next.js rewrite now
   forwards /__/auth/* to the Firebase project's hosting endpoint. Set
   NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN to the frontend hostname and authorize
   https://<frontend-host>/__/auth/handler in the Google OAuth client.
   Redeploy after setting these values. This requires project owner access.
   See https://firebase.google.com/docs/auth/web/redirect-best-practices
4. Confirm /api/v1/health and /api/v1/health/db are reachable. Check migrations,
   database pool health, and the RBAC seed if workspace creation fails.
5. Test popup, redirect, first-time signup, repeat login, and logout with a
   real test account on desktop and mobile. Check that /auth/me succeeds.

## AI and calls

- Incomplete provider streams now report STREAM_INTERRUPTED instead of
  reporting completion; explicit SSE errors are surfaced as failures.
- JSON completion rejects non-object responses and permits the existing heuristic fallback.
- Unconfigured API instances now default to disabled live calls and an empty
  destination allowlist denies calls. Configure authorized numbers explicitly.
- Real telephony, provider and conversation quality tests require dedicated
  credentials, test numbers, and a database; none are exercised by this patch.

## Known gaps to prioritize

The older IMPLEMENTATION_CHECKLIST documents unfinished integration-worker,
retention purge, experiment UI, dynamic contact segmentation and benchmark
lab work; verify each against the current code before implementing. The
production authentication and provider settings remain outside this repository.

## Follow-up verification (2026-12-28)

- Live frontend login page, Vercel API proxy, Render health and database health returned HTTP 200.
- Google sign-in reached Google's account chooser and device verification. A complete live login was not verified.
- A fresh isolated PostgreSQL 17/pgvector migration run exposed a pre-existing setup blocker: revision e2a48cf1d092 expects the coin_transactions table to already exist. Fresh-database migration and database-dependent tests still require follow-up; this patch does not change migration history.
- Local frontend typecheck and the earlier focused regression tests passed. This is not a release certification, and no real phone calls were placed.
