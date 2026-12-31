package ai.jkr.calling

import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.credentials.ClearCredentialStateRequest
import androidx.credentials.CredentialManager
import androidx.credentials.CustomCredential
import androidx.credentials.GetCredentialRequest
import androidx.credentials.exceptions.GetCredentialCancellationException
import androidx.credentials.exceptions.GetCredentialInterruptedException
import androidx.credentials.exceptions.GetCredentialProviderConfigurationException
import androidx.credentials.exceptions.GetCredentialUnsupportedException
import androidx.credentials.exceptions.NoCredentialException
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseNetworkException
import com.google.firebase.FirebaseOptions
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.FirebaseAuthException
import com.google.firebase.auth.GoogleAuthProvider
import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.tasks.await

enum class GoogleSignInState {
    READY,
    NOT_CONFIGURED,
    SIGNATURE_MISMATCH
}

fun hasCompleteFirebaseBuildConfig(): Boolean =
    BuildConfig.GOOGLE_CLIENT.isNotBlank() &&
        BuildConfig.FIREBASE_PROJECT.isNotBlank() &&
        BuildConfig.FIREBASE_APP.isNotBlank() &&
        BuildConfig.FIREBASE_KEY.isNotBlank() &&
        BuildConfig.ANDROID_CERTS.isNotBlank()

// Match Firebase's public SHA-1 certificate identifiers, including the debug suffix.
// The server independently verifies every Firebase ID token.
@Suppress("DEPRECATION")
fun googleSignInStatus(context: Context): GoogleSignInState {
    if (!hasCompleteFirebaseBuildConfig()) return GoogleSignInState.NOT_CONFIGURED
    val matched = runCatching {
        val pm = context.packageManager
        val certs = if (Build.VERSION.SDK_INT >= 28) {
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
                .signingInfo?.apkContentsSigners
        } else {
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES).signatures
        }
        val expected = BuildConfig.ANDROID_CERTS.split(',')
            .map { it.replace(":", "").trim() }
            .filter { it.isNotEmpty() }
        certs.orEmpty().any { cert ->
            val fingerprint = MessageDigest.getInstance("SHA-1").digest(cert.toByteArray())
                .joinToString("") { "%02x".format(it) }
            expected.any { it.equals(fingerprint, ignoreCase = true) }
        }
    }.getOrDefault(false)
    return if (matched) GoogleSignInState.READY else GoogleSignInState.SIGNATURE_MISMATCH
}

fun canUseGoogle(context: Context): Boolean = googleSignInStatus(context) == GoogleSignInState.READY

private fun auth(context: Context): FirebaseAuth {
    val appContext = context.applicationContext
    val name = "jkr-login"
    val app = FirebaseApp.getApps(appContext).firstOrNull { it.name == name }
        ?: FirebaseApp.initializeApp(
            appContext,
            FirebaseOptions.Builder()
                .setApplicationId(BuildConfig.FIREBASE_APP)
                .setProjectId(BuildConfig.FIREBASE_PROJECT)
                .setApiKey(BuildConfig.FIREBASE_KEY)
                .build(),
            name
        )
    return FirebaseAuth.getInstance(app)
}

suspend fun googleLogin(activity: Activity): String? {
    when (googleSignInStatus(activity)) {
        GoogleSignInState.NOT_CONFIGURED ->
            throw ApiError(0, "Google sign-in isn't configured in this build. Use email and password or an email code.")
        GoogleSignInState.SIGNATURE_MISMATCH ->
            throw ApiError(0, "This build's signing key isn't registered for Google sign-in. Use email and password or an email code.")
        GoogleSignInState.READY -> Unit
    }
    try {
        val request = GetCredentialRequest.Builder().addCredentialOption(
            GetSignInWithGoogleOption.Builder(BuildConfig.GOOGLE_CLIENT).build()
        ).build()
        val credential = CredentialManager.create(activity).getCredential(activity, request).credential
        require(
            credential is CustomCredential &&
                credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL
        )
        val token = GoogleIdTokenCredential.createFrom(credential.data).idToken
        val firebase = auth(activity.applicationContext)
        try {
            val result = firebase.signInWithCredential(GoogleAuthProvider.getCredential(token, null)).await()
            return requireNotNull(result.user?.getIdToken(false)?.await()?.token).also {
                require(it.isNotBlank())
            }
        } finally {
            firebase.signOut()
        }
    } catch (_: GetCredentialCancellationException) {
        return null
    } catch (e: CancellationException) {
        throw e
    } catch (_: NoCredentialException) {
        throw ApiError(0, "No Google account found on this device. Add one in Settings or use an email code.")
    } catch (_: GetCredentialUnsupportedException) {
        throw ApiError(0, "Google sign-in isn't supported on this device. Use an email code instead.")
    } catch (_: GetCredentialProviderConfigurationException) {
        throw ApiError(0, "Google Play Services is unavailable or needs an update. Try an email code instead.")
    } catch (_: GetCredentialInterruptedException) {
        throw ApiError(0, "Google sign-in was interrupted. Please try again.")
    } catch (_: FirebaseNetworkException) {
        throw ApiError(0, "Network error reaching Google sign-in. Check your connection and try again.")
    } catch (e: FirebaseAuthException) {
        throw ApiError(0, "Google authentication failed (${e.errorCode}). Try an email code instead.")
    } catch (_: Exception) {
        throw ApiError(0, "Google sign-in is unavailable. Try the email code instead.")
    }
}

suspend fun clearGoogle(context: Context) {
    val appContext = context.applicationContext
    if (!canUseGoogle(appContext)) return
    try {
        auth(appContext).signOut()
        CredentialManager.create(appContext).clearCredentialState(ClearCredentialStateRequest())
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        // The local JKR session has already been removed.
    }
}
