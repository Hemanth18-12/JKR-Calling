# JKR Calling for Android 1.2

The Android launcher displays a native Jetpack Compose activity. It needs Android 8 or newer and internet access. There is no browser activity, web view or app-link dependency. Static shortcuts open Agents, Calls, Appointments and Wallet inside the app. No phone, contact, microphone or SMS runtime permission is required.

## Sign in

Use a JKR password or request an email code for the address attached to an existing account, including accounts created through Google. New users can sign up with email. This version does not include the Google account picker. The Android Keystore protects the saved session. Signing out removes it locally and requests server revocation. Sign out before handing a device to another person.

## Workflows

- Create or select a workspace, configure agents in five language profiles, edit draft greetings, business and branch details, then publish. The web editor retains advanced voice, tool and policy controls.
- Tap a published agent under Home to open Test Lab. Text simulation uses the server simulation endpoint. For phone calls choose a saved destination or use an approved international number. Confirm permission before dialing. Live calls can incur charges. New SMS verification is only available when configured on the API and can incur separate charges. The client never grants its own access.
- Open Calls for conversations and backend measurements. Refresh for recent updates. Open Visits for existing appointments, booking, rescheduling and cancellation. Native pickers show the device time zone.
- More provides workspace selection, contacts, wallet information, logout and deletion requests. Campaign management, integrations, bulk imports, billing transactions, advanced analytics and administration remain on the website.

## Build

From apps/android with JDK 17 and Android SDK platform 36 installed, run:

    bash gradlew :app:testDebugUnitTest :app:assembleDebug :app:lintDebug :app:bundleRelease
    bash gradlew :app:connectedDebugAndroidTest

Set -PjkrApiOrigin=https://example.org to point at a separate HTTPS API origin. The default is https://jkr-api.onrender.com. Never include provider secrets in the APK.

Download JKR-Android-review from a successful Android review build in GitHub Actions. Extract the archive and install app-debug.apk on a test device. Debug ID ai.jkr.calling.debug uses a temporary signing key on CI. If a prior debug APK was signed with another key, Android requires removing the old debug build first, clearing its local app data. Server-side records remain on the account.

The release ID is ai.jkr.calling. The release bundle is unsigned unless the build machine supplies JKR_ANDROID_KEYSTORE, JKR_ANDROID_STORE_PASSWORD, JKR_ANDROID_KEY_ALIAS and JKR_ANDROID_KEY_PASSWORD. Keep those outside Git. A review APK is not a store release. Use a stable signing key for distributed updates.
