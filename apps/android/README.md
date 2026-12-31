# JKR Calling for Android 1.3

The Android launcher displays a native Jetpack Compose activity. It needs Android 8 or newer and internet access. There is no browser activity, web view or app-link dependency. Static shortcuts open Agents, Calls, Appointments and Wallet inside the app. No phone, contact, microphone or SMS runtime permission is required.

## Sign in

Use a JKR password or request an email code for the address attached to an existing account, including accounts created through Google. New users can sign up with email. The native Google account picker is enabled for builds with matching Firebase Android configuration and a registered signing certificate. The Android Keystore protects the saved session. Signing out removes it locally and requests server revocation. Sign out before handing a device to another person.

## Workflows

- Create or select a workspace, configure agents in five language profiles, edit draft greetings, business and branch details, then publish. The web editor retains advanced voice, tool and policy controls.
- Tap a published agent under Home to open Test Lab. Text simulation uses the server simulation endpoint. For phone calls choose a saved destination or use an approved international number. Confirm permission before dialing. Live calls can incur charges. New SMS verification is only available when configured on the API and can incur separate charges. The client never grants its own access.
- Open Calls for conversations, listening errors, average timings and expandable per-turn measurements. The interval from speech end to first audio sent excludes handset playback. Refresh for recent updates. Open Visits for existing appointments, booking, rescheduling and cancellation. Native pickers show the device time zone.
- More provides follow-up tasks, staff handoffs, workspace selection, contacts, wallet information, logout and deletion requests. Campaign management, integrations, bulk imports, billing transactions, advanced analytics and administration remain on the website.

## Build

From apps/android with JDK 17 and Android SDK platform 36 installed, run:

    bash gradlew :app:testDebugUnitTest :app:assembleDebug :app:lintDebug :app:bundleRelease
    bash gradlew :app:connectedDebugAndroidTest

Set -PjkrApiOrigin=https://example.org to point at a separate HTTPS API origin. The default is https://jkr-api.onrender.com. Never include provider secrets in the APK.

Download JKR-Android-review from a successful Android review build in GitHub Actions. Extract the archive and install app-debug.apk on a test device. Debug ID ai.jkr.calling.debug uses a temporary signing key on CI. If a prior debug APK was signed with another key, Android requires removing the old debug build first, clearing its local app data. Server-side records remain on the account.

The release ID is ai.jkr.calling. The release bundle is unsigned unless the build machine supplies JKR_ANDROID_KEYSTORE, JKR_ANDROID_STORE_PASSWORD, JKR_ANDROID_KEY_ALIAS and JKR_ANDROID_KEY_PASSWORD. Keep those outside Git. A review APK is not a store release. Use a stable signing key for distributed updates.

## Optional Google account picker

Register ai.jkr.calling (release) or ai.jkr.calling.debug (review) in the Firebase project configured by the API. Use the SHA-1 from the actual signing certificate. Use Play App Signing's certificate for store installs. Enable the Google provider, download the refreshed Android google-services.json and place it in app/src/release/ or app/src/debug/ before building. The file is ignored by Git. Never put an admin key or client secret in the project. BuildConfig contains only public mobile client metadata.

The build reads the package-specific Android entry, registered fingerprints and web OAuth client ID. Unconfigured builds and unmatched signing keys keep email sign-in. CI creates a temporary debug key per runner. Use a stable private key for ongoing provider testing. Verify cancellation, account choice, returning to the correct workspace, sign-out and login again on a device with Play Services. The picker sends its Google credential to Firebase and only the resulting Firebase ID token goes to JKR. Native Google authentication requires independent device testing.

## Test Lab and staff review

Review the displayed balance and masked destination before confirming a call. Formatting characters are removed from international phone numbers. Workspace permissions, destination approval and wallet checks are enforced on the server. An unavailable wallet does not indicate a zero balance. No call or text is sent by viewing the page.

In More, open Follow-ups or Staff handoffs to review outstanding work. Open the original conversation when linked. Accepting a handoff updates its assignment only. A live phone transfer is not performed. Message delivery is separate from staff completion.
