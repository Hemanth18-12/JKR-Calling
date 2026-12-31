# Store review and privacy disclosure draft (v1.4.0)

This is an internal review checklist. Confirm the actual service configuration, retention schedule, Google Play billing compliance, and local obligations before publishing to Google Play.

## Listing

JKR Calling lets business teams configure multilingual AI voice agents, test conversations, manage appointments, review follow-ups and staff handoffs, check their coin balance, and submit calling-credit top-up proofs. Calls run through the JKR web API. Access requires an account. Some features depend on workspace permissions, enabled providers, and sufficient calling time. Demo scenarios should use Test Lab.

## Draft disclosure

JKR Calling uses account details (name, email, workspace membership, and role) to authenticate users and assign workspace permissions. Business owners may provide customer names, numbers, business details, and appointment notes. When a call is enabled, speech and transcripts may be processed by telephony, speech-to-text, language, and text-to-speech providers. A workspace may also use a messaging provider for opted-in appointment confirmations. Our service stores usage records, coin balance changes, UPI UTR references, and user-uploaded payment screenshots to verify top-ups, operate billing, and investigate disputes. Android renders native Jetpack Compose screens and stores only an encrypted session cookie in Android Keystore.

Users can select a payment screenshot using the Android Photo Picker (`PickVisualMedia`), which shares only the selected image and requires no broad storage permission.

Users can request account deletion directly in **Profile → Request account deletion** (requires typing `DELETE` to confirm) or on the web account deletion page after signing in. Requests enter a review queue. The operator must separate personal data from shared business records and retained billing/audit records, then notify the user of the outcome.

## Data safety worksheet

| Data group | Purpose | Verify before submitting |
| --- | --- | --- |
| Name, email, identity, and session IDs | Account security, profile, membership | Sign-in processors, revocation, retention |
| Customer phone numbers, names, notes | Contact management and calling | Consent, provider transfers, suppression |
| Conversation text, recordings, appointment details | Voice service and scheduling | Retention, sharing, deletion, sensitive content |
| Uploaded documents | Agent knowledge | Storage, embedding providers, access restrictions |
| Payment UTR reference, screenshot, coin ledger | Balance recharge, verification, reconciliation | Play Payments policy, retention, access controls |
| Request and diagnostic records | Reliability and abuse prevention | Identifier collection and log retention |

## Before Google Play release

- **Google Play Payments Policy**: Verify whether selling AI calling coins inside the Play-distributed Android APK via external UPI QR complies with Google Play Billing requirements for your region (India User Choice Billing / consumption-only / business SaaS exceptions). Obtain policy/legal sign-off before submitting a store build containing in-app UPI checkout.
- **Stable release signing**: Generate and back up the release upload keystore outside Git and enroll in Play App Signing.
- **Firebase Android registration**: Register `ai.jkr.calling` (and `ai.jkr.calling.debug` for review builds) in Firebase project `jkr-calling-d62f9` with Play App Signing SHA-1 and SHA-256 certificates, enable Web OAuth client (`client_type == 3`), and test Google Sign-In on a physical device with Play Services.
- **Backend readiness**: Verify `/auth/me` returns only intentional fields (add `email_verified`/auth provider/phone if desired), remove any test OTP overrides in production, enforce screenshot max size & image magic-byte validation on `POST /api/v1/coins/topup-requests`, and ensure `payment_qr.png` is genuine PNG across all surfaces.
- **Reviewer test account**: Provide a dedicated reviewer account and staging instructions using Test Lab simulations (no real calls or paid charges).
- **Public URLs & assets**: Publish live Privacy Policy URL, Account Deletion URL, feature graphic, adaptive icon check, content rating, target audience, and real screenshots from v1.4.0 (`Home` with top-bar coins & profile, `Profile`, `Wallet`, `Buy coins`, `Agents`, `Test Lab`, `Calls`, `Appointments`).
- **Device QA pass**: On a real `360dp` Android device and API 34 emulator, verify top-bar fit (no overlap/clipping), Back button navigation across `Wallet`/`BuyCoins`/`Profile`, keyboard resize (`imePadding`), Photo Picker screenshot upload & zoom preview, UPI app intent + no-UPI-app fallback, airplane mode / non-401 error recovery, 401 session expiry, logout, and typed `DELETE` account deletion confirmation.
- **Merged manifest audit**: Confirm no unexpected permissions are added by dependencies (expected: `INTERNET` plus minimal `<queries>` for `upi://pay`).
