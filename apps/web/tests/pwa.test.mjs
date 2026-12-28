import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import manifest from "../app/manifest.ts";
import nextConfig from "../next.config.mjs";

const origin = "https://jkr-calling.example";
const source = readFileSync(new URL("../public/jkr-sw.js", import.meta.url), "utf8");

function worker(fetchImpl) {
  let listener;
  vm.runInNewContext(source, {
    self: {
      location: { origin },
      addEventListener(type, handler) {
        assert.equal(type, "fetch");
        listener = handler;
      },
    },
    URL,
    Response,
    fetch: fetchImpl,
    // CacheStorage intentionally unavailable. Any reference fails the test.
  });
  return (path, options = {}) => {
    const request = { url: new URL(path, origin).href, method: "GET", mode: "navigate", ...options };
    let result;
    listener({ request, respondWith(promise) { result = promise; } });
    return result;
  };
}

test("manifest is installable from the dashboard and uses same-origin icon metadata", () => {
  const result = manifest();
  assert.equal(result.scope, "/");
  assert.equal(result.start_url, "/app/dashboard");
  assert.equal(result.display, "standalone");
  assert.equal(result.icons.some((icon) => icon.sizes === "192x192" && icon.purpose === "any"), true);
  assert.equal(result.icons.some((icon) => icon.sizes === "512x512" && icon.purpose === "maskable"), true);
});

test("PNG icon files match manifest sizes and Apple touch icon exists", () => {
  for (const icon of [...manifest().icons, { src: "/icons/jkr-apple-180.png", sizes: "180x180" }]) {
    const bytes = readFileSync(new URL("../public" + icon.src, import.meta.url));
    assert.equal(bytes.subarray(0, 8).toString("hex"), "89504e470d0a1a0a");
    const [width, height] = icon.sizes.split("x").map(Number);
    assert.equal(bytes.readUInt32BE(16), width);
    assert.equal(bytes.readUInt32BE(20), height);
  }
});

test("authenticated navigation uses network and bypasses request cache", async () => {
  const invoke = worker(async (request, options) => {
    assert.equal(request.url, origin + "/app/calls");
    assert.equal(options.cache, "no-store");
    return new Response("fresh session data");
  });
  assert.equal(await (await invoke("/app/calls")).text(), "fresh session data");
});

test("network outage returns only a generic 503 offline screen", async () => {
  const invoke = worker(async () => { throw new Error("private internal detail"); });
  const response = await invoke("/app/contacts");
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("Cache-Control"), "no-store");
  const content = await response.text();
  assert.match(content, /You're offline/);
  assert.match(content, /Try again/);
  assert.doesNotMatch(content, /private internal detail|contacts|access_token/);
});

test("server 401, 403 and 500 responses are not replaced", async () => {
  for (const status of [401, 403, 500]) {
    const response = await worker(async () => new Response("server response", { status }))("/app/agents");
    assert.equal(response.status, status);
    assert.equal(await response.text(), "server response");
  }
});

test("API calls, auth redirects, RSC, non-GET and cross-origin requests are untouched", () => {
  const invoke = worker(() => { throw new Error("should not intercept"); });
  for (const [path, options] of [
    ["/api/v1/contacts", {}], ["/__/auth/handler", {}], ["/login", {}], ["/signup", {}],
    ["/app/calls", { method: "POST" }], ["/app/calls", { mode: "cors" }],
    ["/_next/static/file.js", {}], ["https://other.example/app/dashboard", {}],
  ]) assert.equal(invoke(path, options), undefined);
});

test("a former session's response is not reused after network failure", async () => {
  let signedIn = true;
  const invoke = worker(async () => {
    if (signedIn) return new Response("tenant_A_secret");
    throw new Error("offline");
  });
  assert.equal(await (await invoke("/app/contacts")).text(), "tenant_A_secret");
  signedIn = false;
  assert.doesNotMatch(await (await invoke("/app/contacts")).text(), /tenant_A_secret/);
});


test("the service worker script is served with explicit no-store and root scope headers", async () => {
  const rules = await nextConfig.headers();
  const worker = rules.find((rule) => rule.source === "/jkr-sw.js");
  assert.ok(worker);
  assert.equal(worker.headers.find((header) => header.key === "Service-Worker-Allowed").value, "/");
  assert.match(worker.headers.find((header) => header.key === "Cache-Control").value, /no-store/);
});
