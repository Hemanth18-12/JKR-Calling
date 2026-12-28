# JKR Calling — mobile web installation

The web app is the mobile foundation, not a native Android APK or Google Play release. It uses the existing website and API, without new paid services or a different authentication system.

## Install

- **Android Chrome:** open the deployed HTTPS website, choose **Install app** when the browser offers the button (on the home page or app sidebar/menu), or use Chrome's menu → **Install app / Add to Home screen**. Availability and wording depend on the browser and OS. Open the installed icon and sign in normally.
- **iOS Safari:** open the deployed HTTPS website, choose Share → **Add to Home Screen**, confirm, and sign in normally.
- **Desktop Chromium:** use the address bar's install action or the in-app **Install app** button when available.

The standalone launch path is `/app/dashboard`; existing authentication and workspace checks continue to apply. No native APK is produced in this phase. An Android package should be planned after real browser/device validation; store publication, signing, billing and permissions are separate decisions.

## Privacy and offline behavior

The service worker only handles same-origin GET navigations to the root/app routes. It fetches those requests from the network with `cache: no-store` and provides only a generic public 503 offline page on a network exception. It never saves API responses, credentials, contacts, call transcripts/recordings, HTML snapshots, POST requests, or appointment data. Firebase callback paths, sign-in routes, server components, static files, API calls and third-party requests are not intercepted. It does not queue or replay calls/messages. A connection is required to use the app.

The manifest includes regular, maskable and Apple touch icons. Mobile app-shell header, navigation, drawers and FAQ controls reserve display cutouts/home-indicator space while retaining zoom.

## Verification

Automated: `node --test apps/web/tests/pwa.test.mjs` (Node 24), web TypeScript check. Verify the deployment on a physical Android and iPhone before calling the mobile rollout complete: install, launch, sign-in, switch workspace, navigate, reconnect from airplane mode, and check all authenticated data and actions on normal website. Never trigger a real customer call simply to verify installation.
