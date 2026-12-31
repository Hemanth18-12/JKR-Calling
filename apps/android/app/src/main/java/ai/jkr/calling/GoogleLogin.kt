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
import com.google.android.libraries.identity.googleid.GetSignInWithGoogleOption
import com.google.android.libraries.identity.googleid.GoogleIdTokenCredential
import com.google.firebase.FirebaseApp
import com.google.firebase.FirebaseOptions
import com.google.firebase.auth.FirebaseAuth
import com.google.firebase.auth.GoogleAuthProvider
import java.security.MessageDigest
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.tasks.await

// Match Firebase's public SHA-1 certificate identifiers, including the debug suffix.
// The server independently verifies every Firebase ID token.
@Suppress("DEPRECATION")
fun canUseGoogle(context: Context): Boolean {
    if (BuildConfig.GOOGLE_CLIENT.isBlank()) return false
    return runCatching {
        val pm = context.packageManager
        val certs = if (Build.VERSION.SDK_INT >= 28) {
            pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNING_CERTIFICATES)
                .signingInfo?.apkContentsSigners
        } else pm.getPackageInfo(context.packageName, PackageManager.GET_SIGNATURES).signatures
        certs.orEmpty().any { cert ->
            val fingerprint = MessageDigest.getInstance("SHA-1").digest(cert.toByteArray())
                .joinToString("") { "%02x".format(it) }
            BuildConfig.ANDROID_CERTS.split(',').any { it.equals(fingerprint, true) }
        }
    }.getOrDefault(false)
}

private fun auth(context: Context): FirebaseAuth {
    val name = "jkr-login"
    val app = FirebaseApp.getApps(context).firstOrNull { it.name == name }
        ?: FirebaseApp.initializeApp(context, FirebaseOptions.Builder()
            .setApplicationId(BuildConfig.FIREBASE_APP)
            .setProjectId(BuildConfig.FIREBASE_PROJECT)
            .setApiKey(BuildConfig.FIREBASE_KEY).build(), name)
    return FirebaseAuth.getInstance(app)
}

suspend fun googleLogin(activity: Activity): String? {
    try {
        val request = GetCredentialRequest.Builder().addCredentialOption(
            GetSignInWithGoogleOption.Builder(BuildConfig.GOOGLE_CLIENT).build()).build()
        val credential = CredentialManager.create(activity).getCredential(activity, request).credential
        require(credential is CustomCredential &&
            credential.type == GoogleIdTokenCredential.TYPE_GOOGLE_ID_TOKEN_CREDENTIAL)
        val token = GoogleIdTokenCredential.createFrom(credential.data).idToken
        val firebase = auth(activity.applicationContext)
        try {
            val result = firebase.signInWithCredential(GoogleAuthProvider.getCredential(token,null)).await()
            return requireNotNull(result.user?.getIdToken(false)?.await()?.token).also { require(it.isNotBlank()) }
        } finally {
            firebase.signOut()
        }
    } catch (_: GetCredentialCancellationException) {
        return null
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        throw ApiError(0,"Google sign-in is unavailable. Try the email code instead.")
    }
}

suspend fun clearGoogle(context: Context) {
    if (!canUseGoogle(context)) return
    try {
        auth(context).signOut()
        CredentialManager.create(context).clearCredentialState(ClearCredentialStateRequest())
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        // The local JKR session has already been removed.
    }
}
