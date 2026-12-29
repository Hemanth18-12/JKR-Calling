import test from "node:test";
import assert from "node:assert/strict";
import { activeNavigationHref } from "../lib/app-navigation.ts";

const routes = ["/app/dashboard", "/app/calls", "/app/calls/live", "/app/agents", "/app/campaigns", "/app/billing"];

test("nested live console selects only its most specific navigation item", () => {
  assert.equal(activeNavigationHref("/app/calls/live", routes), "/app/calls/live");
  assert.equal(activeNavigationHref("/app/calls/live/detail", routes), "/app/calls/live");
});

test("mobile calls tab highlights nested calls if live console is not a tab", () => {
  assert.equal(activeNavigationHref("/app/calls/live", routes.filter(path => path !== "/app/calls/live")), "/app/calls");
});

test("agent test URL highlights agents and excludes unrelated paths", () => {
  assert.equal(activeNavigationHref("/app/agents/abcdef/test", routes), "/app/agents");
  assert.equal(activeNavigationHref("/app/agents-example", routes), null);
  assert.equal(activeNavigationHref("/app/dashboard/", routes), "/app/dashboard");
  assert.equal(activeNavigationHref("/app", routes), "/app/dashboard");
  assert.equal(activeNavigationHref(null, routes), null);
});
