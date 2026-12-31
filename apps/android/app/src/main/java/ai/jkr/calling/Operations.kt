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

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import androidx.compose.ui.platform.LocalContext
import java.time.*
import java.time.format.DateTimeFormatter

private val dateFormat = DateTimeFormatter.ofPattern("d MMM yyyy, h:mm a")
private fun displayDate(raw: String) = runCatching {
    OffsetDateTime.parse(raw).atZoneSameInstant(ZoneId.systemDefault()).format(dateFormat)
}.getOrDefault(raw)
fun seconds(n: Int) = (n / 60).toString() + "m " + (n % 60) + "s"

@Composable
fun Operations(m: Workspace) {
    val data = m.data
    val items = data.rows("items")
    when (m.page) {
        Page.More -> {
            Heading(m.me.optJSONObject("user")?.str("full_name","Account") ?: "Account")
            Tile("Follow-ups","Review customer tasks",Icons.Rounded.Checklist) { m.go(Page.FollowUps) }
            Tile("Staff handoffs","Requests for human help",Icons.Rounded.SupportAgent) { m.go(Page.Handoffs) }
            Tile("Contacts","Customer directory",Icons.Rounded.People) { m.go(Page.Contacts) }
            Tile("Wallet","Balance and trial minutes",Icons.Rounded.AccountBalanceWallet) { m.go(Page.Wallet) }
            Heading("Workspaces")
            m.me.rows("memberships").forEach { row ->
                val id = row.str("workspace_id")
                Tile(row.str("workspace_name"),row.str("role_key"),
                    if (id == m.workspace) Icons.Rounded.CheckCircle else Icons.Rounded.Business) { m.switch(id) }
            }
            Confirm("Request account deletion","Send a request for review? Shared business records may be retained.",!m.busy) {
                m.requestDeletion()
            }
            TextButton(onClick = { m.logout() }) { Text("Sign out") }
        }
        Page.Wallet -> if (data.has("balance_coins")) {
            Text(data.str("balance_coins") + " coins",fontWeight = FontWeight.Bold,fontSize = 32.sp)
            Tile("Available calling time",seconds(data.optInt("available_seconds")),Icons.Rounded.Call)
            Tile("Trial remaining",seconds(data.optInt("trial_seconds_remaining")),Icons.Rounded.Timer)
            Tile("Reserved",seconds(data.optInt("reserved_seconds")),Icons.Rounded.Schedule)
        }
        Page.Calls -> {
            val filter = select("Show",mapOf("all" to "All calls","test" to "Simulation","phone" to "Phone calls"),"all")
            val calls = items.filter { filter == "all" || it.optBoolean("is_mock") == (filter == "test") }
            if (calls.isEmpty() && data.has("items")) Note("No calls here yet.")
            calls.forEach { c ->
                val mock = c.optBoolean("is_mock")
                val title = c.str("contact_name",if (mock) "Simulation" else c.str("direction","Phone call"))
                Tile(title, listOf(if (mock) "Simulation" else "Phone",c.str("status"),
                    displayDate(c.str("started_at"))).joinToString(" · "),Icons.Rounded.Call) { m.go(Page.Detail,c) }
            }
        }
        Page.Detail -> if (data.has("call_id")) {
            Heading(data.str("status") + "  ·  " + data.str("language","Call"))
            Note(displayDate(data.str("started_at")) + "  " + data.str("end_reason"))
            data.optJSONObject("outcome")?.let { Tile(it.str("category"),it.str("notes"),Icons.Rounded.Flag) }
            Heading("Transcript")
            if (data.rows("turns").isEmpty()) Note("No saved turns. Refresh to check for updates.")
            data.rows("turns").forEach { turn ->
                val customer = turn.str("speaker") in setOf("user","customer","caller","human")
                Column(Modifier.fillMaxWidth().padding(start = if (customer) 32.dp else 0.dp,
                    end = if (customer) 0.dp else 32.dp).background(Panel,Shape).padding(16.dp)) {
                    Text(turn.str("speaker") + "  " + turn.str("language"),color = if (customer) Mint else Gold)
                    Text(turn.str("text"))
                }
            }
            if (data.optBoolean("is_mock") && data.str("ended_at").isBlank() &&
                data.str("status") !in setOf("completed","failed","cancelled")) {
                val text = field("Reply as the customer",multiline = true)
                Action("Send reply",text.isNotBlank() && !m.busy) { m.sendTurn(text.trim()) }
                TextButton(enabled = !m.busy,onClick = { m.sendTurn(null) }) { Text("End simulation") }
            }
            Diagnostics(data)
        }
        Page.FollowUps, Page.Handoffs -> {
            val staff = m.page == Page.Handoffs
            val mode = select("Show",mapOf("open" to "Open","all" to "All"),"open")
            val visible = items.filter { mode == "all" || it.str("status") !in
                setOf("completed","resolved","abandoned","cancelled","canceled","failed","sent","delivered") }
            if (visible.isEmpty() && data.has("items")) Note("No matching requests.")
            visible.forEach { row ->
                val id = row.getString("id")
                val status = row.str("status")
                val contact = row.str("contact_name","Customer")
                key(id) {
                    val date = displayDate(row.str("scheduled_for",row.str("created_at")))
                    Tile(contact,"$status · $date",if (staff) Icons.Rounded.SupportAgent else Icons.Rounded.Event)
                    Note(if (staff) row.str("reason","Assistance requested") else row.str("channel","Follow-up"))
                    val call = row.str("call_session_id")
                    if (call.isNotBlank()) TextButton(onClick = { m.go(Page.Detail,json("call_id" to call)) }) {
                        Text("View conversation")
                    }
                    if (staff && status in setOf("pending","requested","open","accepted")) {
                        val accept = status != "accepted"
                        val action = if (accept) "accept" else "resolve"
                        Confirm(if (accept) "Accept request" else "Resolve request",
                            "Update the request for $contact? This does not initiate a call.",!m.busy) {
                            m.save("/handoffs/$id/action",json("action" to action),Page.Handoffs)
                        }
                    } else if (!staff && status in setOf("pending","scheduled","open") &&
                        row.str("channel").lowercase() !in setOf("whatsapp","sms","email")) {
                        Confirm("Mark complete","Close this follow-up for $contact without calling or sending a message?",!m.busy) {
                            m.save("/follow-ups/$id/complete",JSONObject(),Page.FollowUps)
                        }
                    }
                    HorizontalDivider()
                }
            }
        }
        Page.Contacts -> {
            Action("New contact") { m.go(Page.AddContact) }
            val query = field("Find by name").trim()
            items.filter { it.str("full_name").contains(query,true) }.forEach { c ->
                Tile(c.str("full_name"),c.str("phone_masked") + "  ·  " +
                    (if (c.optBoolean("is_suppressed")) "Excluded" else c.str("consent_status")), Icons.Rounded.Person)
            }
        }
        Page.AddContact -> {
            val name = field("Full name",limit = 200)
            val phone = field("Phone with country code",type = KeyboardType.Phone,limit = 32)
            Note("Saving a contact does not grant calling consent.")
            Action("Save contact",!m.busy && name.isNotBlank() && phone.startsWith("+")) {
                m.save("/contacts",json("full_name" to name.trim(),"phone" to phone.trim()),Page.Contacts)
            }
        }
        Page.Bookings -> {
            Action("New appointment") { m.go(Page.NewBooking) }
            Note("Times shown in " + ZoneId.systemDefault().id)
            if (items.isEmpty() && data.has("items")) Note("No appointments yet.")
            items.forEach { booking ->
                key(booking.str("id")) {
                    val title = booking.str("contact_name","Appointment")
                    val date = displayDate(booking.str("scheduled_for"))
                    Tile(title,listOf(date,booking.str("location"),booking.str("status")).filter { it.isNotBlank() }
                        .joinToString("  ·  "), Icons.Rounded.Event)
                    if (booking.str("whatsapp_status").isNotBlank()) Note("WhatsApp · " + booking.str("whatsapp_status"))
                    if (booking.str("status") == "scheduled") {
                        TextButton(onClick = { m.go(Page.Move,booking) }) { Text("Reschedule") }
                        Confirm("Cancel appointment","Cancel $title on $date?",!m.busy) {
                            m.save("/appointments/" + booking.getString("id") + "/cancel",JSONObject(),Page.Bookings)
                        }
                    }
                }
            }
        }
        Page.NewBooking, Page.Move -> Booking(m)
        else -> Unit
    }
}

@Composable
private fun Booking(m: Workspace) {
    val context = LocalContext.current
    val moving = m.page == Page.Move
    val prev = m.selected.str("scheduled_for")
    val name = if (moving) m.selected.str("contact_name","Appointment") else field("Customer name")
    val phone = if (moving) "" else field("Phone with country code",type = KeyboardType.Phone)
    val location = if (moving) "" else field("Location (optional)")
    var slot by remember { mutableStateOf(runCatching {
        OffsetDateTime.parse(prev).atZoneSameInstant(ZoneId.systemDefault())
    }.getOrElse { ZonedDateTime.now().plusHours(1).withMinute(0).withSecond(0).withNano(0) }) }
    if (moving) Note("Currently " + displayDate(prev))
    Tile("Date",slot.toLocalDate().toString(),Icons.Rounded.Event) {
        DatePickerDialog(context,{ _,y,month,day -> slot = ZonedDateTime.of(
            LocalDate.of(y,month+1,day),slot.toLocalTime(),slot.zone) },
            slot.year,slot.monthValue-1,slot.dayOfMonth).show()
    }
    Tile("Time",slot.format(DateTimeFormatter.ofPattern("h:mm a z")),Icons.Rounded.Schedule) {
        TimePickerDialog(context,{ _,h,min -> slot = slot.withHour(h).withMinute(min) },slot.hour,slot.minute,false).show()
    }
    Confirm(if (moving) "Reschedule" else "Book appointment",name + " · " + slot.format(dateFormat) +
        " (" + slot.zone.id + "). Configured reminders may be sent.",
        !m.busy && slot.isAfter(ZonedDateTime.now()) && name.isNotBlank() && (moving || phone.startsWith("+"))) {
        val body = json("scheduled_for" to slot.toOffsetDateTime().toString())
        if (moving) m.save("/appointments/" + m.selected.getString("id") + "/reschedule",
            body.put("previous",prev),Page.Bookings)
        else m.save("/appointments",body.put("customer_name",name.trim()).put("phone",phone.trim())
            .put("location",location.trim()),Page.Bookings)
    }
}
