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

private val languages = linkedMapOf("te-en-IN" to "Telugu + English","hi-en-IN" to "Hindi + English",
    "en-IN" to "English","te-IN" to "Telugu","hi-IN" to "Hindi")

@Composable
fun Agents(m: Workspace) {
    val data = m.data
    when (m.page) {
        Page.Create -> {
            val name = field("Agent name",limit = 150)
            val business = field("Business name",m.name,limit = 200)
            val language = select("Speaking language", languages,"te-en-IN")
            val description = field("What should this agent do?",multiline = true)
            Action("Create draft",!m.busy && name.isNotBlank() && business.isNotBlank()) {
                m.save("/agents",json("name" to name.trim(),"business_identity" to business.trim(),
                    "primary_language" to language,"description" to description.trim()),Page.Agent)
            }
        }
        Page.Business -> if (data.has("id")) Business(m)
        Page.Agent -> if (data.has("id")) {
            Heading(data.str("name"))
            Note(data.str("business_identity") + "  ·  " + languages[data.str("primary_language")])
            if (data.str("published_version_id").isNotBlank()) {
                Action("Open Test Lab") { m.go(Page.Lab,data) }
            } else Note("Publish a version before placing a test call.")
            Heading("Versions")
            val id = data.getString("id")
            data.rows("versions").sortedByDescending { it.optInt("version_number") }.forEach { version ->
                val v = version.str("id")
                val draft = version.str("status") == "draft"
                val title = "Version " + version.str("version_number") + "  ·  " + version.str("status")
                Tile(title,version.str("greeting_text"),Icons.Rounded.RecordVoiceOver)
                if (draft) {
                    OutlinedButton(onClick = { m.go(Page.Business, json("id" to id,"draft" to v)) }) {
                        Text("Edit greeting and business")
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
            if (m.page == Page.Home) {
                val ready = agents.filter { it.str("published_version_id").isNotBlank() }
                Column(Modifier.fillMaxWidth().background(Gold,Shape).padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Voice agents",color = Ink,fontWeight = FontWeight.Medium)
                    Text(if (!data.has("items")) "Unavailable" else "${ready.size} published",
                        color = Ink,fontSize = 30.sp,fontWeight = FontWeight.Bold)
                    Button(onClick = { m.go(if (agents.isEmpty()) Page.Create else Page.Agents) },
                        colors = ButtonDefaults.buttonColors(containerColor = Ink,contentColor = Gold)) {
                        Text(if (agents.isEmpty()) "Create agent" else "Manage agents")
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    listOf(
                        Triple(Page.Contacts, "Contacts", Icons.Rounded.People),
                        Triple(Page.Wallet, "Wallet", Icons.Rounded.AccountBalanceWallet)
                    ).forEach { (page, label, icon) ->
                        Column(Modifier.weight(1f).background(Panel, Shape).clickable { m.go(page) }.padding(16.dp)) {
                            Icon(icon, null, tint = Gold)
                            Spacer(Modifier.height(8.dp))
                            Text(label, fontWeight = FontWeight.Medium)
                        }
                    }
                }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(Modifier.weight(1f).background(Panel, Shape).clickable { m.openBuyCoins() }.padding(16.dp)) {
                        Icon(Icons.Rounded.AddCard, null, tint = Gold)
                        Spacer(Modifier.height(8.dp))
                        Text("Buy coins", fontWeight = FontWeight.Medium)
                    }
                    Column(Modifier.weight(1f).background(Panel, Shape).clickable { m.go(Page.Profile) }.padding(16.dp)) {
                        Icon(Icons.Rounded.Person, null, tint = Gold)
                        Spacer(Modifier.height(8.dp))
                        Text("Profile", fontWeight = FontWeight.Medium)
                    }
                }
                Heading("Test Lab")
                if (ready.isEmpty()) Note("Select a draft under Agents and publish it to start testing.")
                ready.forEach { a ->
                    Tile(a.str("name"),languages[a.str("primary_language")].orEmpty(),
                        Icons.Rounded.PhoneInTalk) { m.go(Page.Lab,a) }
                }
            } else {
                Action("Create agent") { m.go(Page.Create) }
                if (agents.isEmpty() && data.has("items")) Note("No agents yet. Create your first voice agent above.")
                agents.forEach { a -> Tile(a.str("name"), a.str("business_identity") + "  ·  " +
                    a.str("status"), Icons.Rounded.GraphicEq) { m.go(Page.Agent,a) } }
            }
        }
    }
}

@Composable
fun Business(m: Workspace) {
    val v = m.data
    val policy = v.optJSONObject("escalation_policy") ?: JSONObject()
    val profile = policy.optJSONObject("business_profile") ?: JSONObject()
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
    val services = field("Services and products",profile.str("services"),multiline = true)
    val prices = field("Prices",profile.str("prices"),multiline = true)
    val hours = field("Business hours",profile.str("hours"))
    val phone = field("Public phone",profile.str("phone"),KeyboardType.Phone)
    val offer = field("Offer",profile.str("offer"))
    val expires = field("Offer ends (YYYY-MM-DD)",profile.str("offer_expires"))
    val branches = profile.rows("branches")
    var count by remember { mutableIntStateOf(branches.size) }
    val edited = JSONArray()
    var complete = true
    if (type != "online") {
        repeat(count) { index ->
            val branch = branches.getOrNull(index) ?: JSONObject()
            Heading("Branch " + (index + 1))
            val name = field("Branch name",branch.str("name"),limit = 120)
            val address = field("Address",branch.str("address"),multiline = true)
            val maps = field("Google Maps link",branch.str("maps_url"),KeyboardType.Uri)
            if (name.isBlank() || address.isBlank()) complete = false
            edited.put(JSONObject(branch.toString()).put("name",name).put("address",address).put("maps_url",maps))
        }
        if (count < 20) TextButton(onClick = { count++ }) { Text("Add branch") }
        if (count > branches.size) TextButton(onClick = { count-- }) { Text("Undo added branch") }
    } else if (branches.isNotEmpty()) {
        Note("This profile already has branches. Keep a physical business type or remove its branches on the web.")
        complete = false
    }
    Action("Save draft", !m.busy && complete && category.isNotBlank() && offer.isBlank() == expires.isBlank()) {
        val updated = JSONObject(profile.toString()).put("category",category).put("business_type",type)
            .put("timezone",zone).put("services",services).put("prices",prices).put("hours",hours)
            .put("phone",phone).put("offer",offer).put("offer_expires",expires).put("branches",edited)
        val body = json("greeting_text" to greeting,"primary_objective" to objective,
            "ai_disclosure_text" to disclosure,"closing_text" to closing,
            "escalation_policy" to JSONObject(policy.toString()).put("business_profile",updated))
        m.save("/agents/" + m.selected.getString("id") + "/versions/" + v.getString("id"),
            body,Page.Agent,"PATCH",m.selected)
    }
}
