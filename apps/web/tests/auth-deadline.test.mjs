import { test } from "node:test";
import assert from "node:assert/strict";
import { AuthTimeoutError, withAuthDeadline } from "../lib/auth-deadline.ts";

test("stalled session exchange is aborted once and a manual retry can succeed", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let attempts = 0;
  let aborted = 0;
  const first = withAuthDeadline(signal => {
    attempts++;
    return new Promise((_, reject) => {
      signal.addEventListener("abort", () => {
        aborted++;
        reject(new Error("fetch aborted"));
      });
    });
  });
  t.mock.timers.tick(60_000);
  await assert.rejects(first, AuthTimeoutError);
  assert.equal(attempts, 1);
  assert.equal(aborted, 1);
  const result = await withAuthDeadline(async () => "new session");
  assert.equal(result, "new session");
});

test("late popup completion cannot exchange a stale credential", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let finish;
  const popup = new Promise(resolve => { finish = resolve; });
  let exchanges = 0;
  const pending = withAuthDeadline(() => popup, 120_000).then(() => { exchanges++; });
  t.mock.timers.tick(120_000);
  await assert.rejects(pending, AuthTimeoutError);
  finish("late");
  await popup;
  assert.equal(exchanges, 0);
});

test("normal success and cancellation clear their deadlines", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const signal = await withAuthDeadline(async s => s);
  const cancelled = new Error("popup closed");
  await assert.rejects(withAuthDeadline(async () => { throw cancelled; }), e => e === cancelled);
  t.mock.timers.tick(120_000);
  assert.equal(signal.aborted, false);
});
