# Acceptance checklist

## Offline first

- Use an isolated PostgreSQL database and Redis. Verify a new eligible identity receives 120 seconds once, including repeat login and a second workspace. Check a concurrent reservation fails and an unanswered call releases its hold. Review webhook authentication and settlement replay.
- Create a fictional business in Agents → Business, add two branches and an expired offer. Test a price, missing offer, area selection, opt-out, callback and an interrupted booking in Test Lab. Confirm no real charges, messages or booking claims.
- In Appointments, change an upcoming slot and try a conflicting time. Check stale confirmations are superseded and a missing opt-in prevents submission. Review account deletion and CRM access with a second workspace.
- Use the staging Android origin and test an emulator or device with Google login, logout, keyboard, Back, offline recovery and account deletion. Check browser fallback and site verification before release.

## Only after separate approval for live spend

1. Set an authorized destination, cap call duration and disable optional messaging, payments and campaigns. Check the active backend revision and provider settings. Use a test business and consenting owner. Stop on silence or a missing transcript.
2. Start with one short English call. Interrupt the greeting, ask for a price, say “No, nothing” and then ask for an appointment today at five. Clarify PM once. Use a future test slot and verify one matching receipt before spoken confirmation. Check the ledger and end the call.
3. If that succeeds, make one short Telugu-English test using a quiet phrase and a short yes. Check recognition and switching. Compare the handset experience with speech-end, STT final, first phrase, first audio and media write. Save only redacted timings and error categories.
4. Before broader rollout, validate remaining profiles, dedicated inbound numbers, approved message delivery, calendar sync and failures separately. Budget a larger consented sample across cold and warm sessions for p95. Two smoke calls cannot establish the latency target.
