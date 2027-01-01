package ai.jkr.calling

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.input.KeyboardType
import org.json.JSONObject
import java.time.ZoneId

@Composable
internal fun AdminView(m: Workspace) {
    val d = m.data
    val entries = d.rows("items")
    when (m.page) {
        Page.Integrations -> {
            val browser = LocalUriHandler.current
            Note("Manage connections in your signed-in browser, then refresh here.")
            Action("Manage integrations") {
                runCatching { browser.openUri("https://jkr-calling.vercel.app/app/integrations") }
                    .onFailure { m.message = "No browser available." }
            }
            entries.forEach {
                Tile(it.str("label"), it.str("status") + " · " + it.str("description",it.str("type")), Icons.Rounded.Hub)
            }
            Heading("Webhooks")
            if (d.list("hooks").isEmpty()) Note("No visible webhooks.")
            d.list("hooks").forEach {
                Tile(android.net.Uri.parse(it.str("url")).host ?: "Endpoint",
                    if (it.optBoolean("is_active")) "Active" else "Inactive", Icons.Rounded.Link)
            }
        }
        Page.Team -> {
            entries.forEach {
                Tile(it.str("full_name",it.str("email")),formatRoleKey(it.str("role_key")) + " · " + it.str("status"),Icons.Rounded.Person)
            }
            if (m.activeRoleKey in setOf("workspace_owner","workspace_admin")) {
                Heading("Invite a teammate")
                val email = field("Work email",type=KeyboardType.Email)
                val role = select("Permissions", labels("viewer","campaign_manager"),"viewer")
                Confirm("Send invitation","Invite $email as " + formatRoleKey(role) + "?",
                    !m.busy && android.util.Patterns.EMAIL_ADDRESS.matcher(email).matches()) {
                    m.save("/workspaces/" + m.workspace + "/members",json("email" to email,"role_key" to role),Page.Team)
                }
            }
        }
        Page.Compliance -> {
            Tile(d.str("suppressed_contacts") + " suppressed", d.str("total_contacts") + " contacts",Icons.Rounded.Shield)
            Note("Calling hours " + d.str("calling_window_start") + " – " + d.str("calling_window_end") + " · " + d.str("timezone"))
            Action("Manage contact consent") { m.go(Page.Contacts) }
            d.list("blocks").forEach { Note(it.str("phone_masked") + " · " + it.str("reason").replace('_',' ')) }
            Heading("Recent audit events")
            if (d.list("audit").isEmpty()) Note("No events to display.")
            d.list("audit").forEach { Note(it.str("action") + " · " + displayDate(it.str("created_at"))) }
        }
        Page.Widget -> {
            val agents = entries.filter { it.str("published_version_id").isNotBlank() }.choices("name")
            if (agents.isEmpty()) {
                Note("Publish an agent to create a website widget.")
                Action("Open agents") { m.go(Page.Agents) }
                return
            }
            val id = select("Agent",agents,agents.keys.first())
            val side = select("Position",mapOf("bottom-right" to "Bottom right","bottom-left" to "Bottom left"),"bottom-right")
            val lang = select("Language",languageOptions,"en-IN")
            val clipboard = LocalClipboardManager.current
            Note("Paste this snippet before the closing body tag of your site. Only install on a domain you control.")
            Action("Copy embed code") {
                val script = """<script src="https://jkr-calling.vercel.app/jkr-widget.js" data-agent-id="$id" data-position="$side" data-language="$lang" data-api-base="${BuildConfig.API_ORIGIN}" async></script>"""
                clipboard.setText(AnnotatedString(script))
                m.message = "Widget code copied."
            }
        }
        Page.Settings -> {
            val name = field("Business name",d.str("name"),limit=200)
            val zone = field("Time zone",d.str("timezone"))
            val lang = select("Default language",languageOptions,d.str("default_language"))
            Heading("Calling hours")
            val start = field("Open (HH:mm)", d.str("calling_window_start").take(5))
            val end = field("Close (HH:mm)", d.str("calling_window_end").take(5))
            Heading("Data retention")
            Note("Days to keep each type of record, from 1 to 3650. Shorter periods can affect existing data.")
            val audio = field("Recording days",d.str("recording_retention_days"),KeyboardType.Number).toIntOrNull() ?: 0
            val text = field("Transcript days",d.str("transcript_retention_days"),KeyboardType.Number).toIntOrNull() ?: 0
            val valid = runCatching {
                ZoneId.of(zone)
                java.time.LocalTime.parse(start) < java.time.LocalTime.parse(end)
            }.getOrDefault(false) && name.isNotBlank() && audio in 1..3650 && text in 1..3650
            if (!valid) Note("Check the name, time zone, hours and retention limits.")
            Confirm("Save settings","Apply these changes to the entire workspace?",valid && !m.busy) {
                m.save("/workspaces/" + m.workspace, json("name" to name,"timezone" to zone,"default_language" to lang,
                    "calling_window_start" to start, "calling_window_end" to end, "recording_retention_days" to audio,
                    "transcript_retention_days" to text),Page.Settings,"PATCH")
            }
        }
        else -> Unit
    }
}
