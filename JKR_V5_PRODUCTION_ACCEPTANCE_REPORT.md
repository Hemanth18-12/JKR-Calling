# JKR Calling — V5 production acceptance report

**Assessment:** 2027-01-02 (IST). **Release decision: NO-GO for unrestricted production acceptance.** This is an evidence-backed partial acceptance report, not certification of a live deployment.

## 1. Scope, deployment and test isolation

- Repository main independently resolved to `7d4029e7d24f2320c55e4c6284ba2e266622ccd5`, the merge of PR #43. PR metadata confirms merged status. No merge/deployment was performed by this acceptance task.
- GitHub combined status for that revision reports Vercel success; this does not establish that the production alias is serving that commit.
- Main push workflow [Internal tools and Test Lab security](https://github.com/Hemanth18-12/JKR-Calling/actions/runs/53239935341) completed successfully. Job logs independently show 31 API/database and 6 voice-worker tests passed.
- [V5 baseline report](./VOICE_INTELLIGENCE_V5_REPORT.md) reports earlier 521 conversation, 826 API, 121 database and 25 voice-worker passes (1,493 total), zero failed/skipped. These are historical repository-reported results, not a new execution by this assessment.
- Public website and /health and /health/db failed to open from the available browser; container DNS failed for GitHub and Render. This is an access limitation, not proof of an outage. The supplied Mac checkout and authenticated Chrome/Antigravity sessions, private Render/Vercel/Twilio/provider dashboards and a physical handset are not accessible in this session. Actual deployed revision, runtime provider routes, quota, PostgreSQL, Redis, streaming and barge-in configuration remain unknown.
- No production record, booking, wallet, provider setting, credential, OAuth setting or signing identity was changed. No call, message, payment, refund, top-up or billable speech request was initiated. Zero such usage/charges initiated by this assessment; provider account billing not inspected.

## 2. Feature acceptance matrix

| Feature | Automated test result | Real production test result | Remaining limitation |
|---|---|---|---|
| Git main / PR #43 | Confirmed merge and commit | Not applicable | Render/Vercel production alias not independently confirmed |
| Vercel | Commit check success | Site inaccessible to this environment | Browser walkthrough pending |
| Render / health / DB / Redis | Prior V5 report: local build and health checks passed | Not verified | Private dashboard and DNS blocked |
| Provider routes / quota / streaming / greeting | Prior V5 mock transport tests; current CI configured | Not verified | Actual account, health and settings needed |
| English / Telugu / Hindi / mixed speech | Prior synthetic and scripted STT fixtures; this assessment did not execute provider recognition | Not tested | Authorized audio fixtures, provider responses and WER/CER required |
| Exact appointment confirmation wording | Red/green isolated normalization test: 3 failures before; 7/7 positive/negative cases passed after | Not tested | Full engine regression added; CI must establish corrected slot and tool request |
| Appointment calendar, availability and receipt | Existing integration suite audited; prior V5 reported passes | No real booking attempted | Dedicated isolated workspace/slot and committed receipt required |
| Booking duplication and unavailable slot | Existing transactional/idempotency tests identified | Not tested | Full database/API CI and isolated replay acceptance pending |
| WhatsApp body / booking reference | 5 red regressions fixed; 8/8 isolated checks passed including other actions | No message sent | Approved sender, consent, membership/window/template, callback and delivered receipt required |
| Google Maps link | Synthetic saved-branch link preserved exactly once in 5 isolated cases | Not verified | Actual saved clinic profile inaccessible |
| Payment workflow | Source audit: UPI QR/UTR/screenshot request, pending status and administrator approval | No payment attempted | No automated gateway/order/checkout sandbox found in existing workflow |
| Gateway verification / amount / currency / webhook | Not applicable to manual UPI path; separate acceptance requirement unfulfilled | Not tested | Independent bank-side amount/UTR verification required before admin credits; no fabricated gateway |
| Wallet / trial / reservation / deduction / reconciliation | Existing coin tests inspected; full CI configured; prior suite reported passed | No production credit or charge | Real ledger reconciliation and concurrent call acceptance pending |
| Website login / Google sign-in / admin / navigation | Prior V5 scope excluded web; web contract/type/build CI configured | Not tested | Authenticated browser access required |
| Agent publishing / profile / Test Lab / calls / appointment dashboard / WhatsApp settings / billing / logout | Existing source and UI test inventory reviewed | Not tested | Offline browser layout harness exists; real dashboard and full UI flow not run here |
| Android startup / navigation / session / wallet | Existing fake-backend device tests inspected; emulator/unit/build CI configured | Not tested | No connected device or local emulator; native Google login needs registered Firebase package/cert |
| Android release | Debug build and lint CI configured with nonproduction API origin | Not tested | Actual release signing, Play policy and physical device acceptance separate |
| Secure payments | Admin approval, UTR duplicate serialization, server-selected tier and permission checks reviewed | Not tested | Independent bank verification and actual gateway capability absent |

## 3. All 20 V5 behaviours

Historical evidence below refers to PR #43's report and source/test inspection. It is not new live recognition evidence. New automated acceptance suite is configured but must be checked for completion.

| Feature | Automated test result | Real production test result | Remaining limitation |
|---|---|---|---|
| 1 Active listening | Historical continuous audio / stream replay tests | Not tested | Handset/provider stream required |
| 2 Intelligent interruption | Historical 20 partial-cue cases and mock cancellation benchmark | Not tested | Actual playout clear and barge-in accuracy |
| 3 Natural turn-taking | Historical turn manager tests | Not tested | Real speech pauses |
| 4 Adaptive endpointing | Historical incomplete phrase continuation tests | Not tested | Provider endpoint timing |
| 5 Background noise rejection | Historical synthetic envelope tests | Not tested | Fan, traffic and competing speech |
| 6 Echo handling | Historical playback-overlap tests | Not tested | Acoustic echo and device loopback |
| 7 Recognition confidence | Historical mocked alternatives and uncertainty tests | Not tested | Sarvam adapter may omit transcript confidence; provider values not verified |
| 8 Short-answer recognition | Historical five-profile short-text tests | Not tested | Actual provider STT of short audio |
| 9 Conversation memory | Historical interrupted scheduling tests | Not tested | Full requested conversation and continuity |
| 10 Intent persistence | Historical pause/scheduling tests | Not tested | Full live dialogue |
| 11 Self-correction | Historical replacement tests; exact 5-to-6 PM acceptance test added | Not tested | Full engine/availability/receipt CI |
| 12 Date and time understanding | Historical 20/20 fixed transcript parsing; notification date/time checked independently | Not tested | Actual STT time extraction and calendar |
| 13 Adaptive multilingual behaviour | Historical 5-profile tests; 5-profile notification reference checks passed | Not tested | Native pronunciation/code-switch accuracy |
| 14 Confusion detection | Historical ten confusion cases | Not tested | Real caller feedback |
| 15 Contextual clarification | Historical missing-day/time and ambiguous date tests | Not tested | Actual STT ambiguity |
| 16 Concise conversational replies | Historical service list and short reply tests | Not tested | Naturalness and spoken duration |
| 17 Patience and customer control | Historical pause and busy handling | Not tested | Physical interruption/hold behavior |
| 18 Relevant business question handling | Historical business-answer tests | Not tested | Saved Aaha doctors/services/fees/address unavailable; no invented facts |
| 19 Intelligent closing | Historical closing/gratitude tests | Not tested | Actual requested goodbye scenario |
| 20 Truthful action confirmation | Explicit consent defect reproduced/fixed in isolated rule; existing exact-slot/receipt guards retained | Not tested | Real transaction and message status validation required |

## 4. Requested dialogue and booking

The reference calendar date is Saturday, 2 January 2027 IST. Tomorrow is Sunday, 3 January 2027. Initial 5 PM IST = 11:30 UTC; corrected 6 PM IST = 12:30 UTC. The new full-engine regression exercises the appointment request, tomorrow, 5 PM IST, correction to 6 PM, explicit confirmation, and expected exact tool input. No live conversation was generated or answered, no actual availability was checked and no appointment ID/receipt exists from this assessment. The notification fixture uses a synthetic appointment ID and synthetic branch/Maps data solely to verify formatting, not actual Aaha Dental information. A dedicated isolated test workspace and calendar must be verified before booking.

## 5. Confirmed defects and red/green evidence

1. Plain text appointment confirmation omitted the real booking UUID, although template variable 5 already contained it. Fix adds a localized booking reference to the booked message body; no changes to template variable schema, sender, consent, provider or dispatch.
2. Exact affirmative phrase "Yes, I confirm my appointment" and two equivalent unqualified forms were absent from the confirmation whitelist. Fix adds only those exact forms; questions, conditions and negations remain excluded, and the existing current slot, availability and receipt gates are unchanged. New integration test requires the corrected slot, not the earlier time.

Local environment Python 3.13; the product targets Python 3.12. To test without cloning, the relevant original/fixed pure Python function and whitelist extracts were copied from the connected GitHub file response; lengths and FNV-1a checks matched the fetched excerpts. Tests used simple model-shaped fixture objects for notification rendering and the actual extracted normalization function/whitelist. No network, provider or database calls were made. Baseline: 7 passed, 8 failed (five missing-reference and three missing-affirmation regressions). Fixed run: 15 passed, 0 failed, 0 skipped (8 notification checks, 7 confirmation normalization checks). Full repository tests are not equivalent to these extracted-source tests and were not executed locally.

## 6. WhatsApp delivery and payment limits

The repository has signed callback, template, consent, status and stable appointment-notification mechanisms. The Sandbox operator attestation and 24-hour messaging window cannot be checked here. Accepted/queued/sent are not delivered. No recipient consent beyond the requested authorized test scope was independently verified; no message SID or delivery receipt was created. Before one permitted real confirmation, verify actual persisted booking, opt-in, the sender, live messaging window and allowed template. Sandbox preapproved reminder templates may not convey all requested fields outside the free-form window. Do not send a second message to compensate.

Payment code is not a conventional automated gateway: the customer selects a tier, pays externally by UPI, submits UTR and screenshot, and an authorized administrator approves or rejects. A screenshot/UTR is not bank settlement proof. The requested gateway sandbox success/failure/cancel/pending checkout and signed gateway webhooks are unsupported by the inspected implementation, rather than silently counted as passed. No real payment or production wallet credit was created. Review bank reconciliation independently; test existing approval/rejection/duplicate/tenant/wallet logic in disposable databases only. Do not implement a new gateway or change the existing UI as part of this acceptance.

## 7. Latency and measured evidence

| Metric | Before / prior reference | After this assessment |
|---|---|---|
| Backend STT | 349–499 ms (user-provided actual range) | Not measured |
| Committed turn to first media | 1,546–2,351 ms (user-provided) | Not measured |
| Answer webhook to greeting | 2,209–3,381 ms (user-provided) | Not measured |
| Mock decision to local clear, p50/p95 | 52.18 / 52.76 ms baseline; V5 0.19 / 0.33 ms, historical report | Not re-run |
| Local WebSocket first media, p50/p95 | 10.7 / 10.9 ms baseline; V5 10.9 / 11.4 ms, mock report | Not re-run |
| Endpointing, first LLM token, first TTS audio, handset onset | No comparable actual p50/p95 supplied | Not measured |

No after-fix real latency or WER/CER is claimed. Measure same provider, network, handset, profile, and cache conditions; distinguish actual media onset from local/mock timing. Preserve user target 1.5–2.5 s backend first media.

## 8. CI, test totals and release gates

New workflow `.github/workflows/v5-production-acceptance.yml` configures Python 3.12, locked dependencies, disposable PostgreSQL/Redis, migration and backend/DB/conversation/voice-worker suites, local health, frontend contract/type/build, Android debug/unit/lint and fake-backend emulator tests. It uses no production secrets or real payment/call instructions. Full browser layout and real OAuth tests remain separate. CI completion and per-job counts are not yet established at report creation; inspect the PR Checks tab for the final commit. Do not count queued jobs as passes.

- This assessment: 15 isolated passed, 0 failed, 0 skipped after fix; baseline red run 7 passed, 8 failed, 0 skipped.
- Independently retrieved prior main CI: 37 passed in two steps, no failure reported (not added to new local totals).
- Historical PR #43 local report: 1,493 passed, 0 failed, 0 skipped, not added to new totals.
- Remaining suites/physical acceptance: not run or pending, not silently skipped. No monetary charge was initiated.

## 9. Remaining actions and rollback

1. Complete CI and investigate every failed/skipped job. Re-run relevant suites after any fixes. Resolve production reachability and verify Render/Vercel deployed revisions, DB/Redis and current provider diagnostic configuration without exposing secrets.
2. Use an isolated published test agent and verified business data. Run authorized audio fixtures for all five language profiles through actual STT, then full dialogue using supported answering mechanism. Only if available and consented, one production call to the authorized destination, max 120 seconds, and at most one eligible appointment confirmation. No physical-handset impersonation. Confirm actual Twilio delivery state and one committed isolated receipt. No other real contacts.
3. Validate manual payment approval and bank reconciliation independently; gateway sandbox requirement remains unmet. Complete authenticated web, Android and Google OAuth checks; register the actual Firebase package/signing certificates if necessary. Never change signing identity.
4. Compare real latency, failure rates and WER/CER with comparable baseline scenarios.
5. Before merge, close this PR to abandon changes. If later approved and released, revert only the acceptance commits through a reviewed PR and run regressions, drain active calls, redeploy the last known-good revision through normal controls. No migrations/provider/env/signing changes were made by this branch; do not undo committed bookings or replay messages/payments. Do not automatically merge or deploy.

**Final verdict: release acceptance incomplete.** Two concrete defects fixed and isolated regressions passed; actual live voice, booking, message delivery, payment and device evidence remain outstanding.
