import { test } from "node:test";
import assert from "node:assert/strict";
import {
  approvedTourNarration,
  paidTourNarrationEnabled,
} from "../lib/tour-tts-policy.ts";
import { TOUR_SCRIPTS } from "../lib/guided-tour-scripts.ts";
const en = TOUR_SCRIPTS.dashboard.steps[0].narration["en-IN"];
const te = TOUR_SCRIPTS.dashboard.steps[0].narration["te-IN"];

test("tour paid TTS is off unless explicitly enabled with isolated credentials", () => {
  assert.equal(paidTourNarrationEnabled({}), false);
  assert.equal(paidTourNarrationEnabled({ SARVAM_API_KEY: "test" }), false);
  assert.equal(
    paidTourNarrationEnabled({
      ENABLE_TOUR_PROVIDER_TTS: "true",
      SARVAM_API_KEY: "test",
    }),
    false,
  );
  assert.equal(
    paidTourNarrationEnabled({
      ENABLE_TOUR_PROVIDER_TTS: "true",
      SARVAM_TOUR_TTS_API_KEY: "test",
    }),
    true,
  );
});
test("only exact approved narration and matching language can use provider", () => {
  assert.deepEqual(
    approvedTourNarration(
      { text: en, language_code: "en-IN", speaker: "untrusted" },
      TOUR_SCRIPTS,
    ),
    { text: en, language: "en-IN" },
  );
  assert.deepEqual(
    approvedTourNarration({ text: te, language_code: "te-IN" }, TOUR_SCRIPTS),
    { text: te, language: "te-IN" },
  );
  assert.equal(
    approvedTourNarration({ text: en, language_code: "te-IN" }, TOUR_SCRIPTS),
    null,
  );
  assert.equal(
    approvedTourNarration(
      { text: "Arbitrary expensive text", language_code: "en-IN" },
      TOUR_SCRIPTS,
    ),
    null,
  );
  assert.equal(
    approvedTourNarration({ text: en, language_code: "unknown" }, TOUR_SCRIPTS),
    null,
  );
  assert.equal(
    approvedTourNarration(
      { text: "a".repeat(1201), language_code: "en-IN" },
      TOUR_SCRIPTS,
    ),
    null,
  );
  assert.equal(approvedTourNarration(null, TOUR_SCRIPTS), null);
});
