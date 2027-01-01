package ai.jkr.calling

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.io.IOException
import java.security.KeyStore
import java.util.concurrent.TimeUnit
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Cookie
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

fun json(vararg fields: Pair<String, Any>) = JSONObject().apply {
    fields.forEach { (key, value) -> put(key, value) }
}
fun JSONObject.str(name: String, fallback: String = "") =
    if (isNull(name)) fallback else optString(name).ifBlank { fallback }
fun JSONArray.rows() = List(length()) { getJSONObject(it) }
fun JSONObject.rows(name: String) = optJSONArray(name)?.rows().orEmpty()
class ApiError(val status: Int, message: String) : IOException(message)

private class Session(context: Context) {
    private val storage = context.getSharedPreferences("session", Context.MODE_PRIVATE)
    private val alias = "jkr.session.1"
    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(KeyGenParameterSpec.Builder(alias,
            KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build())
        return generator.generateKey()
    }
    fun clear() { storage.edit().clear().commit() }
    fun save(cookie: Cookie) {
        if (cookie.expiresAt <= System.currentTimeMillis()) return clear()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        cipher.updateAAD(BuildConfig.API_ORIGIN.toByteArray())
        val bytes = cipher.iv + cipher.doFinal(cookie.value.toByteArray())
        val saved = storage.edit().putString("data", Base64.encodeToString(bytes, Base64.NO_WRAP))
            .putLong("deadline", cookie.expiresAt).commit()
        if (!saved) {
            clear()
            throw ApiError(0, "Secure storage is unavailable. Please sign in again.")
        }
    }
    fun read(): String? {
        val stored = storage.getString("data", null) ?: return null
        if (System.currentTimeMillis() >= storage.getLong("deadline", 0)) {
            clear()
            return null
        }
        return runCatching {
            val bytes = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
            cipher.updateAAD(BuildConfig.API_ORIGIN.toByteArray())
            String(cipher.doFinal(bytes, 12, bytes.size - 12), Charsets.UTF_8)
        }.onFailure { clear() }.getOrNull()
    }
}

interface Backend {
    suspend fun signedIn(): Boolean
    suspend fun clear()
    suspend fun request(path: String, method: String = "GET", body: JSONObject? = null,
                        workspace: String = ""): JSONObject
}

class Api(context: Context) : Backend {
    private val session = Session(context)
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(45, TimeUnit.SECONDS)
        .readTimeout(70, TimeUnit.SECONDS)
        .callTimeout(85, TimeUnit.SECONDS)
        .retryOnConnectionFailure(false)
        .followRedirects(false).followSslRedirects(false).build()
    override suspend fun signedIn() = withContext(Dispatchers.IO) { session.read() != null }
    override suspend fun clear() = withContext(Dispatchers.IO) { session.clear() }

    suspend fun recording(callId: String, workspace: String): ByteArray = withContext(Dispatchers.IO) {
        val id = java.util.UUID.fromString(callId)
        require(id.toString().equals(callId, ignoreCase = true) && workspace.isNotBlank())
        val cookie = session.read() ?: throw ApiError(401, "Session expired. Sign in again.")
        val url = okhttp3.HttpUrl.Builder().scheme("https")
            .host(BuildConfig.API_ORIGIN.removePrefix("https://"))
            .addPathSegments("api/v1/calls/$id/recording")
            .addQueryParameter("workspace_id", workspace)
            .build()
        val request = Request.Builder().url(url).header("Cookie", "jkr_session=$cookie")
            .header("Accept", "audio/wav").build()
        client.newCall(request).execute().use { response ->
            if (!response.isSuccessful) throw ApiError(response.code, "Recording unavailable.")
            val body = response.body ?: throw IOException("Missing audio")
            if (body.contentType()?.type != "audio") throw IOException("Expected audio")
            val limit = 25L * 1024 * 1024
            val source = body.source()
            if (body.contentLength() > limit || source.request(limit + 1)) {
                throw ApiError(413, "Recording exceeds the 25 MB playback limit.")
            }
            source.readByteArray().also { if (it.isEmpty()) throw IOException("Missing audio") }
        }
    }

    override suspend fun request(path: String, method: String, body: JSONObject?,
                        workspace: String): JSONObject = withContext(Dispatchers.IO) {
        val url = BuildConfig.API_ORIGIN + "/api/v1" + path
        val builder = Request.Builder().url(url)
        if (workspace.isNotBlank()) builder.url(builder.build().url.newBuilder()
            .addQueryParameter("workspace_id", workspace).build())
        session.read()?.let { builder.header("Cookie", "jkr_session=$it") }
        val payload = if (method in setOf("POST", "PATCH", "PUT") || (method == "DELETE" && body != null)) (body ?: JSONObject())
            .toString().toRequestBody("application/json".toMediaType()) else null
        val req = builder.method(method, payload).header("Accept", "application/json").build()
        client.newCall(req).execute().use { response ->
            val raw = response.body?.string().orEmpty()
            val parsed = runCatching { JSONTokener(raw).nextValue() }.getOrNull()
            if (!response.isSuccessful) {
                val obj = parsed as? JSONObject
                val message = obj?.optJSONObject("error")?.str("message")?.ifBlank { null }
                    ?: (obj?.opt("detail") as? String)?.ifBlank { null }
                    ?: when (response.code) {
                        400 -> "Please check your details and try again."
                        403 -> "You don't have permission for this action."
                        413 -> "The uploaded image is too large. Please pick a smaller screenshot."
                        422 -> "Check the fields and try again."
                        429 -> "Too many requests. Please wait a moment and try again."
                        else -> "Request failed (${response.code})."
                    }
                throw ApiError(response.code, message.take(250))
            }
            Cookie.parseAll(req.url, response.headers)
                .filter { it.name == "jkr_session" && it.secure && it.httpOnly }
                .forEach { session.save(it) }
            when {
                parsed is JSONObject -> parsed
                parsed is JSONArray -> json("items" to parsed)
                response.code == 204 -> JSONObject()
                else -> throw IOException("Unexpected server response")
            }
        }
    }
}
