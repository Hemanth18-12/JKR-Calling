import { test } from "node:test";
import assert from "node:assert/strict";
import { suggestAgentStarter } from "../lib/agent-draft.ts";
import { isTerminalCall, isValidTestPhone } from "../lib/call-test-state.ts";

test("starter does not invent a business name or overwrite selected category", () => {
  const result = suggestAgentStarter(
    "dental appointment support in English",
    "support",
  );
  assert.deepEqual(result, {
    name: "Customer Support Assistant",
    template: "warm_receptionist",
    language: "en-IN",
  });
  assert.equal("business" in result, false);
});
test("plain Telugu and Hindi are not forced into code-switching", () => {
  assert.equal(suggestAgentStarter("clinic speaking Telugu").language, "te-IN");
  assert.equal(suggestAgentStarter("sales speaking Hindi").language, "hi-IN");
  assert.equal(
    suggestAgentStarter("sales speaking Hindi and English").language,
    "hi-en-IN",
  );
  assert.equal(
    suggestAgentStarter("appointments in తెలుగు").template,
    "appointment_coordinator",
  );
});
test("explicit appointment and feedback starter categories are recognized", () => {
  assert.equal(
    suggestAgentStarter("", "appointments").template,
    "appointment_coordinator",
  );
  assert.equal(
    suggestAgentStarter("", "feedback").name,
    "Customer Feedback Assistant",
  );
  assert.equal(
    suggestAgentStarter("", "collections").template,
    "retention_specialist",
  );
});
test("only terminal provider statuses allow another call", () => {
  for (const status of [
    "queued",
    "dialing",
    "ringing",
    "in_progress",
    "unknown",
  ])
    assert.equal(isTerminalCall(status), false);
  for (const status of ["completed", "failed", "no_answer", "busy", "canceled"])
    assert.equal(isTerminalCall(status), true);
});
test("real test phone requires explicit E.164 syntax", () => {
  for (const phone of [
    "",
    "1234",
    "919999999999",
    "+01234567890",
    "+12 345 678",
  ])
    assert.equal(isValidTestPhone(phone), false);
  assert.equal(isValidTestPhone(" +919876543210 "), true);
});
