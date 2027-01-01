package ai.jkr.calling

import android.util.Base64
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream

@Composable
internal fun LibraryView(m: Workspace) {
    val d = m.data
    when (m.page) {
        Page.Knowledge -> {
            Action("Manage documents") { m.go(Page.Documents) }
            Heading("Search approved content")
            val query = field("Ask about your business")
            var results by remember { mutableStateOf<JSONObject?>(null) }
            Action("Search",query.isNotBlank() && !m.busy) {
                m.run { results = m.api.request("/knowledge/search","POST",json("query" to query),m.workspace) }
            }
            results?.let {
                if (!it.optBoolean("above_threshold")) Note("No strong match. Review your published information.")
                it.rows("results").forEach { hit -> Tile(hit.str("document_title"), hit.str("text"), Icons.Rounded.Description) }
            }
            Heading("Collections")
            d.rows("items").forEach { collection ->
                Tile(collection.str("name"), collection.str("document_count") + " documents",Icons.Rounded.Folder) {
                    m.go(Page.Documents,collection)
                }
            }
            val name = field("New collection", limit=150)
            Action("Create collection",name.isNotBlank() && !m.busy) {
                m.save("/knowledge/collections",json("name" to name),Page.Knowledge)
            }
        }
        Page.Documents -> {
            val group = m.selected.str("id")
            if (group.isNotEmpty()) Heading(m.selected.str("name"))
            val docs = d.rows("items").filter { group.isEmpty() || it.str("collection_id") == group }
            var adding by remember { mutableStateOf(docs.isEmpty()) }
            if (docs.isEmpty()) Note("No documents here yet. Add a source, process it and review it before publishing.")
            if (adding) {
                DocumentForm(m,group)
                Action("Close form") { adding = false }
            } else Action("Add a source") { adding = true }
            val filter = field("Filter documents")
            docs.filter { it.str("title").contains(filter,true) }.forEach { doc ->
                Tile(doc.str("title"), doc.str("approval_state").replace('_',' ') + " · " + doc.str("scope"),
                    Icons.Rounded.Article) { m.go(Page.Document,doc) }
            }
        }
        else -> {
            val path = "/knowledge/documents/" + d.str("id")
            Heading(d.str("title"))
            Note(d.str("approval_state").replace('_',' ') + " · " + d.str("chunk_count") + " sections")
            Note(d.str("raw_text_preview", "No preview available."))
            if (d.str("approval_state") == "draft") Action("Process document",!m.busy) {
                m.save("$path/process",JSONObject(),Page.Document,item=m.selected)
            }
            if (d.optInt("chunk_count") > 0) {
                var sections by remember { mutableStateOf<List<JSONObject>>(emptyList()) }
                Action("Read extracted sections",!m.busy) { m.run { sections = m.get("$path/chunks").rows("items") } }
                sections.forEach { Note(it.str("text")) }
                val notes = field("Review notes",multiline=true)
                val approve = d.str("approval_state") != "approved"
                Confirm(if (approve) "Approve document" else "Revoke approval",
                    if (approve) "Make this source available to the selected agents?" else "Remove this source from future answers?",
                    !m.busy) {
                    m.save(path + if (approve) "/approve" else "/reject", json("notes" to notes),Page.Document,item=m.selected)
                }
            }
            Heading("Agent access")
            AccessForm(d) { scope, ids ->
                Confirm("Save access","Change which agents can use this document?",!m.busy && (scope == "workspace" || ids.isNotEmpty())) {
                    m.save("$path/agents",json("scope" to scope,"agent_ids" to JSONArray(ids)),Page.Document,"PUT",m.selected)
                }
            }
        }
    }
}

@Composable
private fun AccessForm(data: JSONObject, content: @Composable (String,List<String>) -> Unit) {
    if (data.group("agents").optBoolean("restricted")) {
        Note("Agent access requires permission to view agents.")
        return
    }
    val scope = select("Access",mapOf("workspace" to "All workspace agents","agent" to "Selected agents"),data.str("scope","agent"))
    val existing = data.optJSONArray("agent_ids") ?: JSONArray()
    val assigned = List(existing.length()) { existing.optString(it) }
    val selected = mutableListOf<String>()
    if (scope == "agent") {
        data.list("agents").forEach { agent ->
            val id = agent.str("id")
            key(id) { if (agentToggle(agent.str("name"), id in assigned)) selected.add(id) }
        }
        if (selected.isEmpty()) Note("Select an agent or choose workspace access.")
    }
    content(scope,selected)
}

@Composable
private fun DocumentForm(m: Workspace, collection: String) {
    val title = field("Document title",limit=300)
    val kind = select("Source", mapOf("text" to "Text","manual_faq" to "FAQ","website" to "Website",
        "pdf" to "PDF","docx" to "Word","csv" to "CSV"),"text")
    val source = key(kind) {
        when (kind) {
            "website" -> field("Public HTTPS page",type=KeyboardType.Uri)
            "text","manual_faq" -> field("Approved business information",multiline=true,limit=50000)
            else -> FileSource(kind)
        }
    }
    AccessForm(m.data) { scope, ids ->
        Action("Save draft", !m.busy && title.isNotBlank() && source.isNotBlank() &&
            (kind != "website" || source.startsWith("https://")) && (scope == "workspace" || ids.isNotEmpty())) {
            val body = json("source_type" to kind, "title" to title,"scope" to scope,"agent_ids" to JSONArray(ids))
            if (collection.isNotEmpty()) body.put("collection_id", collection)
            body.put(when(kind) {
                "website" -> "source_url"
                "text","manual_faq" -> "raw_text"
                else -> "file_base64"
            },source)
            m.save("/knowledge/documents",body,Page.Documents,item=m.selected)
        }
    }
}

@Composable
private fun FileSource(kind: String): String {
    val resolver = LocalContext.current.contentResolver
    var file by remember { mutableStateOf<android.net.Uri?>(null) }
    var value by remember { mutableStateOf("") }
    var status by remember { mutableStateOf("Up to 4 MB") }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) {
        if (it != null && file != it) { value = ""; file = it }
    }
    LaunchedEffect(file) {
        val uri = file ?: return@LaunchedEffect
        status = "Reading file…"
        value = withContext(Dispatchers.IO) {
            runCatching {
                require(uri.scheme == "content")
                val bytes = ByteArrayOutputStream()
                requireNotNull(resolver.openInputStream(uri)).use { input ->
                    val block = ByteArray(8192)
                    while (true) {
                        val read = input.read(block)
                        if (read < 0) break
                        require(bytes.size() + read <= 4 * 1024 * 1024)
                        bytes.write(block,0,read)
                    }
                }
                Base64.encodeToString(bytes.toByteArray(),Base64.NO_WRAP)
            }.getOrDefault("")
        }
        status = if (value.isEmpty()) "Choose a readable file smaller than 4 MB." else "Ready to upload"
    }
    Action("Choose " + kind.uppercase()) {
        picker.launch(when (kind) {
            "pdf" -> "application/pdf"
            "docx" -> "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            else -> "text/*"
        })
    }
    Note(status)
    return value
}
