# JKR Calling for Android 2.0.0

The Android launcher displays a 100% native Jetpack Compose activity (`versionCode 7`, `versionName 2.0.0`). It requires Android 8.0 (API 26) or newer and internet access. There is no browser wrapper, WebView, Trusted Web Activity, or app-link dependency. Static shortcuts open Agents, Calls, Appointments, and Wallet inside the app. No phone, contacts, microphone, SMS, or broad storage runtime permission is required.

## Updating an existing installation

New users can swipe through five offline illustrations or skip to sign-in and account creation. The app remembers completion on this installation. Native changes require an Android update with the same package and signing certificate. Compare `apksigner verify --print-certs` on both APKs before installing over an older build. Preserve the previous keystore securely. A new GitHub runner normally generates a different debug certificate. An unsigned review AAB cannot update an installation. Server-side changes remain available to older compatible clients.

## Sign in

Use a JKR email/password or request a 6-digit email OTP code for an existing account (including accounts created via Google on the web). New users can sign up with email. The native Google account picker activates automatically on builds that include matching Firebase Android configuration and a registered signing certificate SHA-1. The Android Keystore protects the saved encrypted session cookie. Signing out clears local state and requests server-side session revocation.

## Native workflows (v2.0.0)

- **Top-bar Coins & Profile**: Every signed-in screen displays a compact live coin balance pill (showing exact coin balance or free trial hint when balance is 0, loading `...`, unavailable `--`, or role-restricted `—` without faking zero) and a circular initials Profile button beside Refresh. Designed to fit cleanly on `360dp` narrow phones.
- **Profile (`Page.Profile`)**: Shows initials avatar, full name, email, phone (when returned by `/auth/me`), role badge, platform admin / verified badges (when present), active workspace switcher, wallet quick summary with **Buy coins** & **Open Wallet** actions, app version & privacy summary, typed-`DELETE` account deletion request dialog, and sign-out confirmation.
- **Wallet (`Page.Wallet`)**: Displays live balance, available calling time, remaining trial seconds, reserved seconds, total recharged/spent coins (`GET /api/v1/coins/wallet`), **Purchase coins** CTA, live coin packages (`GET /api/v1/coins/tiers`), pending review notice, top-up request history (`GET /api/v1/coins/topup-requests`), recent transaction ledger (`GET /api/v1/coins/transactions`), and owner-only **Reconcile stuck calls** (`POST /api/v1/coins/reconcile`).
- **Purchase Coins (`Page.BuyCoins`)**:
  1. Select a live package from `/api/v1/coins/tiers` (shows retry if unavailable; never hardcodes fallback prices).
  2. Pay via verified PhonePe UPI QR (`res/drawable-nodpi/payment_qr.png`, merchant `tejavath Hemanth`, `8019101606@ybl`), **Copy UPI** button, or **Open UPI** (`upi://pay?...`) with safe fallback if no UPI app is installed.
  3. Attach a payment screenshot using the Android Photo Picker (`PickVisualMedia`, no storage permission needed), auto-downscaled and compressed under 1.5 MB (`PNG` preferred, `JPEG` fallback if large) with tap-to-zoom preview.
  4. Enter the required 4–64 character UTR / UPI Transaction ID and submit with synchronous double-submit protection to `POST /api/v1/coins/topup-requests`.
  5. Note: Submitting top-ups requires the `billing:manage` permission (`workspace_owner` or platform admin). Other roles see a clear warning before paying.
- **Agents, Test Lab, Calls, Appointments, Contacts, Follow-ups, Staff Handoffs**: Full native workflows matching v1.3, plus a quick **Buy coins** button in Test Lab when balance is zero.

## Build & CI

From `apps/android` with JDK 17 and Android SDK platform 36 installed:

```bash
bash gradlew :app:testDebugUnitTest :app:assembleDebug :app:lintDebug :app:bundleRelease
bash gradlew :app:connectedDebugAndroidTest
```

Set `-PjkrApiOrigin=https://example.org` to target a different bare HTTPS API origin (default: `https://jkr-api.onrender.com`). Never include private signing keys or provider secrets in the APK or Git.

Push to a PR or trigger `.github/workflows/android-review.yml` on GitHub Actions to run unit tests, lint, `apksigner verify`, `app-debug.apk` artifact upload (`JKR-Android-review`), unsigned `app-release.aab` verification, and API 34 emulator instrumentation tests (`connectedDebugAndroidTest`).

## Release signing keystore

Create and store a stable upload keystore outside Git:

```bash
keytool -genkeypair -v -keystore jkr-release.jks -alias jkr-upload \
  -keyalg RSA -keysize 2048 -validity 10000
```

Configure CI/build environment variables (never commit these):

- `JKR_ANDROID_KEYSTORE` — absolute path to `jkr-release.jks`
- `JKR_ANDROID_STORE_PASSWORD`
- `JKR_ANDROID_KEY_ALIAS`
- `JKR_ANDROID_KEY_PASSWORD`

The release application ID is `ai.jkr.calling`. The debug/review application ID is `ai.jkr.calling.debug`.

## Firebase Android Google Sign-In setup

The backend verifies Firebase ID tokens against `FIREBASE_PROJECT_ID` (`jkr-calling-d62f9`). To enable native Google Sign-In in Android builds:

1. In Firebase Console → **Project settings → General → Your apps → Add app → Android**, register:
   - **Release app**: package name `ai.jkr.calling`
   - **Debug/review app**: package name `ai.jkr.calling.debug`
2. Add both **SHA-1** and **SHA-256** fingerprints for every signing certificate you will install:
   - From a keystore:
     ```bash
     keytool -list -v -keystore /path/to/jkr-release.jks -alias jkr-upload
     ```
   - From Gradle debug/release signing config:
     ```bash
     cd apps/android && bash gradlew signingReport
     ```
   - From a built APK:
     ```bash
     apksigner verify --print-certs app-debug.apk
     ```
   - For Google Play installs, copy the **App signing key certificate** SHA-1 and SHA-256 from **Play Console → Setup → App integrity**.
3. Ensure **Authentication → Sign-in method → Google** is enabled and that a **Web OAuth client (`client_type == 3`, ending in `.apps.googleusercontent.com`)** exists in Google Cloud / Firebase.
4. Download the refreshed `google-services.json` and place it locally (gitignored!) at:
   - `apps/android/app/src/debug/google-services.json` (for `ai.jkr.calling.debug`)
   - `apps/android/app/src/release/google-services.json` (for `ai.jkr.calling`)
5. `app/build.gradle` validates and extracts only public mobile metadata:
   - `project_info.project_id` → `FIREBASE_PROJECT`
   - `client[].client_info.mobilesdk_app_id` → `FIREBASE_APP`
   - `client[].api_key[].current_key` → `FIREBASE_KEY`
   - `client[].oauth_client[]` (or `services.appinvite_service.other_platform_oauth_client[]`) `client_type == 3` → `GOOGLE_CLIENT`
   - `client[].oauth_client[]` `client_type == 1` `android_info.certificate_hash` (matching package name) → `ANDROID_CERTS`
6. The Gradle build rejects a mismatched Firebase project, Android app project number or web client project number. Never commit `google-services.json`, service account keys, or OAuth client secrets. When a build lacks config or its signing SHA-1 doesn't match `ANDROID_CERTS`, the app safely keeps email/password + email OTP sign-in enabled and shows an honest status note.

Verify cancellation, no-account handling, workspace routing, sign-out, and re-login on a physical Android device with Google Play Services.
