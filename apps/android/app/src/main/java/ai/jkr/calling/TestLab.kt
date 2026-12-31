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
import org.json.JSONArray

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

@Composable
fun TestLab(m: Workspace) {
    val data = m.data
    val agent = m.selected
    Heading(agent.str("name"))
    OutlinedButton(onClick = { m.simulate() }, enabled = !m.busy) { Text("Try a text simulation") }
    if (!data.has("items")) {
        Note("Test destinations unavailable. Refresh to reconnect.")
        return
    }
    val verified = data.rows("items").filter { it.str("state") == "verified" && data.optBoolean("enabled") }
    val options = verified.associate { it.str("id") to it.str("masked") } + ("" to "Administrator-approved number")
    val saved = select("Call destination",options,verified.firstOrNull()?.str("id").orEmpty())
    key(saved) {
        val phone = if (saved.isBlank()) field("Phone with country code",type = KeyboardType.Phone,limit = 40).trim() else ""
        if (data.optBoolean("admin_list_invalid") && saved.isBlank()) Note("An administrator must correct the approved number list.")
        val name = field("Customer name (optional)",limit = 100)
        val label = if (saved.isBlank()) "ending in " + phone.takeLast(4) else options[saved].orEmpty()
        key(phone) {
            val consent = permission("I have permission to place this test call.")
            Confirm("Start phone call","Call the number $label using this agent? This uses real calling credits.",
                !m.busy && consent && (saved.isNotBlank() ||
                    (!data.optBoolean("admin_list_invalid") && phone.matches(Regex("[+][1-9][0-9]{6,14}"))))) {
                val payload = callPayload(agent.getString("id"),saved,phone)
                if (name.isNotBlank()) payload.put("customer_name",name.trim())
                m.save("/live-call",payload,Page.Detail)
            }
        }
    }
    HorizontalDivider()
    Heading("Test numbers")
    val canSend = data.optBoolean("can_send")
    if (!canSend) Note("SMS verification is off. You can still use administrator-approved numbers.")
    data.rows("items").forEach { row ->
        val id = row.getString("id")
        val label = row.str("masked")
        val status = row.str("state")
        key(id) {
            Tile(label,status,if (status == "verified") Icons.Rounded.Verified else Icons.Rounded.Schedule)
            if (canSend && status != "verified") {
                if (status == "pending") {
                    val code = field("SMS code",type = KeyboardType.NumberPassword,limit = 6)
                    Action("Verify number",!m.busy && code.matches(Regex("[0-9]{6}"))) {
                        m.destination("/$id/verify",json("code" to code))
                    }
                }
                Confirm("Resend code","I have permission to send another SMS to $label. SMS fees may apply.",!m.busy) {
                    m.destination("",json("consent" to true,"destination_id" to id))
                }
            }
            Confirm("Remove $label","Remove this number from the workspace? Independent administrator approvals still apply.",!m.busy) {
                m.destination("/$id",JSONObject(),"DELETE")
            }
        }
    }
    if (canSend) {
        Heading("Add test number")
        val number = field("Mobile number with + prefix",type = KeyboardType.Phone,limit = 40).trim()
        key(number) {
            val ok = permission("I have permission to send a verification SMS to this number.")
            Confirm("Send verification code","Send one SMS to the number ending in " + number.takeLast(4) +
                "? SMS fees may apply.",!m.busy && ok && number.matches(Regex("[+][1-9][0-9]{6,14}"))) {
                m.destination("",json("phone" to number,"consent" to true))
            }
        }
    }
}
