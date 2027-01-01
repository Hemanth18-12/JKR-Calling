package ai.jkr.calling

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import org.json.JSONArray
import org.json.JSONObject

@Composable
fun FeatureLinks(m: Workspace) {
    Heading("Manage")
    val entries = listOf(
        Triple(Page.LiveCalls, "Calls in progress", Icons.Rounded.PhoneInTalk),
        Triple(Page.Campaigns, "Audiences, schedules and dry runs", Icons.Rounded.Campaign),
        Triple(Page.Knowledge, "Sources and document approvals", Icons.Rounded.LibraryBooks),
        Triple(Page.Analytics, "Outcomes and conversation quality", Icons.Rounded.Insights),
        Triple(Page.Usage, "Calling time and campaign budgets", Icons.Rounded.Timer),
        Triple(Page.Integrations, "Connected services and webhooks", Icons.Rounded.Hub),
        Triple(Page.Widget, "Install an agent on your site", Icons.Rounded.Code),
        Triple(Page.Team, "Members and invitations", Icons.Rounded.Groups),
        Triple(Page.Compliance, "Suppressions and audit history", Icons.Rounded.Shield),
        Triple(Page.Settings, "Calling hours, language and retention", Icons.Rounded.Settings)
    )
    entries.forEach { (page, summary, icon) ->
        Tile(page.title, summary, icon) { m.go(page) }
    }
}

internal suspend fun Workspace.loadFeature(target: Page, item: JSONObject): JSONObject {
    val id = item.str("id")
    val source = when (target) {
        Page.Analytics -> "/analytics/overview"
        Page.Usage -> "/billing/usage"
        Page.Campaigns -> "/campaigns"
        Page.Campaign -> "/campaigns/$id"
        Page.Widget, Page.NewCampaign -> "/agents"
        Page.Integrations -> "/integrations"
        Page.Team -> "/workspaces/$workspace/members"
        Page.Compliance -> "/compliance/overview"
        Page.Settings -> "/workspaces/$workspace"
        Page.Contact -> "/contacts/$id"
        Page.Knowledge -> "/knowledge/collections"
        Page.Documents -> "/knowledge/documents"
        Page.Document -> "/knowledge/documents/$id"
        Page.LiveCalls -> "/calls?status=in_progress"
        else -> error("Unknown feature")
    }
    val related = when (target) {
        Page.Analytics -> mapOf("calls" to "/analytics/calls", "quality" to "/analytics/conversation-quality",
            "providers" to "/analytics/providers")
        Page.Campaign -> mapOf("members" to "$source/contacts", "contacts" to "/contacts")
        Page.Contact -> mapOf("profile" to "$source/profile", "consent" to "$source/consent", "agents" to "/agents")
        Page.Integrations -> mapOf("hooks" to "/integrations/webhooks")
        Page.Compliance -> mapOf("audit" to "/compliance/audit-log?limit=30", "blocks" to "/contacts/suppression/list")
        Page.Document, Page.Documents -> mapOf("agents" to "/agents")
        else -> emptyMap()
    }
    return coroutineScope {
        val requests = related.mapValues { (_, path) ->
            async {
                try { get(path) } catch (e: ApiError) {
                    if (e.status != 403) throw e
                    json("restricted" to true)
                }
            }
        }
        val result = get(source)
        requests.forEach { (key, request) -> result.put(key, request.await()) }
        result
    }
}

internal fun JSONObject.group(key: String) = optJSONObject(key) ?: JSONObject()
internal fun JSONObject.list(key: String) = group(key).rows("items")
internal fun List<JSONObject>.choices(label: String) = associate { it.str("id") to it.str(label) }
internal fun labels(vararg values: String) = values.associateWith { it.replace('_',' ').replaceFirstChar(Char::uppercase) }

@Composable
fun Features(m: Workspace) {
    val d = m.data
    if (d.length() == 0) {
        if (!m.busy) Action("Try again") { m.refresh() }
        return
    }
    if (d.keys().asSequence().any { d.optJSONObject(it)?.optBoolean("restricted") == true })
        Note("Some sections are hidden by your workspace permissions.")
    when (m.page) {
        Page.Analytics -> {
            Tile(d.str("total_calls") + " calls", d.str("connected_calls") + " connected · " +
                d.str("appointments_booked") + " appointments", Icons.Rounded.Insights)
            val calls = d.group("calls")
            if (calls.length() > 0 && !calls.optBoolean("restricted")) {
                Note(calls.str("real_call_count") + " real · " + calls.str("mock_call_count") + " simulations")
                Heading("Outcomes")
                if (calls.rows("outcome_breakdown").isEmpty()) Note("No recorded outcomes yet.")
                calls.rows("outcome_breakdown").forEach { SummaryRow(it.str("key").replace('_',' '), it.str("count")) }
                calls.rows("funnel").forEach { SummaryRow(it.str("stage").replace('_',' '), it.str("count")) }
            }
            val q = d.group("quality")
            if (q.optInt("calls_evaluated") > 0) {
                Heading("Conversation quality")
                SummaryRow("Evaluated", q.str("calls_evaluated"))
                SummaryRow("Overall score", q.str("avg_overall_score","—"))
                SummaryRow("Grounding", q.str("avg_knowledge_grounding_score","—"))
            }
            d.group("providers").rows("account_health").forEach {
                Tile(it.str("display_name"), it.str("kind") + " · " + it.str("status"), Icons.Rounded.Cloud)
            }
            Action("Review calls") { m.go(Page.Calls) }
        }
        Page.Usage -> {
            Tile(seconds(d.optInt("total_call_seconds")), d.str("total_calls") + " calls", Icons.Rounded.Timer)
            d.rows("usage_by_type").forEach {
                SummaryRow(it.str("event_type").replace('_',' '), it.str("total_quantity") + " " + it.str("unit"))
            }
            d.rows("campaign_budgets").forEach {
                Tile(it.str("campaign_name"), "Spent ₹" + it.optLong("spent_today_paise") / 100.0 +
                    " of ₹" + it.optLong("daily_budget_paise") / 100.0 + " today", Icons.Rounded.Campaign)
            }
            if (m.canViewBilling) Action("Open wallet") { m.go(Page.Wallet) }
        }
        Page.LiveCalls -> {
            val calls = d.rows("items").filter { it.str("status") == "in_progress" }
            if (calls.isEmpty()) Note("No calls in progress. Refresh to check again.")
            calls.forEach { c ->
                Tile(c.str("contact_name","Caller"), (if (c.optBoolean("is_mock")) "Simulation" else "Phone") +
                    " · " + displayDate(c.str("started_at")), Icons.Rounded.Call) {
                    m.go(Page.Detail, json("call_id" to c.str("call_id", c.str("id"))))
                }
            }
        }
        Page.Contact -> ContactView(m)
        Page.Campaigns, Page.NewCampaign, Page.Campaign -> CampaignView(m)
        Page.Knowledge, Page.Documents, Page.Document -> LibraryView(m)
        else -> AdminView(m)
    }
}

@Composable
private fun ContactView(m: Workspace) {
    val d = m.data
    val id = d.str("id")
    val profile = d.group("profile")
    Tile(d.str("full_name"), d.str("phone_masked") + " · " + d.str("consent_status"), Icons.Rounded.Person)
    if (profile.optBoolean("can_edit")) {
        val notes = field("Private notes", profile.str("notes"), multiline = true, limit = 1000)
        val interests = field("Interests", profile.str("interests"))
        val stage = select("Lead stage", mapOf("" to "Unassigned") + labels("new","interested","warm","hot",
            "appointment_requested","appointment_confirmed","callback_requested","converted","not_interested"), d.str("conversion_status"))
        val language = select("Preferred language", mapOf("" to "No preference") + languageOptions, d.str("preferred_language"))
        val agent = select("Assigned agent", mapOf("" to "Unassigned") + d.list("agents").choices("name"),profile.str("assigned_agent_id"))
        Action("Save profile", !m.busy) {
            val body = json("notes" to notes, "interests" to interests)
            mapOf("conversion_status" to stage, "preferred_language" to language, "assigned_agent_id" to agent)
                .forEach { (key, value) -> body.put(key, if (value.isBlank()) JSONObject.NULL else value) }
            m.save("/contacts/$id/profile",body,Page.Contact,"PATCH",m.selected)
        }
    }
    Heading("Permissions")
    d.list("consent").forEach {
        val end = it.str("revoked_at").ifBlank { it.str("expires_at") }
        Note(it.str("purpose") + " · " + it.str("source") + " · " + displayDate(it.str("granted_at")) +
            if (end.isBlank()) "" else " · Ends " + displayDate(end))
    }
    if (d.optBoolean("is_suppressed")) Note("Suppressed. Contact is blocked.") else {
        val purpose = select("Permission for", labels("appointment_reminder","transactional","service","marketing"),"appointment_reminder")
        val source = select("Evidence",labels("whatsapp_opt_in","signed_form","verbal_recorded","checkbox"),"whatsapp_opt_in")
        val proof = field("Evidence URL (optional)",type = KeyboardType.Uri)
        Confirm("Record consent","I have explicit permission for $purpose via $source from " + d.str("phone_masked") +
            ". This may release pending appointment messages.",!m.busy && (proof.isBlank() || proof.startsWith("https://"))) {
            val body = json("purpose" to purpose, "source" to source)
            if (proof.isNotBlank()) body.put("evidence_url",proof)
            m.save("/contacts/$id/consent", body, Page.Contact, item=m.selected)
        }
        val phone = d.str("phone_e164")
        if (phone.isNotBlank()) Confirm("Block contact","Record the customer's opt-out and suppress this number?",!m.busy) {
            m.save("/contacts/suppression",json("phone" to phone,"reason" to "customer_opt_out"),Page.Contact,item=m.selected)
        }
    }
    Heading("Activity")
    if (profile.rows("history").isEmpty()) Note("No visible activity.")
    profile.rows("history").forEach { Note(it.str("kind") + " · " + it.str("status") + " · " + displayDate(it.str("created_at"))) }
}

internal val languageOptions = mapOf("en-IN" to "English", "te-IN" to "తెలుగు", "hi-IN" to "हिन्दी",
    "te-en-IN" to "Telugu + English", "hi-en-IN" to "Hindi + English")

@Composable
private fun CampaignView(m: Workspace) {
    val d = m.data
    val id = d.str("id")
    Note("Campaigns run as simulations. Live dispatch requires supported billing and recipient consent.")
    when (m.page) {
        Page.Campaigns -> {
            Action("New campaign") { m.go(Page.NewCampaign) }
            if (d.rows("items").isEmpty()) Note("Create a campaign to evaluate an audience.")
            d.rows("items").forEach { c ->
                Tile(c.str("name"), c.str("objective").replace('_',' ') + " · " + c.str("status"), Icons.Rounded.Campaign) {
                    m.go(Page.Campaign,c)
                }
            }
        }
        Page.NewCampaign -> {
            val agents = d.rows("items").filter { it.str("published_version_id").isNotBlank() }.choices("name")
            if (agents.isEmpty()) {
                Note("Publish an agent first.")
                Action("Open agents") { m.go(Page.Agents) }
                return
            }
            val name = field("Campaign name",limit=150)
            val agent = select("Published agent",agents,agents.keys.first())
            val objective = select("Objective",labels("book_appointment","qualify_lead","collect_feedback","renewal_reminder","custom"),"book_appointment")
            val limit = field("Daily call limit", "100",KeyboardType.Number).toIntOrNull() ?: 0
            val attempts = field("Attempts per contact", "1",KeyboardType.Number).toIntOrNull() ?: 0
            Action("Create draft",name.isNotBlank() && limit in 1..10000 && attempts in 1..10 && !m.busy) {
                m.save("/campaigns",json("name" to name, "agent_id" to agent, "objective" to objective,
                    "daily_call_limit" to limit, "max_attempts" to attempts), Page.Campaigns)
            }
        }
        else -> {
            val path = "/campaigns/$id"
            Heading(d.str("name"))
            Note(d.str("status") + " · " + d.str("mode"))
            val members = d.list("members")
            val existing = members.map { it.str("contact_id") }.toSet()
            val choices = d.list("contacts").filterNot { it.optBoolean("is_suppressed") || it.str("id") in existing }
                .associate { it.str("id") to (it.str("full_name") + " · " + it.str("phone_masked")) }
            if (d.str("status") in setOf("draft","paused")) {
                val schedule = d.group("schedule")
                val start = field("Start (HH:mm)", schedule.str("calling_window_start","09:00").take(5))
                val end = field("End (HH:mm)", schedule.str("calling_window_end","18:00").take(5))
                Note(schedule.str("timezone","Workspace timezone"))
                val time = Regex("([01][0-9]|2[0-3]):[0-5][0-9]")
                Action("Save calling hours", !m.busy && start.matches(time) && end.matches(time) && start < end) {
                    m.save("$path/schedule",json("calling_window_start" to start,"calling_window_end" to end),Page.Campaign,"PATCH",m.selected)
                }
                if (choices.isNotEmpty()) {
                    val contact = select("Audience",choices,choices.keys.first())
                    Action("Add selected contact", !m.busy) {
                        m.save("$path/contacts",json("contact_ids" to JSONArray().put(contact)),Page.Campaign,item=m.selected)
                    }
                }
                var summary by remember { mutableStateOf<JSONObject?>(null) }
                Action("Check eligibility", !m.busy && members.isNotEmpty()) {
                    m.run { summary = m.api.request("$path/dry-run","POST",JSONObject(),m.workspace) }
                }
                summary?.let { result ->
                    Note(result.str("would_dispatch") + " eligible · " + result.str("blocked") + " blocked")
                    result.rows("results").filterNot { it.optBoolean("would_dispatch") }.forEach { Note(it.str("contact_name") + " · Blocked") }
                    if (d.str("mode") == "dry_run") Confirm("Launch simulation","Start a simulated campaign with eligible contacts?",
                        !m.busy && result.optInt("would_dispatch") > 0) {
                        m.save("$path/launch",JSONObject(),Page.Campaign,item=m.selected)
                    }
                }
            }
            if (d.str("status") == "running") Confirm("Pause campaign","Pause dispatch?",!m.busy) {
                m.save("$path/pause",JSONObject(),Page.Campaign,item=m.selected)
            }
            if (d.str("status") in setOf("draft","paused","running"))
                Confirm("Cancel campaign","Stop this campaign permanently?",!m.busy) {
                    m.save("$path/cancel",JSONObject(),Page.Campaign,item=m.selected)
                }
            Heading("Audience (" + members.size + ")")
            members.forEach { Note(it.str("contact_name") + " · " + it.str("phone_masked") + " · " + it.str("status")) }
        }
    }
}
