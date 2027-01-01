package ai.jkr.calling

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import org.json.JSONArray
import org.json.JSONObject
import java.util.Locale

@Composable
internal fun agentToggle(label: String, initial: Boolean): Boolean {
    var checked by remember(initial) { mutableStateOf(initial) }
    Row(
        Modifier.fillMaxWidth().heightIn(min = 48.dp).toggleable(checked, role = Role.Switch) { checked = it },
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Text(label, Modifier.weight(1f))
        Switch(checked, onCheckedChange = null)
    }
    return checked
}

private fun JSONObject.textList(key: String): List<String> {
    val values = optJSONArray(key) ?: return emptyList()
    return List(values.length()) { values.optString(it) }
}

private fun Workspace.versionPath() = "/agents/" + selected.getString("id") + "/versions/" + selected.getString("draft")

private val windowFormat = Regex("""(?:[01][0-9]|2[0-3]):[0-5][0-9]-(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)""")

internal fun validAnsweringHours(windows: List<String>): Boolean {
    if (windows.size > 4) return false
    var last = ""
    for (window in windows.sorted()) {
        if (!windowFormat.matches(window) || window.take(5) >= window.takeLast(5) || window.take(5) < last) return false
        last = window.takeLast(5)
    }
    return true
}

@Composable
internal fun IncomingSettings(m: Workspace) {
    val data = m.data
    Heading(m.selected.str("name", "Incoming calls"))
    val problems = data.textList("problems")
    if (problems.isNotEmpty()) {
        Text("Before going live", color = Gold)
        problems.forEach { Note(it) }
    }
    val enabled = agentToggle("Answer incoming calls", data.optBoolean("enabled"))
    val mode = select("Routing", mapOf("shared" to "Shared receptionist", "dedicated" to "Dedicated number"), data.str("mode"))
    Note(if (mode == "shared") "Callers can find this business by its public name or aliases."
         else "Your operator must also connect a dedicated number to this agent.")
    val name = field("Public business name", data.str("name"), limit = 100).trim()
    val aliases = field("Aliases, one per line", data.textList("aliases").joinToString("\n"),
        multiline = true, limit = 1010).lines().map { it.trim() }.filter { it.isNotEmpty() }
    val names = listOf(name) + aliases
    val validNames = aliases.size <= 10 && names.all { it.length in 2..100 } &&
        names.map { it.lowercase() }.distinct().size == names.size
    if (!validNames) Note("Use a public name and up to ten distinct aliases, 2–100 characters each.")
    Heading("Answering hours")
    Note(data.str("timezone", "Workspace time") + " · Enter 09:00-18:00 or separate up to four windows with commas. Leave closed days blank.")
    val saved = data.optJSONObject("hours") ?: JSONObject()
    val hours = JSONObject()
    var valid = true
    listOf("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday").forEachIndexed { index, label ->
        val day = index.toString()
        val value = field(label, saved.textList(day).joinToString(", "), limit = 64)
        val windows = value.split(',').map { it.trim() }.filter { it.isNotEmpty() }
        if (windows.isNotEmpty()) hours.put(day, JSONArray(windows.sorted()))
        if (!validAnsweringHours(windows)) {
            Note("Check $label. Use separate, non-overlapping windows and split overnight hours across days.")
            valid = false
        }
    }
    if (enabled && hours.length() == 0) {
        Note("Add opening hours for at least one day.")
        valid = false
    }
    val outside = select("Outside hours", mapOf("reject" to "Reject the call", "message" to "Play closed message"),
        data.str("outside_hours", "reject"))
    val callbacks = agentToggle("Allow callback requests", data.optBoolean("callback_allowed"))
    val max = field("Maximum call seconds", data.str("max_seconds","120"), KeyboardType.Number, limit = 4).toIntOrNull() ?: 0
    if (max !in 30..3600) Note("Choose a limit from 30 to 3,600 seconds.")
    Confirm("Save incoming settings", if (enabled) "Enable answering for $name during the selected hours? Live calls can use wallet credits."
        else "Keep incoming calls disabled for $name?", !m.busy && valid && validNames && max in 30..3600) {
        val body = json("enabled" to enabled, "mode" to mode, "name" to name, "aliases" to JSONArray(aliases),
            "hours" to hours, "outside_hours" to outside, "callback_allowed" to callbacks, "max_seconds" to max)
        m.save("/live-call/incoming/" + m.selected.getString("id"), body, Page.Incoming, "PUT", m.selected)
    }
}

@Composable
private fun voiceLevel(label: String, initial: Double, range: ClosedFloatingPointRange<Float>): Double {
    var level by remember(initial) { mutableFloatStateOf(initial.toFloat().coerceIn(range)) }
    Text(label + "   " + String.format(Locale.ROOT, "%.2f", level))
    Slider(value = level, onValueChange = { level = it }, valueRange = range)
    return kotlin.math.round(level.toDouble() * 100) / 100
}

@Composable
internal fun VoiceSettings(m: Workspace) {
    val version = m.data
    val voice = version.optJSONObject("voice_persona")
    val path = m.versionPath()
    Heading("Voice preferences")
    Note("Draft " + version.str("version_number") + " · " + (voice?.str("provider") ?: "No voice profile") +
        ". Live playback depends on your configured provider.")
    if (voice != null) {
        val voiceId = field("Voice ID", voice.str("voice_id"), KeyboardType.Uri, limit = 150).trim()
        val gender = select("Voice presentation", mapOf("female" to "Female", "male" to "Male", "neutral" to "Neutral"),
            voice.str("gender_presentation"))
        val speed = voiceLevel("Speaking speed", voice.optDouble("speaking_speed", 1.0), 0.5f..2f)
        val stable = voiceLevel("Stability", voice.optDouble("stability", 0.6), 0f..1f)
        val expressive = voiceLevel("Expressiveness", voice.optDouble("expressiveness", 0.6), 0f..1f)
        Action("Save voice", !m.busy && voiceId.isNotEmpty()) {
            m.save("$path/voice", json("voice_id" to voiceId, "gender_presentation" to gender, "speaking_speed" to speed,
                "stability" to stable, "expressiveness" to expressive), Page.Agent, "PATCH", m.selected)
        }
    }
    HorizontalDivider()
    Heading("Pronunciation")
    version.rows("pronunciation_entries").forEach { row ->
        key(row.str("id")) {
            Tile(row.str("term"), row.str("pronunciation") + " · " + row.str("language"), Icons.Rounded.RecordVoiceOver)
            Confirm("Remove pronunciation", "Remove the entry for " + row.str("term") + "?", !m.busy) {
                m.save("$path/pronunciation/" + row.getString("id"), JSONObject(), Page.Voice, "DELETE", m.selected)
            }
        }
    }
    val term = field("Word or name", limit = 200).trim()
    val sound = field("Pronunciation", limit = 200).trim()
    val language = select("Language", languages, voice?.str("language","en-IN") ?: "en-IN")
    Note("Save any voice changes first. Adding or removing words reloads this draft.")
    Action("Add pronunciation", !m.busy && term.isNotBlank() && sound.isNotBlank()) {
        m.save("$path/pronunciation", json("term" to term, "pronunciation" to sound, "language" to language),
            Page.Voice, item = m.selected)
    }
}

@Composable
internal fun Persona(m: Workspace) {
    val v = m.data
    val path = m.versionPath()
    val section = select("Edit", mapOf("style" to "Style and greeting", "policy" to "Conversation rules"), "style")
    if (section == "style") {
        val escalation = v.optJSONObject("escalation_policy") ?: JSONObject()
        val dynamic = agentToggle("Personalize the greeting",
            escalation.optBoolean("dynamic_greeting", v.str("greeting_text").contains("[dynamic]", true)))
        val formal = select("Formality", mapOf("warm" to "Warm", "balanced" to "Balanced", "formal" to "Formal"), v.str("formality"))
        val energy = select("Energy", mapOf("low" to "Low", "medium" to "Medium", "high" to "High"), v.str("energy"))
        val length = select("Reply length", mapOf("short" to "Short", "medium" to "Medium", "long" to "Long"), v.str("response_length"))
        val switching = select("Language mixing", mapOf("adaptive" to "Adaptive", "minimal" to "Minimal", "heavy" to "Frequent"),
            v.str("code_switching_behavior"))
        val honorifics = agentToggle("Use honorifics", v.optBoolean("use_honorifics"))
        val phrases = field("Restricted phrases, one per line", v.textList("restricted_phrases").joinToString("\n"),
            multiline = true, limit = 4000).lines().map { it.trim() }.filter { it.isNotEmpty() }
        Action("Save style", !m.busy) {
            m.save(path, json("formality" to formal, "energy" to energy, "response_length" to length,
                "code_switching_behavior" to switching, "use_honorifics" to honorifics,
                "restricted_phrases" to JSONArray(phrases),
                "escalation_policy" to JSONObject(escalation.toString()).put("dynamic_greeting", dynamic)),
                Page.Agent, "PATCH", m.selected)
        }
    } else {
        val policy = v.optJSONObject("conversation_policy")
        if (policy == null) { Note("No conversation policy on this version."); return }
        val interruptions = agentToggle("Allow interruptions", policy.optBoolean("interruption_enabled"))
        val transfer = agentToggle("Allow staff handoff", policy.optBoolean("human_transfer_enabled"))
        val callback = agentToggle("Allow call later requests", policy.optBoolean("call_later_enabled"))
        val sentences = field("Maximum sentences per reply", policy.str("max_response_sentences"), KeyboardType.Number,
            limit = 2).toIntOrNull() ?: 0
        if (sentences !in 1..10) Note("Choose from 1 to 10 sentences.")
        Action("Save rules", !m.busy && sentences in 1..10) {
            m.save("$path/policy", json("interruption_enabled" to interruptions, "human_transfer_enabled" to transfer,
                "call_later_enabled" to callback, "max_response_sentences" to sentences), Page.Agent, "PATCH", m.selected)
        }
    }
}

@Composable
internal fun AgentTools(m: Workspace) {
    val version = m.selected.str("draft")
    val definitions = m.data.rows("definitions").associateBy { it.str("id") }
    val tools = m.data.rows("items")
    Note("Draft tools also require workspace permission. Actions marked live can change customer records or send messages.")
    if (tools.isEmpty()) Note("No tools configured in this workspace.")
    tools.forEach { tool ->
        val id = tool.str("tool_definition_id")
        val enabled = tool.optBoolean("enabled")
        val definition = definitions[id]
        val allowed = definition?.optBoolean("is_enabled") == true
        val label = tool.str("name").replace('_', ' ')
        key(id) {
            Heading(label.replaceFirstChar { it.uppercase() })
            Note(tool.str("description"))
            Text((if (allowed) "Workspace enabled" else "Workspace disabled") +
                if (definition?.optBoolean("has_real_side_effect") == true) " · Live" else " · Simulated")
            Confirm(if (enabled) "Disable on draft" else "Enable on draft", "Change $label on this version only?",
                !m.busy && (enabled || allowed)) {
                m.save("/tools/agent-versions/$version/$id", json("enabled" to !enabled), Page.AgentTools, "PATCH", m.selected)
            }
            if (definition != null) {
                Confirm(if (allowed) "Disable in workspace" else "Enable in workspace",
                    "Change $label across this workspace? This can affect published agents.", !m.busy) {
                    m.save("/tools/$id", json("is_enabled" to !allowed), Page.AgentTools, "PATCH", m.selected)
                }
            }
            HorizontalDivider()
        }
    }
}

@Composable
internal fun AgentKnowledge(m: Workspace) {
    val id = m.selected.str("id")
    val docs = m.data.rows("items")
    Heading(m.selected.str("name", "Agent documents"))
    Note("Only approved content can be used in calls. Workspace documents are shared with all agents.")
    Action("Open knowledge library") { m.go(Page.Knowledge) }
    if (docs.isEmpty()) Note("No documents yet. Add a document to your knowledge library.")
    docs.forEach { doc ->
        val assigned = doc.textList("agent_ids")
        val shared = doc.str("scope") == "workspace"
        val linked = id in assigned
        key(doc.str("id")) {
            Tile(doc.str("title"), doc.str("approval_state") + " · " + when {
                shared -> "All agents"
                linked -> "Linked"
                else -> "Not linked"
            }, Icons.Rounded.Description) { m.go(Page.Document, doc) }
            if (!shared) {
                if (linked && assigned.size == 1) Note("Choose another agent in the library before unlinking the last one.")
                else Confirm(if (linked) "Unlink document" else "Link document",
                    "Change this agent’s access to " + doc.str("title") + "?", !m.busy) {
                    val ids = if (linked) assigned - id else assigned + id
                    m.save("/knowledge/documents/" + doc.getString("id") + "/agents",
                        json("scope" to "agent", "agent_ids" to JSONArray(ids)), Page.AgentKnowledge, "PUT", m.selected)
                }
            }
        }
    }
}
