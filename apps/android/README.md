# JKR Calling for Android

The Android shell opens the current PWA in a Trusted Web Activity using Android Browser Helper. The browser owns cookies, Google OAuth, storage, keyboard behavior, network errors and back navigation. The launcher supplies an adaptive icon, splash and shortcuts for agents, appointments, calls and wallet. It requests no phone, contacts, microphone or SMS permissions. If the browser cannot verify the site, it displays a Custom Tab with the origin visible. Do not use embedded WebViews for sign-in.

## Local build

Use JDK 17, Android SDK Platform 36 and Build Tools 35.0.0. Set ANDROID_HOME and JAVA_HOME for your machine. From this directory run:

```sh
./gradlew :app:assembleDebug :app:lintDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

Debug ID is `ai.jkr.calling.debug`. The default website origin is the existing JKR Calling domain. Use `-PjkrOrigin=https://your-staging-host.example` to select a controlled HTTPS test site. Use a staging backend with mock providers. Test without authorizing paid calls or messaging.

## Release and ownership

1. Verify ownership of the host and package name `ai.jkr.calling`. Before publishing, serve `/.well-known/assetlinks.json` over HTTPS as JSON on the selected web origin. Use the **Play app-signing** certificate fingerprint, not the upload key. Example structure:

```json
[{"relation":["delegate_permission/common.handle_all_urls"],"target":{"namespace":"android_app","package_name":"ai.jkr.calling","sha256_cert_fingerprints":["REPLACE_WITH_PLAY_APP_SIGNING_CERTIFICATE_SHA256"]}}]
```

2. Authorize the web hostname in Firebase and verify the existing browser redirect callback. Keep session cookies secure. Test Google selection, redirect, expiry and sign-out on a connected device with a staging identity. Never authorize a debug certificate on the live site.
3. Store the upload key outside the repository. Configure `JKR_ANDROID_KEYSTORE`, `JKR_ANDROID_STORE_PASSWORD`, `JKR_ANDROID_KEY_ALIAS`, `JKR_ANDROID_KEY_PASSWORD` using a protected build environment. Increment versionCode per release. Run `./gradlew :app:bundleRelease` and verify the resulting `app/build/outputs/bundle/release/app-release.aab` with `jarsigner -verify`. Without signing variables the bundle is unsigned. No keys or passwords belong in source.
4. Verify current Google Play target SDK and account requirements before submission. Review the public listing, content rating, support contact, reviewer login, screenshots, privacy policy, data safety and account deletion links. Test browser verification, shortcuts, mobile keyboard, network recovery, accessibility, session renewal and billing with synthetic data.

## Data safety review

The browser shell has no independent analytics. Assess the **whole web and backend service**, including the actual providers enabled by each workspace. Review account identity and contact information, customer phone and names, transcripts, call audio, appointment details, business documents, payment references and screenshots, activity and diagnostic events. Classify collection, sharing, required versus optional use, processors, retention, security and deletion for each category. Verify consent and disclosure for calls and recordings. Publish an accurate public privacy policy and confirm provider contracts before declaring data safety. Review payment policy for digital calling credits. The security overview alone is insufficient as a privacy policy.

Account deletion requests are accessible under Settings and at `/account-deletion`. The signed-in user explicitly confirms DELETE. The API returns HTTP 202 and records the first request time. It does not immediately erase records. Operators must review `users.deletion_requested_at`, verify identity and ownership, resolve shared workspaces, revoke access and remove eligible account data from databases, storage and providers. Document required exceptions, retention periods and a means of notifying the requester. Configure an accountable deletion process before Play submission.

### References

- [Trusted Web Activity integration](https://developer.chrome.com/docs/android/trusted-web-activity/integration-guide)
- [Google OAuth policy](https://developers.google.com/identity/protocols/oauth2/policies)
- [Play target SDK requirements](https://developer.android.com/google/play/requirements/target-sdk)
- [Data safety](https://support.google.com/googleplay/android-developer/answer/10787469)
- [Account deletion](https://support.google.com/googleplay/android-developer/answer/13327111)

## V3 review build

Run `./gradlew :app:assembleDebug :app:lintDebug :app:bundleRelease` from this directory using JDK 17 and SDK 36. Check `app/build/outputs/apk/debug/app-debug.apk` and `app/build/outputs/bundle/release/app-release.aab`. The release bundle is unsigned without the upload keystore. Version code 2 is for review. Check the actual Play version history before signing. This shell loads the configured HTTPS origin. Installing an APK alone does not deploy the V3 web branch.

Verify the business tab, branch selector, customer activity and reschedule flow with the shared mobile web interface. A browser toolbar means the origin has not been verified or the browser is using a fallback. Register the matching SHA-256 fingerprint for the debug package only on a test origin. Keep debug certificates off the public association file.
