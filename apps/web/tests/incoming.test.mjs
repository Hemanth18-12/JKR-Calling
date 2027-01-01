import { test } from "node:test";
import assert from "node:assert/strict";
import {
  incomingPath,
  settingsPayload,
  validateSettings,
} from "../lib/incoming.ts";

const settings = {
  enabled: true,
  mode: "shared",
  name: "  Example Clinic ",
  aliases: ["  उदाहरण ", "ఆరోగ్యం", ""],
  hours: { 0: ["09:00-12:30", "13:00-17:30"], 2: [], 4: ["19:00-24:00"] },
  max_seconds: 120,
  outside_hours: "reject",
  callback_allowed: false,
};

test("incoming settings scope both identities and submit only writable fields", () => {
  assert.equal(
    incomingPath("ws", "agent"),
    "/live-call/incoming/agent?workspace_id=ws",
  );
  const body = settingsPayload({
    ...settings,
    timezone: "Asia/Kolkata",
    problems: [],
    agent_id: "other",
  });
  assert.deepEqual(body, {
    ...settings,
    name: "Example Clinic",
    aliases: ["उदाहरण", "ఆరోగ్యం"],
    hours: { 0: settings.hours[0], 4: settings.hours[4] },
  });
  assert.equal(validateSettings(body), undefined);
});

test("directory names, answering hours and explicit opt-out", () => {
  const body = settingsPayload(settings);
  assert.match(
    validateSettings({ ...body, aliases: ["example clinic"] }),
    /different names/,
  );
  assert.match(validateSettings({ ...body, hours: {} }), /at least one day/);
  for (const windows of [
    ["17:00-08:00"],
    ["09:00-12:30", "12:00-16:00"],
    ["-14:00"],
  ]) {
    assert.match(
      validateSettings({ ...body, hours: { 0: windows } }),
      /Monday/,
    );
  }
  assert.equal(
    validateSettings({ ...body, enabled: false, hours: {} }),
    undefined,
  );
});
