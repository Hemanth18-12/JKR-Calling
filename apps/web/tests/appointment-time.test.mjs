import { test } from "node:test";
import assert from "node:assert/strict";
import { appointmentInstant, workspaceDate } from "../lib/appointment-time.ts";

test("workspace date and appointment instant use the workspace timezone", () => {
  assert.equal(workspaceDate(new Date("2030-01-01T21:30:00Z"), "Asia/Kolkata"), "2030-01-02");
  assert.equal(appointmentInstant("2030-01-02", "09:30", "Asia/Kolkata"), "2030-01-02T04:00:00.000Z");
  assert.equal(appointmentInstant("2030-07-02", "09:30", "America/New_York"), "2030-07-02T13:30:00.000Z");
});

test("skipped and repeated local clock times need clarification", () => {
  assert.throws(() => appointmentInstant("2026-03-08", "02:30", "America/New_York"));
  assert.throws(() => appointmentInstant("2026-11-01", "01:30", "America/New_York"));
});
