package ai.jkr.calling

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import org.json.JSONObject

enum class Page(val title: String) {
    Login("Sign in"), Setup("Workspace"), Home("Overview"), Agents("Agents"),
    Calls("Calls"), Bookings("Appointments"), More("Account"), Contacts("Contacts"),
    Wallet("Wallet"), Agent("Agent settings"), Create("New agent"), Lab("Test Lab"),
    Detail("Call details"), AddContact("New contact"), NewBooking("New appointment"),
    FollowUps("Follow-ups"), Handoffs("Staff handoffs"), Move("Reschedule"), Business("Business details")
}

fun shortcut(action: String?) = when (action) {
    "ai.jkr.calling.calls" -> Page.Calls
    "ai.jkr.calling.appointments" -> Page.Bookings
    "ai.jkr.calling.agents" -> Page.Agents
    "ai.jkr.calling.billing" -> Page.Wallet
    else -> Page.Home
}

fun callPayload(agent: String, destination: String, number: String): JSONObject {
    require(agent.isNotBlank() && (destination.isBlank() xor number.isBlank()))
    return json("agent_id" to agent).apply {
        if (destination.isNotBlank()) put("destination_id", destination)
        else put("to_number", number.trim())
    }
}

class Workspace(app: Application, private val api: Backend) : AndroidViewModel(app) {
    constructor(app: Application) : this(app, Api(app))
    var page by mutableStateOf(Page.Login)
        private set
    var busy by mutableStateOf(false)
    var starting by mutableStateOf(true)
    var message by mutableStateOf("")
    var me by mutableStateOf(JSONObject())
    var data by mutableStateOf(JSONObject())
    var selected by mutableStateOf(JSONObject())
    var challenge by mutableStateOf<JSONObject?>(null)
    var workspace by mutableStateOf("")
    var revision by mutableStateOf(0)
    val name get() = me.rows("memberships").find { it.str("workspace_id") == workspace }
        ?.str("workspace_name") ?: "JKR Calling"
    private var detailParent = Page.Calls
    private var initial = Page.Home
    private var started = false

    fun start(action: String?) {
        if (started) return
        started = true
        initial = shortcut(action)
        run {
            if (api.signedIn()) restore() else starting = false
        }
    }
    private fun run(block: suspend () -> Unit) {
        if (busy) return
        busy = true
        message = ""
        viewModelScope.launch {
            try { block() }
            catch (e: CancellationException) { throw e }
            catch (e: ApiError) {
                if (e.status == 401 && (page != Page.Login || starting)) {
                    reset()
                    message = "Session expired. Please sign in."
                } else message = e.message.orEmpty()
            } catch (_: Exception) {
                message = "Couldn't reach JKR. Check your connection. Refresh before repeating an action."
            } finally { busy = false }
        }
    }
    private suspend fun reset() {
        api.clear()
        me = JSONObject()
        workspace = ""
        challenge = null
        selected = JSONObject()
        starting = false
        show(Page.Login)
    }
    fun logout() = run {
        try { api.request("/auth/logout","POST") } finally {
            reset()
            clearGoogle(getApplication<Application>())
        }
    }
    fun google(getToken: suspend () -> String?) = run {
        val token = getToken() ?: return@run
        require(token.isNotBlank())
        api.request("/auth/google","POST",json("id_token" to token))
        challenge = null
        restore()
    }
    fun login(endpoint: String, payload: JSONObject) = run {
        val result = api.request("/auth/$endpoint","POST",payload)
        if (result.str("status") == "otp_required") challenge = result
        else if (endpoint == "resend-otp") message = "Check your inbox for a new code."
        else {
            challenge = null
            restore()
        }
    }
    fun retry() = run { restore() }
    private suspend fun restore() {
        val user = api.request("/auth/me")
        me = user
        val memberships = user.rows("memberships")
        val active = user.str("active_workspace_id")
        workspace = memberships.firstOrNull { it.str("workspace_id") == active }
            ?.str("workspace_id") ?: memberships.firstOrNull()?.str("workspace_id").orEmpty()
        starting = false
        val target = initial
        initial = Page.Home
        open(if (workspace.isBlank()) Page.Setup else target)
    }
    fun switch(id: String) = run {
        api.request("/auth/session/active-workspace","POST",json("workspace_id" to id))
        restore()
    }
    fun setup(payload: JSONObject) = run {
        val created = api.request("/workspaces","POST",payload)
        api.request("/auth/session/active-workspace","POST",json("workspace_id" to created.getString("id")))
        restore()
    }
    private fun show(target: Page, model: JSONObject = JSONObject()) {
        page = target
        data = model
        revision++
    }
    fun go(target: Page, item: JSONObject = JSONObject()) = run { open(target,item) }
    fun refresh() = run { open(page,selected) }
    fun back() {
        if (busy) return
        when (page) {
            Page.Lab, Page.Business -> go(Page.Agent, selected)
            Page.Create, Page.Agent -> go(Page.Agents)
            Page.Detail -> go(detailParent)
            Page.AddContact -> go(Page.Contacts)
            Page.NewBooking, Page.Move -> go(Page.Bookings)
            Page.Contacts, Page.Wallet, Page.FollowUps, Page.Handoffs -> go(Page.More)
            else -> go(Page.Home)
        }
    }
    private suspend fun get(path: String) = api.request(path, workspace = workspace)
    private suspend fun open(target: Page, item: JSONObject = JSONObject()) {
        if (target == Page.Detail && page != Page.Detail) {
            detailParent = when (page) {
                Page.FollowUps, Page.Handoffs -> page
                else -> Page.Calls
            }
        }
        selected = item
        show(target)
        val id = item.str("id")
        data = when (target) {
            Page.Home, Page.Agents -> get("/agents")
            Page.Calls -> get("/calls")
            Page.Detail -> get("/calls/" + item.getString("call_id"))
            Page.Bookings -> get("/appointments")
            Page.Contacts -> get("/contacts")
            Page.Wallet -> get("/coins/wallet")
            Page.FollowUps -> get("/follow-ups")
            Page.Handoffs -> get("/handoffs")
            Page.Agent -> get("/agents/$id")
            Page.Business -> get("/agents/$id/versions/" + item.getString("draft"))
            Page.Lab -> coroutineScope {
                val wallet = async {
                    try { get("/coins/wallet") }
                    catch (e: CancellationException) { throw e }
                    catch (e: ApiError) { if (e.status == 401) throw e else null }
                    catch (_: Exception) { null }
                }
                get("/live-call/destinations").put("wallet",wallet.await())
            }
            else -> JSONObject()
        }
    }
    fun save(path: String, body: JSONObject, target: Page, method: String = "POST",
             item: JSONObject = JSONObject()) = run {
        val result = api.request(path, method, body, workspace)
        val next = if (path == "/live-call" || path == "/agents") result else item
        open(target, next)
    }
    fun draft(version: String) = run {
        val id = selected.getString("id")
        val draft = api.request("/agents/$id/versions?clone_from_version_id=$version",
            "POST", workspace = workspace)
        open(Page.Business, JSONObject(selected.toString()).put("draft", draft.getString("id")))
    }
    fun requestDeletion() = run {
        api.request("/auth/account-deletion","POST",json("confirmation" to "DELETE"))
        message = "Your deletion request is awaiting review."
    }
    fun simulate() = run {
        val result = api.request("/calls/test","POST",json("agent_id" to selected.getString("id")),workspace)
        open(Page.Detail,result)
    }
    fun sendTurn(text: String?) = run {
        val id = data.getString("call_id")
        val action = if (text == null) "end" else "user-turn"
        api.request("/calls/$id/$action","POST",text?.let { json("text" to it) },workspace)
        open(Page.Detail,selected)
    }
    fun destination(path: String, body: JSONObject, method: String = "POST") = run {
        api.request("/live-call/destinations$path",method,body,workspace)
        open(Page.Lab,selected)
    }
}
