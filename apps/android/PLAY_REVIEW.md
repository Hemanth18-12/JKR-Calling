# Store review and privacy disclosure draft

This is an internal review checklist. Confirm the actual service configuration, retention schedule and local obligations before publishing any disclosure.

## Listing

JKR Calling lets business teams configure multilingual voice agents, test conversations, arrange customer appointments and check their calling balance. Calls run through the web service. Access requires an account. Some features depend on workspace permissions, enabled providers and sufficient calling time. Demo scenarios should use the test lab.

## Draft disclosure

JKR Calling uses account details to authenticate users and assign workspace permissions. Business owners may provide customer names, numbers, business documents and appointment details. When a call is enabled, speech and transcripts may be processed by telephony, recognition, language and synthesis providers. A workspace may also use a messaging provider for opted-in appointment confirmations. Our service stores usage records, balance changes and payment references to operate billing and investigate disputes. Android renders native screens and saves an encrypted API session cookie locally.

Users can request account deletion in Settings or at the public account deletion page after signing in. Requests enter a review queue. The operator must distinguish personal information from shared business data and records that must be retained, then notify the user of the outcome. This draft requires actual retention periods, a support contact, processor list, a public privacy policy and operator approval before publication.

## Data safety worksheet

| Data group | Purpose | Verify before submitting |
| --- | --- | --- |
| Name, email, identity and session IDs | Account security, membership | Sign-in processors, revocation, retention |
| Customer phone numbers, names, notes | Contact management and calling | Consent, service provider transfers, suppression |
| Conversation text, recordings, appointment details | Voice service and scheduling | Retention, sharing, deletion, sensitive content |
| Uploaded documents | Agent knowledge | Storage, embedding providers, access restrictions |
| Payment reference, screenshot, usage history | Balance, reconciliation | Payment policy, retention, access controls |
| Request and diagnostic records | Reliability and abuse prevention | Identifier collection and log retention |

For each group, verify collection and sharing, optionality, purpose, encryption in transit, deletion and applicable exceptions. Include Android session storage and API processing in the review.

## Before release

- Verify Play app signing and the final application ID.
- Provide a reviewer test account and staging procedure with mock calls. Do not publish credentials.
- Check the current Play target, developer account and testing requirements. Confirm the required listing assets, permissions, content rating, audience and billing policy.
- Confirm the deletion request queue is monitored and completed within the published timeline. Provide the public deletion URL and privacy policy URL in the Play listing.

## V3 release evidence still needed

Capture real screenshots of agent setup, the branch editor, consent history, appointments and wallet using fictional data. Exercise the Back button, onscreen keyboard, airplane mode, reauthentication, logout and account deletion on a physical device or emulator. Confirm the Play signing fingerprint and test installation over the previous release. Include uploaded customer CSVs, branch addresses and opt-in message delivery records in the data inventory. Map sharing uses owner-supplied links. The launcher does not need phone, microphone, contacts or location access.

For builds with Google enabled, include Firebase Authentication and Google Identity in the data safety review. Verify the Play signing fingerprint, cancellation, failed authentication, sign-out and email fallback before distribution. Check the merged manifest for any library permissions.
