package ai.jkr.calling

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject
import java.time.Instant
import java.time.OffsetDateTime
import kotlinx.coroutines.delay

@Composable
fun Confirm(label: String, detail: String, enabled: Boolean, click: () -> Unit) {
    var ask by remember { mutableStateOf(false) }
    OutlinedButton(enabled = enabled,onClick = { ask = true },
        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) { Text(label) }
    if (ask) AlertDialog(onDismissRequest = { ask = false },
        title = { Text(label) },text = { Text(detail) },
        confirmButton = { TextButton(enabled = enabled,onClick = { ask = false; click() }) { Text("Confirm") } },
        dismissButton = { TextButton(onClick = { ask = false }) { Text("Cancel") } })
}

@Composable
private fun permission(label: String): Boolean {
    var checked by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth().clickable { checked = !checked },verticalAlignment = Alignment.CenterVertically) {
        Checkbox(checked, { checked = it })
        Text(label,fontSize = 14.sp)
    }
    return checked
}

fun normalizePhone(input: String): String = input.trim()
    .filterNot { it.isWhitespace() || it in "()-" }
    .takeIf { it.matches(Regex("[+][1-9][0-9]{6,14}")) }.orEmpty()

@Composable
fun TestLab(m: Workspace) {
    val data = m.data
    val agent = m.selected
    Heading(agent.str("name"))
    OutlinedButton(onClick = { m.simulate() }, enabled = !m.busy) { Text("Try a text simulation") }
    if (!data.has("items")) {
        if (m.busy) Note("Loading test destinations…")
        else {
            Note("Test destinations unavailable. Check your connection.")
            OutlinedButton(onClick = { m.refresh() }) { Text("Retry") }
        }
        return
    }
    val remaining = data.optJSONObject("wallet")?.opt("available_seconds") as? Number
    when {
        remaining == null -> Note("Balance unavailable. The server checks credits before placing a call.")
        remaining.toLong() <= 0L -> {
            Note("No calling time left. Recharge your wallet to place live calls.")
            OutlinedButton(
                onClick = { m.openBuyCoins() },
                enabled = !m.busy,
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
            ) {
                Icon(Icons.Rounded.AddCard, null, modifier = Modifier.size(18.dp))
                Spacer(Modifier.width(8.dp))
                Text("Buy coins")
            }
        }
        else -> Tile("Available calling time", seconds(remaining.toInt()), Icons.Rounded.Timer)
    }
    val canSend = data.optBoolean("can_send")
    var adding by remember { mutableStateOf(false) }
    OutlinedButton(enabled = !m.busy && canSend, onClick = { adding = !adding },
        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)) {
        Icon(Icons.Rounded.Add, null)
        Spacer(Modifier.width(8.dp))
        Text(if (adding) "Cancel verification" else "Add Test Number")
    }
    if (!canSend) Note("SMS verification is off. Use a saved or administrator-approved destination if available.")
    if (adding) {
        val input = field("International mobile number", "+91 ", KeyboardType.Phone, limit = 40)
        val number = normalizePhone(input)
        Note("Replace +91 with your country code. Verified numbers are shared with this workspace’s testers.")
        if (input.trim() != "+91" && number.isEmpty()) Note("Use one international number with a + prefix.")
        key(input) {
            val permitted = permission("I have permission to send a verification SMS and make test calls.")
            Confirm("Send verification code", "Send one SMS to the number ending in " + number.takeLast(4) +
                "? SMS fees may apply.", !m.busy && permitted && number.isNotBlank()) {
                m.destination("", json("phone" to number, "consent" to true))
            }
        }
        HorizontalDivider()
    }
    val verified = data.rows("items").filter { it.str("state") == "verified" && data.optBoolean("enabled") }
    val options = verified.associate { it.str("id") to it.str("masked") } + ("" to "Administrator-approved number")
    val saved = select("Call destination",options,verified.firstOrNull()?.str("id").orEmpty())
    key(saved) {
        val input = if (saved.isBlank()) field("Phone with country code",type = KeyboardType.Phone,limit = 40) else ""
        val phone = normalizePhone(input)
        if (saved.isBlank()) {
            Note(if (input.isNotBlank() && phone.isEmpty()) "Enter one number starting with + and its country code."
                else "Use an approved number. Spaces, brackets and hyphens are OK.")
        }
        if (data.optBoolean("admin_list_invalid") && saved.isBlank()) Note("An administrator must correct the approved number list.")
        val name = field("Customer name (optional)",limit = 100)
        val label = if (saved.isBlank()) "ending in " + phone.takeLast(4) else options[saved].orEmpty()
        key(phone) {
            val consent = permission("I have permission to place this test call.")
            Confirm("Start phone call","Call the number $label using this agent? This uses real calling credits.",
                !m.busy && (remaining == null || remaining.toLong() > 0) && consent && (saved.isNotBlank() ||
                    (!data.optBoolean("admin_list_invalid") && phone.isNotBlank()))) {
                val payload = callPayload(agent.getString("id"),saved,phone)
                if (name.isNotBlank()) payload.put("customer_name",name.trim())
                m.save("/live-call",payload,Page.Detail)
            }
        }
    }
    HorizontalDivider()
    Heading("Test numbers")
    if (data.rows("items").isEmpty()) Note("No saved numbers yet.")
    data.rows("items").forEach { row ->
        val id = row.getString("id")
        val label = row.str("masked")
        val status = row.str("state")
        key(id) {
            val expiry = remember(row) {
                runCatching { OffsetDateTime.parse(row.str("expires_at")).toInstant() }.getOrNull()
            }
            var now by remember { mutableStateOf(Instant.now()) }
            LaunchedEffect(expiry) {
                while (expiry != null && expiry.isAfter(now)) {
                    delay(1000)
                    now = Instant.now()
                }
            }
            val left = expiry?.let { (it.epochSecond - now.epochSecond).coerceAtLeast(0) }
            val active = status == "pending" && (left == null || left > 0)
            val waiting = active && left != null && left > 240
            val stateLabel = when {
                status == "verified" -> "Verified"
                active && left != null -> "Pending · expires in " + seconds(left.toInt())
                active -> "Pending"
                status == "pending" -> "Code expired · request another code"
                else -> "Verification failed · request another code"
            }
            Tile(label, stateLabel, if (status == "verified") Icons.Rounded.Verified else Icons.Rounded.Schedule)
            if (canSend && status != "verified") {
                if (active) {
                    val code = field("SMS code",type = KeyboardType.NumberPassword,limit = 6)
                    Action("Verify number",!m.busy && code.matches(Regex("[0-9]{6}"))) {
                        m.destination("/$id/verify",json("code" to code))
                    }
                }
                if (waiting) Note("You can resend in " + ((left ?: 240) - 240) + " seconds.")
                Confirm("Resend code","I have permission to send another SMS to $label. SMS fees may apply.",!m.busy && !waiting) {
                    m.destination("",json("consent" to true,"destination_id" to id))
                }
            }
            Confirm("Remove $label","Remove this number from the workspace? Independent administrator approvals still apply.",!m.busy) {
                m.destination("/$id",JSONObject(),"DELETE")
            }
        }
    }
}
