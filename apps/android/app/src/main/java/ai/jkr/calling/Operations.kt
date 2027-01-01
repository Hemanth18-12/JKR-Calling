package ai.jkr.calling

import android.app.DatePickerDialog
import android.app.TimePickerDialog
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.*
import java.time.format.DateTimeFormatter
import kotlin.math.max
import org.json.JSONObject

private val dateFormat = DateTimeFormatter.ofPattern("d MMM yyyy, h:mm a")
fun displayDate(raw: String): String =
    if (raw.isBlank()) "" else runCatching {
        OffsetDateTime.parse(raw).atZoneSameInstant(ZoneId.systemDefault()).format(dateFormat)
    }.getOrDefault(raw)

fun seconds(n: Int): String {
    val safe = max(0, n)
    return "${safe / 60}m ${safe % 60}s"
}

@Composable
fun Operations(m: Workspace) {
    val data = m.data
    val items = data.rows("items")
    when (m.page) {
        Page.Profile -> ProfileScreen(m)
        Page.Wallet -> WalletScreen(m)
        Page.BuyCoins -> BuyCoinsScreen(m)
        Page.More -> {
            val user = m.me.optJSONObject("user")
            val fullName = user?.str("full_name", "Account") ?: "Account"
            val email = user?.str("email").orEmpty()
            val initials = remember(fullName, email) { userInitials(fullName, email) }
            Row(
                Modifier.fillMaxWidth().background(Panel, Shape)
                    .border(1.dp, Gold.copy(alpha = 0.25f), Shape)
                    .clickable(enabled = !m.busy) { m.go(Page.Profile) }
                    .padding(16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp)
            ) {
                Box(
                    Modifier.size(48.dp).clip(CircleShape)
                        .background(Gold.copy(alpha = 0.18f))
                        .border(1.5.dp, Gold, CircleShape),
                    contentAlignment = Alignment.Center
                ) {
                    Text(initials, color = Gold, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                }
                Column(Modifier.weight(1f)) {
                    Text(fullName, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                    Note(email.ifBlank { "View profile and account settings" })
                }
                Icon(Icons.Rounded.ChevronRight, null, tint = Gold)
            }
            val walletSubtitle = when (val ws = m.walletState) {
                is WalletState.Ready -> "${formatCoins(ws.wallet.balanceCoins)} coins · ${seconds(ws.wallet.availableSeconds)} left"
                WalletState.Forbidden -> "Restricted by workspace role"
                WalletState.Unavailable -> "Balance unavailable · Tap to retry"
                WalletState.Loading -> "Balance, packages and history"
            }
            Tile("Wallet & coins", walletSubtitle, Icons.Rounded.AccountBalanceWallet) { m.go(Page.Wallet) }
            Tile("Purchase coins", "Top up calling coins via UPI QR", Icons.Rounded.AddCard) { m.openBuyCoins() }
            Tile("Contacts", "Customer directory", Icons.Rounded.People) { m.go(Page.Contacts) }
            Tile("Follow-ups", "Review customer tasks", Icons.Rounded.Checklist) { m.go(Page.FollowUps) }
            Tile("Staff handoffs", "Requests for human help", Icons.Rounded.SupportAgent) { m.go(Page.Handoffs) }
            FeatureLinks(m)
            Heading("Workspaces")
            m.me.rows("memberships").forEach { row ->
                val id = row.str("workspace_id")
                val active = id == m.workspace
                Tile(
                    row.str("workspace_name"),
                    formatRoleKey(row.str("role_key")) + if (active) " · Active" else "",
                    if (active) Icons.Rounded.CheckCircle else Icons.Rounded.Business
                ) { if (!active) m.switch(id) }
            }
            Note("App version ${BuildConfig.VERSION_NAME} · Encrypted session storage · No broad device permissions.")
            DeletionConfirmDialogButton(enabled = !m.busy) { m.requestDeletion() }
            Confirm("Sign out", "Sign out of JKR Calling on this device?", !m.busy) { m.logout() }
        }
        Page.Calls -> {
            val filter = select("Show", mapOf("all" to "All calls", "test" to "Simulation", "phone" to "Phone calls"), "all")
            val calls = items.filter { filter == "all" || it.optBoolean("is_mock") == (filter == "test") }
            if (calls.isEmpty() && data.has("items")) Note("No calls here yet.")
            calls.forEach { c ->
                val mock = c.optBoolean("is_mock")
                val title = c.str("contact_name", if (mock) "Simulation" else c.str("direction", "Phone call"))
                Tile(
                    title,
                    listOf(if (mock) "Simulation" else "Phone", c.str("status"), displayDate(c.str("started_at")))
                        .filter { it.isNotBlank() }.joinToString(" · "),
                    Icons.Rounded.Call
                ) { m.go(Page.Detail, c) }
            }
        }
        Page.Detail -> if (data.has("call_id")) {
            Heading(data.str("status") + "  ·  " + data.str("language", "Call"))
            Note(displayDate(data.str("started_at")) + "  " + data.str("end_reason"))
            data.optJSONObject("outcome")?.let { Tile(it.str("category"), it.str("notes"), Icons.Rounded.Flag) }
            if (!data.isNull("duration_seconds")) Note("Duration · " + seconds(data.optInt("duration_seconds")))
            CallRecording(m, data)
            Heading("Transcript")
            if (data.rows("turns").isEmpty()) Note("No saved turns. Refresh to check for updates.")
            data.rows("turns").forEach { turn ->
                val customer = turn.str("speaker") in setOf("user", "customer", "caller", "human")
                Column(
                    Modifier.fillMaxWidth().padding(
                        start = if (customer) 32.dp else 0.dp,
                        end = if (customer) 0.dp else 32.dp
                    ).background(Panel, Shape).padding(16.dp)
                ) {
                    Text(turn.str("speaker") + "  " + turn.str("language"), color = if (customer) Mint else Gold)
                    Text(turn.str("text"))
                }
            }
            if (data.optBoolean("is_mock") && data.str("ended_at").isBlank() &&
                data.str("status") !in setOf("completed", "failed", "cancelled")
            ) {
                val text = field("Reply as the customer", multiline = true)
                Action("Send reply", text.isNotBlank() && !m.busy) { m.sendTurn(text.trim()) }
                TextButton(enabled = !m.busy, onClick = { m.sendTurn(null) }) { Text("End simulation") }
            }
            Diagnostics(data)
        }
        Page.FollowUps, Page.Handoffs -> {
            val staff = m.page == Page.Handoffs
            val mode = select("Show", mapOf("open" to "Open", "all" to "All"), "open")
            val visible = items.filter {
                mode == "all" || it.str("status") !in
                    setOf("completed", "resolved", "abandoned", "cancelled", "canceled", "failed", "sent", "delivered")
            }
            if (visible.isEmpty() && data.has("items")) Note("No matching requests.")
            visible.forEach { row ->
                val id = row.getString("id")
                val status = row.str("status")
                val contact = row.str("contact_name", "Customer")
                key(id) {
                    val date = displayDate(row.str("scheduled_for", row.str("created_at")))
                    Tile(contact, "$status · $date", if (staff) Icons.Rounded.SupportAgent else Icons.Rounded.Event)
                    Note(if (staff) row.str("reason", "Assistance requested") else row.str("channel", "Follow-up"))
                    val call = row.str("call_session_id")
                    if (call.isNotBlank()) TextButton(onClick = { m.go(Page.Detail, json("call_id" to call)) }) {
                        Text("View conversation")
                    }
                    if (staff && status in setOf("pending", "requested", "open", "accepted")) {
                        val accept = status != "accepted"
                        val action = if (accept) "accept" else "resolve"
                        Confirm(
                            if (accept) "Accept request" else "Resolve request",
                            "Update the request for $contact? This does not initiate a call.", !m.busy
                        ) {
                            m.save("/handoffs/$id/action", json("action" to action), Page.Handoffs)
                        }
                    } else if (!staff && status in setOf("pending", "scheduled", "open") &&
                        row.str("channel").lowercase() !in setOf("whatsapp", "sms", "email")
                    ) {
                        Confirm("Mark complete", "Close this follow-up for $contact without calling or sending a message?", !m.busy) {
                            m.save("/follow-ups/$id/complete", JSONObject(), Page.FollowUps)
                        }
                    }
                    HorizontalDivider()
                }
            }
        }
        Page.Contacts -> {
            Action("New contact") { m.go(Page.AddContact) }
            val query = field("Find by name or last digits").trim()
            val matches = items.filter { it.str("full_name").contains(query, true) || it.str("phone_masked").contains(query) }
            if (matches.isEmpty() && data.has("items")) {
                Note(if (items.isEmpty()) "No contacts yet." else "No contacts match \"$query\".")
            }
            matches.forEach { c ->
                Tile(
                    c.str("full_name"),
                    c.str("phone_masked") + "  ·  " +
                        (if (c.optBoolean("is_suppressed")) "Excluded" else c.str("consent_status")),
                    Icons.Rounded.Person
                ) { m.go(Page.Contact, c) }
            }
        }
        Page.AddContact -> {
            val name = field("Full name", limit = 200)
            val phone = field("Phone with country code", type = KeyboardType.Phone, limit = 32)
            val language = select("Preferred language", mapOf("" to "Unspecified") + languages, "")
            val email = field("Email (optional)", type = KeyboardType.Email, limit = 254).trim()
            val location = field("Location (optional)", limit = 200).trim()
            val source = field("Lead source (optional)", limit = 100).trim()
            Note("Saving a contact does not grant calling consent.")
            Action("Save contact", !m.busy && name.isNotBlank() && normalizePhone(phone).isNotBlank()) {
                val body = json("full_name" to name.trim(), "phone" to normalizePhone(phone))
                if (email.isNotEmpty()) body.put("email", email)
                if (language.isNotEmpty()) body.put("preferred_language", language)
                if (location.isNotEmpty()) body.put("location", location)
                if (source.isNotEmpty()) body.put("lead_source", source)
                m.save("/contacts", body, Page.Contacts)
            }
        }
        Page.Bookings -> {
            Action("New appointment") { m.go(Page.NewBooking) }
            Note("Times shown in " + ZoneId.systemDefault().id)
            if (items.isEmpty() && data.has("items")) Note("No appointments yet.")
            val filter = select("Show", mapOf("all" to "All appointments", "upcoming" to "Upcoming",
                "cancelled" to "Cancelled", "rescheduled" to "Rescheduled"), "all")
            val visible = items.filter { filter == "all" || filter == it.str("status") ||
                (filter == "upcoming" && canChangeAppointment(it)) }
            if (items.isNotEmpty() && visible.isEmpty()) Note("No appointments match this filter.")
            visible.forEach { booking ->
                key(booking.str("id")) {
                    val title = booking.str("contact_name", "Appointment")
                    val date = displayDate(booking.str("scheduled_for"))
                    Tile(
                        title,
                        listOf(date, booking.str("location"), booking.str("status")).filter { it.isNotBlank() }
                            .joinToString("  ·  "),
                        Icons.Rounded.Event
                    )
                    if (booking.str("whatsapp_status").isNotBlank()) Note("WhatsApp · " + booking.str("whatsapp_status"))
                    if (booking.str("call_session_id").isNotBlank()) {
                        TextButton(onClick = { m.go(Page.Detail, json("call_id" to booking.str("call_session_id"))) }) {
                            Text("Review call")
                        }
                    }
                    if (canChangeAppointment(booking)) {
                        TextButton(onClick = { m.go(Page.Move, booking) }) { Text("Reschedule") }
                        Confirm("Cancel appointment", "Cancel $title on $date?", !m.busy) {
                            m.save("/appointments/" + booking.getString("id") + "/cancel", JSONObject(), Page.Bookings)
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
    val name = if (moving) m.selected.str("contact_name", "Appointment") else field("Customer name")
    val phone = if (moving) "" else field("Phone with country code", type = KeyboardType.Phone)
    val location = if (moving) "" else field("Location (optional)", limit = 300)
    val minutes = if (moving) m.selected.optInt("duration_minutes", 30)
        else field("Duration in minutes", "30", KeyboardType.Number, limit = 3).toIntOrNull() ?: 0
    if (minutes !in 1..480) Note("Choose a duration between 1 and 480 minutes.")
    if (!moving && phone.isNotBlank() && normalizePhone(phone).isBlank()) Note("Include + and the international country code.")
    var slot by remember {
        mutableStateOf(runCatching {
            OffsetDateTime.parse(prev).atZoneSameInstant(ZoneId.systemDefault())
        }.getOrElse { ZonedDateTime.now().plusHours(1).withMinute(0).withSecond(0).withNano(0) })
    }
    if (moving) Note("Currently " + displayDate(prev))
    Tile("Date", slot.toLocalDate().toString(), Icons.Rounded.Event) {
        DatePickerDialog(
            context,
            { _, y, month, day ->
                slot = ZonedDateTime.of(LocalDate.of(y, month + 1, day), slot.toLocalTime(), slot.zone)
            },
            slot.year, slot.monthValue - 1, slot.dayOfMonth
        ).show()
    }
    Tile("Time", slot.format(DateTimeFormatter.ofPattern("h:mm a z")), Icons.Rounded.Schedule) {
        TimePickerDialog(
            context,
            { _, h, min -> slot = slot.withHour(h).withMinute(min) },
            slot.hour, slot.minute, false
        ).show()
    }
    Confirm(
        if (moving) "Reschedule" else "Book appointment",
        name + " · " + slot.format(dateFormat) + " (" + slot.zone.id + "). Configured reminders may be sent.",
        !m.busy && slot.isAfter(ZonedDateTime.now()) && name.isNotBlank() && minutes in 1..480 &&
            (moving || normalizePhone(phone).isNotBlank())
    ) {
        val body = json("scheduled_for" to slot.toOffsetDateTime().toString())
        if (moving) m.save(
            "/appointments/" + m.selected.getString("id") + "/reschedule",
            body.put("previous", prev),
            Page.Bookings
        )
        else m.save(
            "/appointments",
            body.put("customer_name", name.trim()).put("phone", normalizePhone(phone)).put("location", location.trim())
                .put("duration_minutes", minutes),
            Page.Bookings
        )
    }
}

internal fun canChangeAppointment(booking: JSONObject, now: Instant = Instant.now()): Boolean {
    val scheduled = runCatching { OffsetDateTime.parse(booking.str("scheduled_for")).toInstant() }.getOrNull()
    return scheduled != null && scheduled > now && booking.str("status") in setOf("scheduled", "confirmed", "rescheduled")
}
