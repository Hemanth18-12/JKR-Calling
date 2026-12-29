import { test } from "node:test";
import assert from "node:assert/strict";
import { pickLocalVoice, PREVIEW_SAMPLES } from "../lib/landing-preview.ts";
test("preview prefers matching offline device voice", () => {
  const remote = {lang:"te-IN",localService:false};
  const wrong = {lang:"hi-IN",localService:true};
  const local = {lang:"te-IN",localService:true};
  assert.equal(pickLocalVoice([remote,wrong,local],"te-IN"),local);
});
test("no paid/remote or wrong language fallback", () => {
  assert.equal(pickLocalVoice([{lang:"te-IN",localService:false},{lang:"en-IN",localService:true}],"te-IN"),undefined);
  assert.equal(pickLocalVoice([{lang:"en-US",localService:true}],"en-IN")?.lang,"en-US");
});
test("every sample discloses AI and is an illustrative question, not a booking claim", () => {
  for (const v of Object.values(PREVIEW_SAMPLES)) {
    assert.match(v.assistant,/AI/);
    assert.match(v.assistant,/\?$/);
  }
});
