package ai.jkr.calling

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.os.Build
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import java.io.ByteArrayOutputStream
import java.net.URLEncoder
import java.text.NumberFormat
import java.util.Base64
import java.util.Locale
import kotlin.math.max
import kotlin.math.roundToInt
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONObject


const val MAX_SCREENSHOT_BYTES = 1_500_000
private const val TARGET_PNG_BYTES = 900_000

object CoinMerchant {
    const val BADGE = "Verified PhonePe Merchant"
    const val NAME = "tejavath Hemanth"
    const val PHONE = "+91 8019101606"
    const val UPI_ID = "8019101606@ybl"
}

data class CoinTier(
    val id: String,
    val priceInr: Int,
    val baseCoins: Int,
    val bonusCoins: Int,
    val totalCoins: Int,
    val label: String,
    val tag: String
)

data class CoinWallet(
    val workspaceId: String,
    val balanceCoins: Int,
    val trialSecondsRemaining: Int,
    val reservedSeconds: Int,
    val availableSeconds: Int,
    val totalRechargedCoins: Int,
    val totalSpentCoins: Int
)

sealed class WalletState {
    data object Loading : WalletState()
    data class Ready(val wallet: CoinWallet) : WalletState()
    data object Unavailable : WalletState()
    data object Forbidden : WalletState()
}

data class ScreenshotResult(
    val dataUri: String,
    val preview: Bitmap,
    val filename: String,
    val sizeBytes: Int,
    val mimeType: String
)

private fun formatIndianInteger(value: Int): String {
    val digits = max(0, value).toString()
    if (digits.length <= 3) return digits
    val head = digits.dropLast(3)
    val tail = digits.takeLast(3)
    val groupedHead = head.reversed().chunked(2).joinToString(",").reversed()
    return "$groupedHead,$tail"
}

fun formatCoins(count: Int): String = formatIndianInteger(count)

fun formatInr(amount: Int): String = "₹" + formatIndianInteger(amount)

fun formatTalkMinutes(totalCoins: Int): String {
    val safe = max(0, totalCoins)
    val minutes = safe / 60
    val rem = safe % 60
    return if (rem == 0) "$minutes min" else "${minutes}m ${rem}s"
}

fun parseCoinTiers(obj: JSONObject): List<CoinTier> = obj.rows("items").mapNotNull { row ->
    val id = row.str("id")
    val price = (row.opt("price_inr") as? Number)?.toInt() ?: return@mapNotNull null
    val base = (row.opt("base_coins") as? Number)?.toInt() ?: return@mapNotNull null
    val bonus = (row.opt("bonus_coins") as? Number)?.toInt() ?: 0
    val total = (row.opt("total_coins") as? Number)?.toInt() ?: (base + bonus)
    if (id.isBlank() || price <= 0 || total <= 0) return@mapNotNull null
    CoinTier(
        id = id,
        priceInr = price,
        baseCoins = max(0, base),
        bonusCoins = max(0, bonus),
        totalCoins = max(0, total),
        label = row.str("label", "Package"),
        tag = row.str("tag")
    )
}

fun parseCoinWallet(obj: JSONObject): CoinWallet? {
    val balanceNum = obj.opt("balance_coins") as? Number ?: return null
    val availableNum = obj.opt("available_seconds") as? Number ?: return null
    return CoinWallet(
        workspaceId = obj.str("workspace_id"),
        balanceCoins = max(0, balanceNum.toInt()),
        trialSecondsRemaining = max(0, (obj.opt("trial_seconds_remaining") as? Number)?.toInt() ?: 0),
        reservedSeconds = max(0, (obj.opt("reserved_seconds") as? Number)?.toInt() ?: 0),
        availableSeconds = max(0, availableNum.toInt()),
        totalRechargedCoins = max(0, (obj.opt("total_recharged_coins") as? Number)?.toInt() ?: 0),
        totalSpentCoins = max(0, (obj.opt("total_spent_coins") as? Number)?.toInt() ?: 0)
    )
}

fun validateTopupInput(tierId: String, screenshotBase64: String, utr: String): String? {
    if (tierId.isBlank()) return "Please select a coin package."
    val rawShot = screenshotBase64.trim()
    if (rawShot.isBlank()) return "Please upload a screenshot of your completed UPI payment."
    val hasPrefix = rawShot.startsWith("data:")
    val payload = if (hasPrefix) {
        val comma = rawShot.indexOf(',')
        if (comma <= 0) return "Invalid payment screenshot format. Please pick the image again."
        val header = rawShot.substring(0, comma).lowercase(Locale.ROOT)
        if (!header.startsWith("data:image/png;base64") &&
            !header.startsWith("data:image/jpeg;base64") &&
            !header.startsWith("data:image/jpg;base64")
        ) return "Please upload a PNG or JPEG payment screenshot."
        rawShot.substring(comma + 1)
    } else rawShot
    val compact = payload.filterNot { it.isWhitespace() }
    if (compact.length < 64) return "The selected screenshot appears empty. Please pick a clear image."
    if (!compact.all { it in 'A'..'Z' || it in 'a'..'z' || it in '0'..'9' || it == '+' || it == '/' || it == '=' }) {
        return "Invalid payment screenshot encoding. Please pick the image again."
    }
    val estimatedBytes = (compact.length.toLong() * 3L) / 4L
    if (estimatedBytes > MAX_SCREENSHOT_BYTES) {
        return "The payment screenshot is too large. Please pick a smaller image."
    }
    val cleanUtr = utr.trim()
    if (cleanUtr.length < 4) return "Enter a valid UTR / Transaction ID (at least 4 characters)."
    if (cleanUtr.length > 64) return "UTR / Transaction ID must be 64 characters or fewer."
    return null
}

fun buildTopupPayload(
    tierId: String,
    screenshotBase64: String,
    utr: String,
    filename: String? = null
): JSONObject {
    val error = validateTopupInput(tierId, screenshotBase64, utr)
    require(error == null) { error ?: "Invalid top-up request" }
    return json(
        "tier_id" to tierId.trim(),
        "screenshot_base64" to screenshotBase64.trim(),
        "utr_reference" to utr.trim()
    ).apply {
        if (!filename.isNullOrBlank()) put("screenshot_filename", filename.take(120))
    }
}

private fun encodeQueryValue(value: String): String =
    URLEncoder.encode(value, "UTF-8").replace("+", "%20")

fun buildUpiPaymentUri(tier: CoinTier, workspaceName: String = ""): String {
    val note = buildString {
        append("JKR Calling ")
        append(tier.id)
        if (workspaceName.isNotBlank()) {
            append(' ')
            append(workspaceName.trim())
        }
    }.take(60)
    return "upi://pay?pa=${encodeQueryValue(CoinMerchant.UPI_ID)}" +
        "&pn=${encodeQueryValue(CoinMerchant.NAME)}" +
        "&am=${tier.priceInr}.00" +
        "&cu=INR" +
        "&tn=${encodeQueryValue(note)}"
}

private fun decodeScaledBitmap(context: Context, uri: Uri, maxEdge: Int): Bitmap? {
    return runCatching {
        if (Build.VERSION.SDK_INT >= 28) {
            val source = ImageDecoder.createSource(context.contentResolver, uri)
            ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
                decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                val width = info.size.width
                val height = info.size.height
                val largest = max(width, height)
                if (largest > maxEdge && largest > 0) {
                    val scale = maxEdge.toFloat() / largest.toFloat()
                    decoder.setTargetSize(
                        max(1, (width * scale).roundToInt()),
                        max(1, (height * scale).roundToInt())
                    )
                }
            }
        } else {
            val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            context.contentResolver.openInputStream(uri)?.use {
                BitmapFactory.decodeStream(it, null, bounds)
            }
            if (bounds.outWidth <= 0 || bounds.outHeight <= 0) return@runCatching null
            var sample = 1
            while (max(bounds.outWidth, bounds.outHeight) / sample > maxEdge * 2) sample *= 2
            val opts = BitmapFactory.Options().apply { inSampleSize = sample }
            val raw = context.contentResolver.openInputStream(uri)?.use {
                BitmapFactory.decodeStream(it, null, opts)
            } ?: return@runCatching null
            val largest = max(raw.width, raw.height)
            if (largest > maxEdge) {
                val scale = maxEdge.toFloat() / largest.toFloat()
                val scaled = Bitmap.createScaledBitmap(
                    raw,
                    max(1, (raw.width * scale).roundToInt()),
                    max(1, (raw.height * scale).roundToInt()),
                    true
                )
                if (scaled !== raw) raw.recycle()
                scaled
            } else raw
        }
    }.getOrNull()
}

private fun compressBitmap(bitmap: Bitmap, format: Bitmap.CompressFormat, quality: Int): ByteArray {
    val out = ByteArrayOutputStream()
    bitmap.compress(format, quality, out)
    return out.toByteArray()
}

private fun scaleDownIfNeeded(source: Bitmap, maxEdge: Int): Bitmap {
    val largest = max(source.width, source.height)
    if (largest <= maxEdge || largest <= 0) return source
    val scale = maxEdge.toFloat() / largest.toFloat()
    return Bitmap.createScaledBitmap(
        source,
        max(1, (source.width * scale).roundToInt()),
        max(1, (source.height * scale).roundToInt()),
        true
    )
}

fun compressPaymentScreenshot(context: Context, uri: Uri): ScreenshotResult? {
    val original = decodeScaledBitmap(context, uri, 1080) ?: return null
    var working = original
    var ownedWorking = false
    try {
        var bytes = compressBitmap(working, Bitmap.CompressFormat.PNG, 100)
        var mime = "image/png"
        var ext = "png"
        if (bytes.size > TARGET_PNG_BYTES) {
            val smaller = scaleDownIfNeeded(working, 800)
            if (smaller !== working) {
                working = smaller
                ownedWorking = true
            }
            bytes = compressBitmap(working, Bitmap.CompressFormat.PNG, 100)
        }
        if (bytes.size > TARGET_PNG_BYTES) {
            mime = "image/jpeg"
            ext = "jpg"
            var quality = 85
            bytes = compressBitmap(working, Bitmap.CompressFormat.JPEG, quality)
            while (bytes.size > MAX_SCREENSHOT_BYTES && quality > 50) {
                quality -= 10
                bytes = compressBitmap(working, Bitmap.CompressFormat.JPEG, quality)
            }
        }
        if (bytes.isEmpty() || bytes.size > MAX_SCREENSHOT_BYTES) {
            if (ownedWorking) working.recycle()
            original.recycle()
            return null
        }
        val b64 = Base64.getEncoder().encodeToString(bytes)
        if (ownedWorking) original.recycle()
        return ScreenshotResult(
            dataUri = "data:$mime;base64,$b64",
            preview = working,
            filename = "upi_payment.$ext",
            sizeBytes = bytes.size,
            mimeType = mime
        )
    } catch (_: Exception) {
        if (ownedWorking) working.recycle()
        original.recycle()
        return null
    }
}

private fun formatFileSize(bytes: Int): String =
    if (bytes >= 1024 * 1024) String.format(Locale.US, "%.1f MB", bytes / (1024f * 1024f))
    else "${max(1, bytes / 1024)} KB"

private fun transactionTypeLabel(type: String): String = when (type) {
    "topup" -> "Coin top-up"
    "call_deduction" -> "Call usage"
    "welcome_trial" -> "Free trial"
    "refund", "adjustment" -> "Adjustment"
    else -> type.replace('_', ' ').replaceFirstChar { it.uppercase() }
}

@Composable
fun CoinsTopBarChip(
    walletState: WalletState,
    selected: Boolean = false,
    onClick: () -> Unit
) {
    val labelText = when (walletState) {
        is WalletState.Ready -> {
            val w = walletState.wallet
            if (w.balanceCoins == 0 && w.trialSecondsRemaining > 0) "${w.trialSecondsRemaining}s"
            else formatCoins(w.balanceCoins)
        }
        WalletState.Loading -> "..."
        WalletState.Unavailable -> "--"
        WalletState.Forbidden -> "—"
    }
    val accessibility = when (walletState) {
        is WalletState.Ready -> {
            val w = walletState.wallet
            "Wallet: ${w.balanceCoins} coins, ${w.trialSecondsRemaining} free trial seconds remaining. Tap to open Wallet."
        }
        WalletState.Loading -> "Wallet balance loading. Tap to open Wallet."
        WalletState.Unavailable -> "Wallet balance unavailable. Tap to retry."
        WalletState.Forbidden -> "Wallet restricted by role. Tap for details."
    }
    val accent = when (walletState) {
        is WalletState.Ready -> if (walletState.wallet.availableSeconds > 0) Gold else Coral
        WalletState.Forbidden -> Muted
        else -> Gold.copy(alpha = 0.78f)
    }
    Surface(
        shape = RoundedCornerShape(50),
        color = if (selected) Gold.copy(alpha = 0.22f) else Panel,
        border = BorderStroke(1.dp, if (selected) Gold else accent.copy(alpha = 0.45f)),
        modifier = Modifier
            .heightIn(min = 48.dp)
            .clip(RoundedCornerShape(50))
            .semantics { contentDescription = accessibility }
            .clickable(role = Role.Button, onClick = onClick)
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 9.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp)
        ) {
            Icon(
                imageVector = if (walletState is WalletState.Forbidden) Icons.Rounded.Lock else Icons.Rounded.MonetizationOn,
                contentDescription = null,
                tint = accent,
                modifier = Modifier.size(15.dp)
            )
            Text(
                text = labelText,
                color = if (walletState is WalletState.Ready) MaterialTheme.colorScheme.onSurface else Muted,
                fontSize = 12.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                softWrap = false
            )
        }
    }
}

@Composable
private fun StatusPill(label: String, tint: Color) {
    Surface(
        shape = RoundedCornerShape(50),
        color = tint.copy(alpha = 0.14f),
        border = BorderStroke(1.dp, tint.copy(alpha = 0.4f))
    ) {
        Text(
            text = label,
            color = tint,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            maxLines = 1,
            modifier = Modifier.padding(horizontal = 10.dp, vertical = 3.dp)
        )
    }
}

@Composable
private fun MetricBox(label: String, value: String, modifier: Modifier = Modifier, valueColor: Color = MaterialTheme.colorScheme.onSurface) {
    Column(
        modifier = modifier
            .background(PanelRaised, RoundedCornerShape(16.dp))
            .padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        Text(label, color = Muted, fontSize = 12.sp)
        Text(value, color = valueColor, fontSize = 14.sp, fontWeight = FontWeight.Bold)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun WalletScreen(m: Workspace) {
    val wState = m.walletState
    when (wState) {
        WalletState.Forbidden -> {
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape).padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.Lock, null, tint = Gold)
                    Heading("Billing access restricted")
                }
                Note("Viewing wallet balances and billing history requires Workspace Owner or Workspace Admin permissions.")
                Note("Your role in ${m.name}: ${formatRoleKey(m.activeRoleKey)}")
            }
        }
        WalletState.Unavailable -> {
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape).padding(24.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(Icons.Rounded.ErrorOutline, null, tint = Amber)
                    Heading("Balance unavailable")
                }
                Note("Couldn't load your coin balance right now. We never display a fake zero balance when unavailable.")
                Action("Retry", !m.busy) { m.refresh() }
            }
        }
        WalletState.Loading -> {
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape).padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                CircularProgressIndicator(color = Gold, modifier = Modifier.size(28.dp), strokeWidth = 2.5.dp)
                Note("Loading wallet balance...")
            }
        }
        is WalletState.Ready -> {
            val w = wState.wallet
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape)
                    .border(1.dp, Gold.copy(alpha = 0.35f), Shape)
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(16.dp)
            ) {
                FlowRow(
                    Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("Coin balance", color = Muted, fontSize = 12.sp, fontWeight = FontWeight.Medium)
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            Icon(Icons.Rounded.MonetizationOn, null, tint = Gold, modifier = Modifier.size(28.dp))
                            Text(
                                "${formatCoins(w.balanceCoins)} coins",
                                color = MaterialTheme.colorScheme.onSurface,
                                fontSize = 32.sp,
                                fontWeight = FontWeight.Bold
                            )
                        }
                    }
                    StatusPill(
                        if (w.availableSeconds > 0) "Ready" else "Low balance",
                        if (w.availableSeconds > 0) Mint else Coral
                    )
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricBox("Available time", seconds(w.availableSeconds), Modifier.weight(1f), Gold)
                    MetricBox("Trial left", "${w.trialSecondsRemaining}s", Modifier.weight(1f), Mint)
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    MetricBox("Reserved", seconds(w.reservedSeconds), Modifier.weight(1f))
                    MetricBox("Recharged", formatCoins(w.totalRechargedCoins), Modifier.weight(1f))
                    MetricBox("Spent", formatCoins(w.totalSpentCoins), Modifier.weight(1f))
                }
                Note("Free trial seconds are used first. 1 paid coin = 1 second of AI calling.")
                Action("Purchase coins", !m.busy) {
                    val preferred = m.tiers.firstOrNull { it.id == "tier_250" }?.id ?: m.tiers.firstOrNull()?.id.orEmpty()
                    m.openBuyCoins(preferred)
                }
            }
        }
    }

    val pending = m.topupRequests.filter { it.str("status") == "pending" }
    if (pending.isNotEmpty()) {
        Row(
            Modifier.fillMaxWidth().background(Amber.copy(alpha = 0.12f), Shape)
                .border(1.dp, Amber.copy(alpha = 0.4f), Shape).padding(16.dp),
            verticalAlignment = Alignment.Top,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Icon(Icons.Rounded.HourglassTop, null, tint = Amber, modifier = Modifier.size(20.dp))
            Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(
                    "${pending.size} payment${if (pending.size == 1) "" else "s"} pending admin review",
                    color = Amber, fontWeight = FontWeight.SemiBold, fontSize = 14.sp
                )
                Note("Coins are credited as soon as our team verifies your UPI payment screenshot and UTR.")
            }
        }
    }

    // Coin packages preview (live from GET /api/v1/coins/tiers)
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
        Heading("Coin packages")
        StatusPill("UPI QR", Gold)
    }
    if (m.tiers.isEmpty()) {
        if (m.tiersError.isNotBlank()) {
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Note(m.tiersError)
                OutlinedButton(onClick = { m.refresh() }, enabled = !m.busy) { Text("Retry packages") }
            }
        } else if (m.busy) {
            Note("Loading coin packages...")
        }
    } else {
        m.tiers.forEach { tier ->
            val popular = tier.id == "tier_250"
            Column(
                Modifier.fillMaxWidth()
                    .background(Panel, Shape)
                    .border(
                        width = if (popular) 1.5.dp else 1.dp,
                        color = if (popular) Gold else MaterialTheme.colorScheme.outlineVariant,
                        shape = Shape
                    )
                    .clickable(enabled = !m.busy) { m.openBuyCoins(tier.id) }
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                    Column {
                        Text(tier.label.ifBlank { "Coin Pack" }, fontWeight = FontWeight.SemiBold, fontSize = 14.sp, color = if (popular) Gold else MaterialTheme.colorScheme.onSurface)
                        Text(formatInr(tier.priceInr), fontSize = 20.sp, fontWeight = FontWeight.Bold)
                    }
                    Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        if (tier.tag.isNotBlank()) StatusPill(tier.tag, Mint)
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                            Icon(Icons.Rounded.MonetizationOn, null, tint = Gold, modifier = Modifier.size(16.dp))
                            Text("${formatCoins(tier.totalCoins)} coins", fontWeight = FontWeight.Bold, color = Gold)
                        }
                    }
                }
                val breakdown = if (tier.bonusCoins > 0) {
                    "${formatCoins(tier.baseCoins)} base + ${formatCoins(tier.bonusCoins)} bonus · ${formatTalkMinutes(tier.totalCoins)} talk time"
                } else {
                    "${formatTalkMinutes(tier.totalCoins)} connected AI calling"
                }
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(breakdown, color = Muted, fontSize = 12.sp, modifier = Modifier.weight(1f))
                    Icon(Icons.Rounded.ChevronRight, null, tint = Gold, modifier = Modifier.size(20.dp))
                }
            }
        }
    }

    if (wState !is WalletState.Forbidden) {
        if (m.topupHistoryError.isNotBlank()) {
            Column(
                Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Text("History unavailable", fontWeight = FontWeight.SemiBold, color = Amber, fontSize = 14.sp)
                Note(m.topupHistoryError)
                TextButton(onClick = { m.refresh() }, enabled = !m.busy) { Text("Retry") }
            }
        }

        if (m.canManageBilling && wState is WalletState.Ready) {
            Confirm(
                label = "Reconcile stuck calls",
                detail = "Close any call left in progress for over 15 minutes and release reserved calling seconds?",
                enabled = !m.busy
            ) { m.reconcileCalls() }
        }

        Heading("Top-up requests")
        if (m.topupRequests.isEmpty()) {
            Note("No top-up requests yet. Choose a coin package above to recharge.")
        } else {
            m.topupRequests.forEach { req ->
                val st = req.str("status", "pending").lowercase(Locale.ROOT)
                val (badgeLabel, badgeTint) = when (st) {
                    "approved" -> "Approved" to Mint
                    "rejected" -> "Rejected" to Coral
                    else -> "Pending" to Amber
                }
                key(req.str("id")) {
                    Column(
                        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                            Text(
                                "${formatInr(req.optInt("price_inr"))} · ${formatCoins(req.optInt("total_coins"))} coins",
                                fontWeight = FontWeight.SemiBold,
                                fontSize = 14.sp
                            )
                            StatusPill(badgeLabel, badgeTint)
                        }
                        val code = req.str("request_code")
                        val utr = req.str("utr_reference")
                        val meta = listOfNotNull(
                            code.takeIf { it.isNotBlank() }?.let { "Code: $it" },
                            utr.takeIf { it.isNotBlank() }?.let { "UTR: $it" }
                        ).joinToString(" · ")
                        if (meta.isNotBlank()) Text(meta, color = Muted, fontSize = 12.sp, fontFamily = FontFamily.Monospace)
                        val created = req.str("created_at")
                        if (created.isNotBlank()) Text(displayDate(created), color = Muted, fontSize = 12.sp)
                        val notes = req.str("admin_notes")
                        if (notes.isNotBlank()) Text("Reviewer note: $notes", color = Amber, fontSize = 12.sp)
                    }
                }
            }
        }

        Heading("Recent transactions")
        if (m.transactions.isEmpty()) {
            Note("No transactions yet. Call usage and coin recharges appear here.")
        } else {
            m.transactions.take(30).forEach { tx ->
                val txType = tx.str("transaction_type")
                val delta = tx.optInt("amount_coins")
                val deltaLabel = when {
                    txType == "welcome_trial" -> "+120s"
                    delta > 0 -> "+${formatCoins(delta)}"
                    delta < 0 -> "-${formatCoins(-delta)}"
                    else -> "0"
                }
                val deltaColor = when {
                    txType == "welcome_trial" || delta > 0 -> Mint
                    delta < 0 -> Gold
                    else -> Muted
                }
                key(tx.str("id")) {
                    Column(
                        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top, horizontalArrangement = Arrangement.SpaceBetween) {
                            Column(Modifier.weight(1f).padding(end = 10.dp), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                                Text(transactionTypeLabel(txType), fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                                val desc = tx.str("description")
                                if (desc.isNotBlank()) Note(desc)
                            }
                            Column(horizontalAlignment = Alignment.End) {
                                Text(deltaLabel, color = deltaColor, fontWeight = FontWeight.Bold, fontSize = 14.sp, fontFamily = FontFamily.Monospace)
                                Text("Bal ${formatCoins(tx.optInt("balance_after"))}", color = Muted, fontSize = 12.sp)
                            }
                        }
                        val meta = listOfNotNull(
                            tx.str("created_at").takeIf { it.isNotBlank() }?.let { displayDate(it) },
                            (tx.opt("billable_seconds") as? Number)?.toInt()?.takeIf { txType == "call_deduction" }?.let { "${it}s billed" }
                        ).joinToString(" · ")
                        if (meta.isNotBlank()) Text(meta, color = Muted, fontSize = 12.sp)
                    }
                }
            }
        }
    }
}

@Composable
fun BuyCoinsScreen(m: Workspace) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var processingImage by remember { mutableStateOf(false) }
    var imageError by remember { mutableStateOf("") }
    var upiFeedback by remember { mutableStateOf("") }
    var zoomOpen by remember { mutableStateOf(false) }

    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        processingImage = true
        imageError = ""
        scope.launch {
            val encoded = withContext(Dispatchers.IO) { compressPaymentScreenshot(context, uri) }
            processingImage = false
            if (encoded == null) {
                imageError = "Couldn't read that image or it exceeds 1.5 MB. Please choose a clear PNG or JPEG screenshot."
            } else {
                m.attachTopupScreenshot(encoded)
            }
        }
    }

    val submitted = m.submittedTopup
    if (submitted != null) {
        val reqCode = submitted.str("request_code").ifBlank { submitted.str("id").take(8) }
        val tierId = submitted.str("tier_id")
        val tierLabel = m.tiers.firstOrNull { it.id == tierId }?.label?.ifBlank { null }
            ?: when (tierId) {
                "tier_100" -> "Starter"
                "tier_250" -> "Most Popular"
                "tier_400" -> "Pro Value"
                else -> tierId
            }
        Column(
            Modifier.fillMaxWidth().background(Panel, Shape)
                .border(1.dp, Mint.copy(alpha = 0.5f), Shape)
                .padding(22.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(16.dp)
        ) {
            Box(
                Modifier.size(64.dp).background(Mint.copy(alpha = 0.16f), CircleShape)
                    .border(1.dp, Mint.copy(alpha = 0.45f), CircleShape),
                contentAlignment = Alignment.Center
            ) {
                Icon(Icons.Rounded.CheckCircle, null, tint = Mint, modifier = Modifier.size(34.dp))
            }
            Text("Payment proof submitted", fontSize = 20.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center)
            Note("Your request is pending admin verification. Coins will be credited right after approval.")
            Column(
                Modifier.fillMaxWidth().background(PanelRaised, RoundedCornerShape(16.dp)).padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                SummaryRow("Request code", reqCode, valueColor = Gold, monospace = true)
                SummaryRow("Package", tierLabel)
                SummaryRow("Amount paid", formatInr(submitted.optInt("price_inr")), valueColor = Mint)
                SummaryRow("Coins on approval", "${formatCoins(submitted.optInt("total_coins"))} coins", valueColor = Gold)
                val utr = submitted.str("utr_reference")
                if (utr.isNotBlank()) SummaryRow("UTR", utr, monospace = true)
                SummaryRow("Status", "Pending admin review", valueColor = Amber)
            }
            Action("Back to Wallet") {
                m.resetBuyCoinsForm()
                m.go(Page.Wallet)
            }
            OutlinedButton(
                onClick = { m.resetBuyCoinsForm() },
                shape = RoundedCornerShape(16.dp),
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) { Text("Submit another top-up") }
        }
        return
    }

    // Selected tier resolution
    val tiers = m.tiers
    val selectedTier = tiers.firstOrNull { it.id == m.selectedTierId }
        ?: tiers.firstOrNull { it.id == "tier_250" }
        ?: tiers.firstOrNull()

    Surface(
        shape = RoundedCornerShape(50),
        color = Gold.copy(alpha = 0.14f),
        border = BorderStroke(1.dp, Gold.copy(alpha = 0.4f))
    ) {
        Text(
            "1 Coin = 1 Second of AI Voice Calling",
            color = Gold,
            fontSize = 12.sp,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp)
        )
    }

    if (!m.canManageBilling) {
        Row(
            Modifier.fillMaxWidth().background(Amber.copy(alpha = 0.12f), Shape)
                .border(1.dp, Amber.copy(alpha = 0.45f), Shape).padding(16.dp),
            verticalAlignment = Alignment.Top,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Icon(Icons.Rounded.Warning, null, tint = Amber, modifier = Modifier.size(20.dp))
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("Owner permission required", color = Amber, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                Note("Only the Workspace Owner can submit coin top-up requests. Your role is ${formatRoleKey(m.activeRoleKey)}. Do not send a payment from this account.")
            }
        }
    }

    Heading("Choose a package")
    if (tiers.isEmpty()) {
        Column(
            Modifier.fillMaxWidth().background(Panel, Shape).padding(24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            if (m.tiersError.isNotBlank()) {
                Icon(Icons.Rounded.ErrorOutline, null, tint = Amber)
                Note(m.tiersError)
                Action("Retry packages", !m.busy) { m.refresh() }
            } else {
                CircularProgressIndicator(color = Gold, modifier = Modifier.size(26.dp), strokeWidth = 2.5.dp)
                Note("Loading coin packages...")
            }
        }
        return
    }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        tiers.forEach { tier ->
            val isSelected = selectedTier?.id == tier.id
            Row(
                Modifier.fillMaxWidth()
                    .background(if (isSelected) Gold.copy(alpha = 0.12f) else Panel, Shape)
                    .border(if (isSelected) 1.5.dp else 1.dp, if (isSelected) Gold else MaterialTheme.colorScheme.outlineVariant, Shape)
                    .clickable(enabled = !m.submittingTopup) { m.selectedTierId = tier.id }
                    .padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Icon(
                    imageVector = if (isSelected) Icons.Rounded.CheckCircle else Icons.Rounded.RadioButtonUnchecked,
                    contentDescription = null,
                    tint = if (isSelected) Gold else Muted
                )
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text(tier.label.ifBlank { "Package" }, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                        if (tier.tag.isNotBlank()) StatusPill(tier.tag, Mint)
                    }
                    val detail = if (tier.bonusCoins > 0) {
                        "${formatCoins(tier.baseCoins)} + ${formatCoins(tier.bonusCoins)} bonus · ${formatTalkMinutes(tier.totalCoins)}"
                    } else {
                        "${formatCoins(tier.totalCoins)} coins · ${formatTalkMinutes(tier.totalCoins)}"
                    }
                    Text(detail, color = Muted, fontSize = 12.sp)
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(formatInr(tier.priceInr), fontWeight = FontWeight.Bold, fontSize = 20.sp, color = if (isSelected) Gold else MaterialTheme.colorScheme.onSurface)
                    Text("${formatCoins(tier.totalCoins)}c", fontSize = 12.sp, color = Mint)
                }
            }
        }
    }

    if (selectedTier == null) return

    // Step 1: Verified UPI Payment
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape)
            .border(1.dp, MaterialTheme.colorScheme.outlineVariant, Shape)
            .padding(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        StatusPill(CoinMerchant.BADGE, Mint)
        Text("Step 1 · Pay via UPI", fontWeight = FontWeight.Bold, fontSize = 20.sp)
        Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(CoinMerchant.NAME, fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
            Text(
                "${CoinMerchant.PHONE} · ${CoinMerchant.UPI_ID}",
                color = Muted,
                fontSize = 12.sp,
                fontFamily = FontFamily.Monospace
            )
        }
        Box(
            Modifier.size(230.dp)
                .clip(RoundedCornerShape(16.dp))
                .background(Color(0xFF06080D))
                .border(1.5.dp, Gold.copy(alpha = 0.45f), RoundedCornerShape(16.dp))
                .padding(8.dp),
            contentAlignment = Alignment.Center
        ) {
            Image(
                painter = painterResource(R.drawable.payment_qr),
                contentDescription = "PhonePe UPI QR code for ${CoinMerchant.NAME}",
                contentScale = ContentScale.Fit,
                modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(12.dp))
            )
        }
        Text(
            "Pay exactly ${formatInr(selectedTier.priceInr)}",
            color = Mint,
            fontSize = 14.sp,
            fontWeight = FontWeight.Bold
        )
        Text(
            "Scan with PhonePe, Google Pay, Paytm, or BHIM.",
            color = Muted, fontSize = 12.sp, textAlign = TextAlign.Center
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            OutlinedButton(
                onClick = {
                    val clipboard = context.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                    clipboard.setPrimaryClip(ClipData.newPlainText("UPI ID", CoinMerchant.UPI_ID))
                    upiFeedback = "UPI ID copied: ${CoinMerchant.UPI_ID}"
                },
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.weight(1f).heightIn(min = 46.dp)
            ) {
                Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Copy UPI", maxLines = 1, fontSize = 14.sp)
            }
            Button(
                onClick = {
                    val uri = Uri.parse(buildUpiPaymentUri(selectedTier, m.name))
                    val intent = Intent(Intent.ACTION_VIEW, uri)
                    try {
                        context.startActivity(intent)
                        upiFeedback = ""
                    } catch (_: ActivityNotFoundException) {
                        upiFeedback = "No UPI app found on this device. Scan the QR or copy the UPI ID."
                    } catch (_: SecurityException) {
                        upiFeedback = "Couldn't open a UPI app. Scan the QR or copy the UPI ID."
                    }
                },
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.weight(1f).heightIn(min = 46.dp)
            ) {
                Icon(Icons.Rounded.OpenInNew, null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Open UPI", maxLines = 1, fontSize = 14.sp)
            }
        }
        if (upiFeedback.isNotBlank()) {
            Text(upiFeedback, color = Gold, fontSize = 12.sp, textAlign = TextAlign.Center)
        }
    }

    // Step 2: Upload Payment Screenshot
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("Step 2 · Upload payment screenshot", fontWeight = FontWeight.Bold, fontSize = 20.sp)
        Note("Choose the completed UPI confirmation screenshot showing amount and UTR. No storage permission is needed.")
        val shot = m.topupScreenshot
        if (shot != null) {
            Row(
                Modifier.fillMaxWidth().background(PanelRaised, RoundedCornerShape(16.dp)).padding(12.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp)
            ) {
                Image(
                    bitmap = shot.preview.asImageBitmap(),
                    contentDescription = "Selected payment screenshot thumbnail. Tap to enlarge.",
                    contentScale = ContentScale.Crop,
                    modifier = Modifier.size(64.dp).clip(RoundedCornerShape(10.dp))
                        .border(1.dp, Gold.copy(alpha = 0.45f), RoundedCornerShape(10.dp))
                        .clickable { zoomOpen = true }
                )
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text("Screenshot attached", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                    Text(
                        "${formatFileSize(shot.sizeBytes)} · ${if (shot.mimeType == "image/png") "PNG" else "JPEG"} · Tap to zoom",
                        color = Muted, fontSize = 12.sp
                    )
                }
                IconButton(
                    onClick = { m.clearTopupScreenshot() },
                    enabled = !m.submittingTopup
                ) {
                    Icon(Icons.Rounded.Delete, "Remove screenshot", tint = Coral)
                }
            }
            if (zoomOpen) {
                Dialog(onDismissRequest = { zoomOpen = false }) {
                    Column(
                        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
                            Text("Payment screenshot", fontWeight = FontWeight.Bold)
                            IconButton(onClick = { zoomOpen = false }) { Icon(Icons.Rounded.Close, "Close") }
                        }
                        Image(
                            bitmap = shot.preview.asImageBitmap(),
                            contentDescription = "Payment screenshot full preview",
                            contentScale = ContentScale.Fit,
                            modifier = Modifier.fillMaxWidth().heightIn(max = 460.dp).clip(RoundedCornerShape(12.dp))
                        )
                    }
                }
            }
        }
        OutlinedButton(
            onClick = {
                picker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
            },
            enabled = !processingImage && !m.submittingTopup,
            shape = RoundedCornerShape(16.dp),
            modifier = Modifier.fillMaxWidth().heightIn(min = 50.dp)
        ) {
            if (processingImage) {
                CircularProgressIndicator(color = Gold, modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
                Spacer(Modifier.width(8.dp))
                Text("Preparing image...")
            } else {
                Icon(Icons.Rounded.AddPhotoAlternate, null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text(if (shot == null) "Pick payment screenshot" else "Change screenshot")
            }
        }
        if (imageError.isNotBlank()) {
            Text(imageError, color = Coral, fontSize = 12.sp)
        }
    }

    // Step 3: UTR / Reference
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Text("Step 3 · Enter UTR / Transaction ID", fontWeight = FontWeight.Bold, fontSize = 20.sp)
        val utr = m.topupUtr
        val trimmedLen = utr.trim().length
        OutlinedTextField(
            value = utr,
            onValueChange = { if (it.length <= 64) m.topupUtr = it },
            modifier = Modifier.fillMaxWidth(),
            label = { Text("UTR / UPI Transaction ID *") },
            placeholder = { Text("e.g. 428190182746") },
            singleLine = true,
            enabled = !m.submittingTopup,
            isError = utr.isNotEmpty() && trimmedLen < 4,
            supportingText = { Text("4–64 characters from your payment receipt ($trimmedLen/64)") },
            shape = RoundedCornerShape(16.dp),
            keyboardOptions = KeyboardOptions(
                keyboardType = KeyboardType.Ascii,
                capitalization = KeyboardCapitalization.Characters
            )
        )
    }

    val validationError = remember(selectedTier.id, m.topupScreenshot, m.topupUtr) {
        validateTopupInput(selectedTier.id, m.topupScreenshot?.dataUri.orEmpty(), m.topupUtr)
    }
    val canSubmit = m.canManageBilling && !m.busy && !m.submittingTopup && !processingImage && validationError == null
    Button(
        onClick = { m.submitTopup(selectedTier.id) },
        enabled = canSubmit,
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.fillMaxWidth().heightIn(min = 54.dp)
    ) {
        if (m.submittingTopup) {
            CircularProgressIndicator(color = Ink, modifier = Modifier.size(18.dp), strokeWidth = 2.dp)
            Spacer(Modifier.width(8.dp))
            Text("Submitting payment proof...", fontWeight = FontWeight.Bold, fontSize = 14.sp)
        } else {
            Icon(Icons.Rounded.Upload, null, modifier = Modifier.size(18.dp))
            Spacer(Modifier.width(8.dp))
            Text(
                "I've Paid ${formatInr(selectedTier.priceInr)} · Submit",
                fontWeight = FontWeight.Bold,
                fontSize = 14.sp
            )
        }
    }
    Row(
        Modifier.fillMaxWidth().background(PanelRaised, RoundedCornerShape(16.dp)).padding(16.dp),
        verticalAlignment = Alignment.Top,
        horizontalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Icon(Icons.Rounded.Info, null, tint = Gold, modifier = Modifier.size(18.dp))
        Note("Manual verification keeps billing safe. Once confirmed, ${formatCoins(selectedTier.totalCoins)} coins will be credited to ${m.name}.")
    }
}

@Composable
internal fun SummaryRow(label: String, value: String, valueColor: Color = MaterialTheme.colorScheme.onSurface, monospace: Boolean = false) {
    Row(
        Modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.SpaceBetween
    ) {
        Text(label, color = Muted, fontSize = 12.sp)
        Text(
            value,
            color = valueColor,
            fontSize = 14.sp,
            fontWeight = FontWeight.SemiBold,
            fontFamily = if (monospace) FontFamily.Monospace else FontFamily.Default,
            textAlign = TextAlign.End,
            modifier = Modifier.padding(start = 12.dp)
        )
    }
}
