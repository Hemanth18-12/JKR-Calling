// Privacy-first service worker. This is a network-dependent business application.
// Do not add authenticated page/API caching, CacheStorage, stored responses or
// background replay of requests here. The only fallback is the public HTML below.
const OFFLINE_PAGE = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#06080d"><title>JKR Calling — Offline</title>
<style>body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;background:#06080d;color:#f1f5f9;font:16px system-ui,sans-serif}
main{max-width:24rem;padding:2rem}p{line-height:1.6;color:#a6b0bf}a{display:inline-block;margin-top:.5rem;padding:.85rem 1.25rem;border-radius:.65rem;background:#ffd400;color:#06080d;text-decoration:none;font-weight:700}</style>
</head><body><main><h1>You're offline</h1><p>Reconnect to use JKR Calling. Calls, customer records and appointment updates require a live connection and are not saved offline.</p><a href="/app/dashboard">Try again</a></main></body></html>`;

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  // Leave API calls, RSC requests, assets, third-party resources, OAuth callbacks
  // and all writes to the normal browser/network path.
  const appNavigation = url.pathname === "/" ||
    url.pathname === "/app" || url.pathname.startsWith("/app/");
  if (request.method !== "GET" || request.mode !== "navigate" ||
    url.origin !== self.location.origin || !appNavigation) return;

  event.respondWith(fetch(request, { cache: "no-store" }).catch(() => new Response(OFFLINE_PAGE, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'",
    },
  })));
});
