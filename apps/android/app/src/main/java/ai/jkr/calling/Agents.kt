package ai.jkr.calling

import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.text.input.KeyboardType
import org.json.JSONObject
import org.json.JSONArray

internal val languages = linkedMapOf("te-en-IN" to "Telugu + English","hi-en-IN" to "Hindi + English",
    "en-IN" to "English","te-IN" to "Telugu","hi-IN" to "Hindi")

private val templates = linkedMapOf(
    "warm_receptionist" to "Customer support",
    "appointment_coordinator" to "Appointment coordinator",
    "sales_qualifier" to "Sales qualification",
    "feedback_collector" to "Feedback and follow-up",
    "retention_specialist" to "Payment and collections"
)

@Composable
fun Agents(m: Workspace) {
    val data = m.data
    when (m.page) {
        Page.Create -> {
            val name = field("Agent name",limit = 150)
            val business = field("Business name",m.name,limit = 200)
            val language = select("Speaking language", languages,"te-en-IN")
            val template = select("Conversation style", templates, "warm_receptionist")
            val description = field("What should this agent do?",multiline = true)
            Action("Create draft",!m.busy && name.isNotBlank() && business.isNotBlank()) {
                m.save("/agents",json("name" to name.trim(),"business_identity" to business.trim(),
                    "primary_language" to language, "persona_template" to template,"description" to description.trim()),Page.Agent)
            }
        }
        Page.Incoming -> if (data.has("enabled")) IncomingSettings(m)
        Page.AgentKnowledge -> if (data.has("items")) AgentKnowledge(m)
        Page.AgentTools -> if (data.has("items")) AgentTools(m)
        Page.Business, Page.Persona, Page.Voice -> if (data.has("id")) {
            when {
                data.str("status") != "draft" -> Note("This version is read-only. Copy it to a draft before editing.")
                m.page == Page.Business -> Business(m)
                m.page == Page.Voice -> VoiceSettings(m)
                else -> Persona(m)
            }
        }
        Page.Agent -> if (data.has("id")) {
            Heading(data.str("name"))
            Note(data.str("business_identity") + "  ·  " + languages[data.str("primary_language")])
            if (data.str("published_version_id").isNotBlank()) {
                Action("Open Test Lab") { m.go(Page.Lab,data) }
            } else Note("Publish a version before placing a test call.")
            Tile("Incoming calls", "Shared reception, dedicated routing and hours", Icons.Rounded.CallReceived) {
                m.go(Page.Incoming, data)
            }
            Tile("Knowledge", "Manage the documents this agent can use", Icons.Rounded.MenuBook) {
                m.go(Page.AgentKnowledge, data)
            }
            var edit by remember { mutableStateOf(false) }
            TextButton(onClick = { edit = !edit }) { Text(if (edit) "Close editor" else "Edit agent details") }
            if (edit) {
                val name = field("Agent name", data.str("name"), limit = 150).trim()
                val business = field("Business name", data.str("business_identity"), limit = 200).trim()
                val language = select("Speaking language", languages, data.str("primary_language"))
                val description = field("Description", data.str("description"), multiline = true)
                val style = select("Conversation style", templates, data.str("persona_template","warm_receptionist"))
                val regenerate = agentToggle("Regenerate the greeting and persona", false)
                Confirm("Save agent details", if (regenerate) "Rewrite your draft persona and greeting using this style?"
                    else "Apply these changes to the agent?", !m.busy && name.isNotEmpty() && business.isNotEmpty()) {
                    m.save("/agents/" + data.getString("id"), json("name" to name, "business_identity" to business,
                        "primary_language" to language, "description" to description, "persona_template" to style,
                        "regenerate_persona_flag" to regenerate), Page.Agent, "PATCH", data)
                }
            }
            Heading("Versions")
            val id = data.getString("id")
            data.rows("versions").sortedByDescending { it.optInt("version_number") }.forEach { version ->
                val v = version.str("id")
                val draft = version.str("status") == "draft"
                val title = "Version " + version.str("version_number") + "  ·  " + version.str("status")
                Tile(title,version.str("greeting_text"),Icons.Rounded.RecordVoiceOver)
                if (draft) {
                    val item = json("id" to id, "draft" to v)
                    listOf(
                        Triple(Page.Business, "Business and greeting", Icons.Rounded.Business),
                        Triple(Page.Persona, "Conversation style", Icons.Rounded.Chat),
                        Triple(Page.Voice, "Voice and pronunciation", Icons.Rounded.GraphicEq),
                        Triple(Page.AgentTools, "Agent tools", Icons.Rounded.Build)
                    ).forEach { (page, label, icon) ->
                        Tile(label, "", icon) { m.go(page, item) }
                    }
                    Confirm("Publish version " + version.str("version_number"),
                        "New calls will use this version.",!m.busy) {
                        m.save("/agents/$id/versions/$v/publish",JSONObject(),Page.Agent,item = data)
                    }
                } else {
                    TextButton(onClick = { m.draft(v) }) { Text("Copy into a new draft") }
                }
            }
        }
        else -> {
            val agents = data.rows("items")
            Action("Create agent") { m.go(Page.Create) }
            if (agents.isEmpty() && data.has("items")) Note("No agents yet. Create your first voice agent above.")
            agents.forEach { a -> Tile(a.str("name"), a.str("business_identity") + "  ·  " +
                    a.str("status"), Icons.Rounded.GraphicEq) { m.go(Page.Agent,a) } }
        }
    }
}

@Composable
fun Business(m: Workspace) {
    val v = m.data
    val policy = v.optJSONObject("escalation_policy") ?: JSONObject()
    val profile = remember(v) { policy.optJSONObject("business_profile") ?: JSONObject() }
    val greeting = field("Opening line",v.str("greeting_text"),multiline = true)
    val disclosure = field("AI disclosure",v.str("ai_disclosure_text"),multiline = true)
    val closing = field("Closing line",v.str("closing_text"),multiline = true)
    val objective = select("Goal",mapOf("book_appointment" to "Book appointments",
        "qualify_and_route" to "Answer enquiries","qualify_lead" to "Introduce products",
        "renewal_reminder" to "Renewals","collect_feedback" to "Collect feedback"),
        v.str("primary_objective","qualify_and_route"))
    val category = field("Category",profile.str("category","Other"),limit = 120)
    val type = select("Business type",mapOf("physical" to "Store","clinic" to "Clinic",
        "online" to "Online only","home" to "Home services","multiple" to "Multiple branches",
        "hybrid" to "Hybrid","custom" to "Other"),profile.str("business_type","physical"))
    val zone = field("Time zone",profile.str("timezone",java.time.ZoneId.systemDefault().id))
    val description = field("Business overview", profile.str("description"), multiline = true)
    val channels = field("Contact channels", profile.str("channels"), limit = 120)
    val email = field("Public email", profile.str("email"), KeyboardType.Email, limit = 120)
    val website = field("Website (https://)", profile.str("website"), KeyboardType.Uri)
    val services = field("Services and products",profile.str("services"),multiline = true)
    val prices = field("Prices",profile.str("prices"),multiline = true)
    val hours = field("Business hours",profile.str("hours"))
    val phone = field("Public phone",profile.str("phone"),KeyboardType.Phone)
    val offer = field("Offer",profile.str("offer"))
    val expires = field("Offer ends (YYYY-MM-DD)",profile.str("offer_expires"))
    Heading("Approved facts")
    Note("Use a question or topic and the exact answer your agent should give.")
    val facts = profile.optJSONObject("facts") ?: JSONObject()
    val factKeys = remember(profile) {
        mutableStateListOf<JSONObject>().also { list ->
            facts.keys().forEach { list.add(json("question" to it, "answer" to facts.str(it))) }
        }
    }
    val answers = JSONObject()
    var complete = true
    factKeys.forEach { entry ->
        key(entry) {
            val question = field("Question or topic", entry.str("question"), limit = 120).trim()
            val answer = field("Answer", entry.str("answer"), multiline = true).trim()
            if (question.isEmpty() || answer.isEmpty() || answers.has(question)) complete = false
            answers.put(question, answer)
            TextButton(onClick = { factKeys.remove(entry) }) { Text("Remove fact") }
        }
    }
    if (factKeys.size < 24) OutlinedButton(onClick = { factKeys.add(JSONObject()) }) { Text("Add fact") }
    val branches = remember(profile) { mutableStateListOf<JSONObject>().apply { addAll(profile.rows("branches")) } }
    val edited = JSONArray()
    val names = mutableSetOf<String>()
    if (type != "online" || branches.isNotEmpty()) {
        Heading("Branches")
        Note("Check each address and Google Maps pin before publishing.")
        branches.forEachIndexed { index, branch ->
            key(branch) {
                Heading("Branch " + (index + 1))
                val name = field("Branch name",branch.str("name"),limit = 120).trim()
                val address = field("Address",branch.str("address"),multiline = true).trim()
                val maps = field("Google Maps link",branch.str("maps_url"),KeyboardType.Uri).trim()
                if (name.isBlank() || address.isBlank() || !names.add(name.lowercase())) complete = false
                val updated = JSONObject(branch.toString()).put("name",name).put("address",address).put("maps_url",maps)
                for ((param, label) in listOf("building" to "Building", "street" to "Street", "area" to "Area",
                    "city" to "City", "state" to "State", "postal_code" to "Postal code", "landmark" to "Landmark",
                    "access" to "Access instructions", "phone" to "Branch phone", "hours" to "Branch hours",
                    "services" to "Branch services")) {
                    updated.put(param, field(label, branch.str(param),
                        if (param == "phone") KeyboardType.Phone else KeyboardType.Text,
                        limit = when (param) {
                            "access", "hours", "services" -> 500
                            "phone" -> 24
                            else -> 120
                        }).trim())
                }
                val lat = field("Latitude", branch.str("latitude"), KeyboardType.Text, limit = 24).trim()
                val lon = field("Longitude", branch.str("longitude"), KeyboardType.Text, limit = 24).trim()
                if (lat.isEmpty() && lon.isEmpty()) {
                    updated.remove("latitude")
                    updated.remove("longitude")
                } else {
                    val x = lat.toDoubleOrNull()
                    val y = lon.toDoubleOrNull()
                    if (x == null || y == null || x !in -90.0..90.0 || y !in -180.0..180.0) {
                        Note("Enter both coordinates, or leave them both blank.")
                        complete = false
                    } else updated.put("latitude", x).put("longitude", y)
                }
                edited.put(updated)
                Confirm("Remove branch", "Remove this branch from your draft?", !m.busy) { branches.remove(branch) }
                HorizontalDivider()
            }
        }
        if (type != "online" && branches.size < 20) OutlinedButton(onClick = { branches.add(JSONObject()) }) { Text("Add branch") }
        if (type == "online" && branches.isNotEmpty()) {
            Note("Remove branches or choose a business type with physical locations.")
            complete = false
        }
    }
    val error = when {
        !complete -> "Check facts and branch details. Each entry needs a unique name."
        category.isBlank() -> "Enter your business category."
        runCatching { java.time.ZoneId.of(zone) }.isFailure -> "Enter a valid time zone such as Asia/Kolkata."
        offer.isBlank() != expires.isBlank() -> "Include both an offer and its end date."
        expires.isNotBlank() && runCatching { java.time.LocalDate.parse(expires) }.isFailure -> "Use YYYY-MM-DD for the last valid day."
        else -> ""
    }
    if (error.isNotEmpty()) Note(error)
    Action("Save draft", !m.busy && error.isEmpty()) {
        val updated = JSONObject(profile.toString()).put("category",category).put("business_type",type)
            .put("timezone",zone).put("services",services).put("prices",prices).put("hours",hours)
            .put("description",description).put("email",email).put("channels",channels).put("website",website)
            .put("facts",answers).put("phone",phone).put("offer",offer).put("offer_expires",expires).put("branches",edited)
        val body = json("greeting_text" to greeting,"primary_objective" to objective,
            "ai_disclosure_text" to disclosure,"closing_text" to closing,
            "escalation_policy" to JSONObject(policy.toString()).put("business_profile",updated))
        m.save("/agents/" + m.selected.getString("id") + "/versions/" + v.getString("id"),
            body,Page.Agent,"PATCH",m.selected)
    }
}
