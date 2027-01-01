package ai.jkr.calling

import android.app.Application
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import org.json.JSONObject

enum class Page(val title: String) {
    Login("Sign in"), Setup("Workspace"), Home("Overview"), Agents("Agents"),
    Calls("Calls"), Bookings("Appointments"), More("Workspace"), Contacts("Contacts"),
    Wallet("Wallet"), BuyCoins("Buy coins"), Profile("Profile"),
    Agent("Agent settings"), Create("New agent"), Lab("Test Lab"),
    Detail("Call details"), AddContact("New contact"), NewBooking("New appointment"),
    FollowUps("Follow-ups"), Handoffs("Staff handoffs"), Move("Reschedule"), Business("Business details"),
    Incoming("Incoming calls"), Voice("Voice settings"), Persona("Conversation"),
    AgentTools("Agent tools"), AgentKnowledge("Agent knowledge"),
    Analytics("Analytics"), Usage("Usage"), Campaigns("Campaigns"), Campaign("Campaign"),
    NewCampaign("New campaign"), Integrations("Integrations"), Team("Team"),
    Compliance("Compliance"), Widget("Website widget"), Knowledge("Knowledge"),
    Documents("Documents"), Document("Document"), LiveCalls("Live calls"),
    Contact("Contact"), Settings("Settings")
}

fun shortcut(action: String?) = when (action) {
    "ai.jkr.calling.calls" -> Page.Calls
    "ai.jkr.calling.appointments" -> Page.Bookings
    "ai.jkr.calling.agents" -> Page.Agents
    "ai.jkr.calling.billing" -> Page.Wallet
    "ai.jkr.calling.buy-coins" -> Page.BuyCoins
    "ai.jkr.calling.profile" -> Page.Profile
    else -> Page.Home
}

fun callPayload(agent: String, destination: String, number: String): JSONObject {
    require(agent.isNotBlank() && (destination.isBlank() xor number.isBlank()))
    return json("agent_id" to agent).apply {
        if (destination.isNotBlank()) put("destination_id", destination)
        else put("to_number", number.trim())
    }
}

internal val featurePages = setOf(
    Page.Analytics, Page.Usage, Page.Campaigns, Page.Campaign, Page.NewCampaign,
    Page.Integrations, Page.Team, Page.Compliance, Page.Widget, Page.Knowledge, Page.Documents,
    Page.Document, Page.LiveCalls, Page.Contact, Page.Settings
)

private val mainTabPages = setOf(Page.Home, Page.Agents, Page.Calls, Page.Bookings, Page.More)

class Workspace(app: Application, internal val api: Backend) : AndroidViewModel(app) {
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

    // Cached wallet & coin purchase state
    var walletState by mutableStateOf<WalletState>(WalletState.Loading)
        private set
    val wallet: CoinWallet? get() = (walletState as? WalletState.Ready)?.wallet
    var tiers by mutableStateOf<List<CoinTier>>(emptyList())
        private set
    var tiersError by mutableStateOf("")
        private set
    var topupRequests by mutableStateOf<List<JSONObject>>(emptyList())
        private set
    var transactions by mutableStateOf<List<JSONObject>>(emptyList())
        private set
    var topupHistoryError by mutableStateOf("")
        private set
    var selectedTierId by mutableStateOf("")
    var topupScreenshot by mutableStateOf<ScreenshotResult?>(null)
        private set
    var topupUtr by mutableStateOf("")
    var submittedTopup by mutableStateOf<JSONObject?>(null)
        private set
    var submittingTopup by mutableStateOf(false)
        private set

    private val topupLock = AtomicBoolean(false)
    private var detailParent = Page.Calls
    private var labParent = Page.Agents
    private var profileParent = Page.More
    private var walletParent = Page.More
    private var walletParentItem = JSONObject()
    private var initial = Page.Home
    private var started = false
    private var expectedUserId: String? = null

    val activeMembership: JSONObject?
        get() = me.rows("memberships").find { it.str("workspace_id") == workspace }
    val name: String
        get() = activeMembership?.str("workspace_name") ?: "JKR Calling"
    val activeRoleKey: String
        get() = activeMembership?.str("role_key").orEmpty()
    private val isSuperAdmin: Boolean
        get() = me.optJSONObject("user")?.optBoolean("is_platform_super_admin") == true
    val canViewBilling: Boolean
        get() = isSuperAdmin || activeRoleKey in setOf("platform_super_admin", "jkr_admin", "workspace_owner", "workspace_admin")
    val canManageBilling: Boolean
        get() = isSuperAdmin || activeRoleKey in setOf("platform_super_admin", "jkr_admin", "workspace_owner")

    fun start(action: String?) {
        if (started) return
        started = true
        initial = shortcut(action)
        run {
            if (api.signedIn()) restore() else starting = false
        }
    }

    internal fun run(block: suspend () -> Unit) {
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

    private fun clearCoinsState(resetWallet: Boolean = true) {
        if (resetWallet) walletState = WalletState.Loading
        topupRequests = emptyList()
        transactions = emptyList()
        topupHistoryError = ""
        tiersError = ""
        submittedTopup = null
        clearTopupScreenshot()
        topupUtr = ""
        submittingTopup = false
        topupLock.set(false)
    }

    fun attachTopupScreenshot(result: ScreenshotResult) {
        topupScreenshot = result
    }

    fun clearTopupScreenshot() {
        topupScreenshot = null
    }

    fun resetBuyCoinsForm() {
        submittedTopup = null
        clearTopupScreenshot()
        topupUtr = ""
        message = ""
    }

    override fun onCleared() {
        clearTopupScreenshot()
        super.onCleared()
    }

    private fun clearNavigation() {
        walletParentItem = JSONObject()
        walletParent = Page.More
        profileParent = Page.More
        detailParent = Page.Calls
        labParent = Page.Agents
    }

    private suspend fun reset() {
        api.clear()
        clearNavigation()
        expectedUserId = null
        me = JSONObject()
        workspace = ""
        challenge = null
        selected = JSONObject()
        tiers = emptyList()
        selectedTierId = ""
        clearCoinsState(resetWallet = true)
        starting = false
        show(Page.Login)
    }

    private suspend fun signOut() {
        try { api.request("/auth/logout", "POST") } finally {
            reset()
            clearGoogle(getApplication<Application>())
        }
    }

    fun logout() = run { signOut() }

    fun switchGoogle(getToken: suspend () -> String?) = run {
        signOut()
        exchangeGoogle(getToken)
    }

    fun google(getToken: suspend () -> String?) = run { exchangeGoogle(getToken) }

    private suspend fun exchangeGoogle(getToken: suspend () -> String?) {
        val token = getToken() ?: return
        if (token.isBlank()) throw ApiError(0, "Google returned no token. Choose your account again.")
        finishLogin(api.request("/auth/google", "POST", json("id_token" to token)))
    }

    fun login(endpoint: String, payload: JSONObject) = run {
        val result = api.request("/auth/$endpoint", "POST", payload)
        if (result.str("status") == "otp_required") challenge = result
        else if (endpoint == "resend-otp") message = "Check your inbox for a new code."
        else finishLogin(result)
    }

    // After the session is issued, a network retry must only read /auth/me.
    // Replaying an OTP, Google token or signup POST can create duplicate sessions.
    private suspend fun finishLogin(result: JSONObject) {
        val account = result.str("id")
        if (account.isBlank() || !api.signedIn()) {
            reset()
            throw ApiError(0, "Could not save a secure session. Please sign in again.")
        }
        challenge = null
        expectedUserId = account
        starting = true
        restore()
    }

    fun retry() = run { restore() }

    private suspend fun restore() = acceptSession(api.request("/auth/me"))

    private suspend fun acceptSession(user: JSONObject) {
        val account = user.optJSONObject("user")?.str("id")
        if (account.isNullOrBlank() || (expectedUserId != null && account != expectedUserId)) {
            reset()
            throw ApiError(0, "The session did not match your account. Please sign in again.")
        }
        expectedUserId = null
        me = user
        val memberships = user.rows("memberships")
        val active = user.str("active_workspace_id")
        workspace = memberships.firstOrNull { it.str("workspace_id") == active }
            ?.str("workspace_id") ?: memberships.firstOrNull()?.str("workspace_id").orEmpty()
        starting = false
        val target = initial
        initial = Page.Home
        if (workspace.isBlank()) {
            clearCoinsState(resetWallet = true)
            open(Page.Setup)
        } else {
            open(target)
        }
    }

    fun switch(id: String) = run { activate(id) }

    private suspend fun activate(id: String) {
        val session = api.request("/auth/session/active-workspace", "POST", json("workspace_id" to id))
        expectedUserId = me.optJSONObject("user")?.str("id")
        clearCoinsState(resetWallet = true)
        selected = JSONObject()
        data = JSONObject()
        workspace = ""
        clearNavigation()
        starting = true
        if (session.str("active_workspace_id") != id ||
            session.rows("memberships").none { it.str("workspace_id") == id }) {
            throw ApiError(0, "Workspace access changed. Reconnect to refresh your memberships.")
        }
        acceptSession(session)
    }

    fun setup(payload: JSONObject) = run {
        val created = api.request("/workspaces", "POST", payload)
        activate(created.getString("id"))
    }

    private fun show(target: Page, model: JSONObject = JSONObject()) {
        page = target
        data = model
        revision++
    }

    fun go(target: Page, item: JSONObject = JSONObject()) = run {
        if (target == Page.BuyCoins) {
            submittedTopup = null
            val preferred = item.str("tier_id")
            if (preferred.isNotBlank()) selectedTierId = preferred
        }
        open(target, item)
    }

    fun openBuyCoins(tierId: String = "") = run {
        submittedTopup = null
        if (tierId.isNotBlank()) selectedTierId = tierId
        open(Page.BuyCoins)
    }

    fun refresh() = run { open(page, selected) }

    fun back() {
        if (busy) return
        when (page) {
            Page.Lab -> if (labParent == Page.Agent) go(Page.Agent, selected) else go(labParent)
            Page.Business, Page.Incoming, Page.Voice, Page.Persona,
            Page.AgentTools, Page.AgentKnowledge -> go(Page.Agent, selected)
            Page.Create, Page.Agent -> go(Page.Agents)
            Page.Detail -> go(detailParent)
            Page.AddContact -> go(Page.Contacts)
            Page.NewBooking, Page.Move -> go(Page.Bookings)
            Page.BuyCoins -> go(Page.Wallet)
            Page.Wallet -> go(walletParent, walletParentItem)
            Page.Profile -> go(profileParent)
            Page.Contacts, Page.FollowUps, Page.Handoffs -> go(Page.More)
            Page.Campaign, Page.NewCampaign -> go(Page.Campaigns)
            Page.Contact -> go(Page.Contacts)
            Page.Documents -> go(Page.Knowledge)
            Page.Document -> go(Page.Documents)
            in featurePages -> go(Page.More)
            else -> go(Page.Home)
        }
    }

    internal suspend fun get(path: String): JSONObject = api.request(path, workspace = workspace)

    private suspend fun refreshWalletQuietly(): JSONObject? {
        if (workspace.isBlank()) return null
        return try {
            val raw = get("/coins/wallet")
            val parsed = parseCoinWallet(raw)
            if (parsed != null) {
                walletState = WalletState.Ready(parsed)
            } else if (walletState is WalletState.Loading) {
                walletState = WalletState.Unavailable
            }
            raw
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiError) {
            when (e.status) {
                401 -> throw e
                403 -> {
                    walletState = WalletState.Forbidden
                    null
                }
                else -> {
                    if (walletState !is WalletState.Ready) walletState = WalletState.Unavailable
                    null
                }
            }
        } catch (_: Exception) {
            if (walletState !is WalletState.Ready) walletState = WalletState.Unavailable
            null
        }
    }

    private suspend fun loadTiersQuietly() {
        try {
            val raw = api.request("/coins/tiers")
            val parsed = parseCoinTiers(raw)
            if (parsed.isNotEmpty()) {
                tiers = parsed
                tiersError = ""
                if (selectedTierId.isBlank() || parsed.none { it.id == selectedTierId }) {
                    selectedTierId = parsed.firstOrNull { it.id == "tier_250" }?.id ?: parsed.first().id
                }
            } else {
                tiersError = "No coin packages are available right now."
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiError) {
            if (e.status == 401) throw e
            tiersError = e.message?.ifBlank { null } ?: "Couldn't load coin packages."
        } catch (_: Exception) {
            tiersError = "Couldn't load coin packages. Check your connection and retry."
        }
    }

    private suspend fun loadTopupHistoryQuietly() {
        if (workspace.isBlank()) return
        try {
            coroutineScope {
                val reqsDeferred = async { get("/coins/topup-requests") }
                val txsDeferred = async { get("/coins/transactions") }
                topupRequests = reqsDeferred.await().rows("items")
                transactions = txsDeferred.await().rows("items")
                topupHistoryError = ""
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: ApiError) {
            when (e.status) {
                401 -> throw e
                403 -> {
                    walletState = WalletState.Forbidden
                    topupRequests = emptyList()
                    transactions = emptyList()
                    topupHistoryError = ""
                }
                else -> topupHistoryError = e.message?.ifBlank { null } ?: "Couldn't load billing history."
            }
        } catch (_: Exception) {
            topupHistoryError = "Couldn't load billing history. Refresh to retry."
        }
    }

    internal suspend fun open(target: Page, item: JSONObject = JSONObject()) {
        val previous = page
        if (target == Page.Lab && previous in setOf(Page.Home, Page.Agents, Page.Agent)) {
            labParent = previous
        }
        if (target == Page.Detail && previous != Page.Detail) {
            detailParent = when (previous) {
                Page.FollowUps, Page.Handoffs, Page.Bookings, Page.LiveCalls -> previous
                else -> Page.Calls
            }
        }
        if (target == Page.Profile && previous != Page.Profile && previous != Page.Login && previous != Page.Setup) {
            profileParent = if (previous in mainTabPages) previous else Page.More
        }
        if (target == Page.Wallet && previous != Page.Wallet && previous != Page.BuyCoins &&
            previous != Page.Login && previous != Page.Setup
        ) {
            walletParentItem = if (previous == Page.Lab) selected else JSONObject()
            walletParent = if (previous in mainTabPages || previous == Page.Profile || previous == Page.Lab) {
                previous
            } else Page.More
        }
        selected = item
        show(target)
        val id = item.str("id")
        data = when (target) {
            Page.Home, Page.Agents -> coroutineScope {
                val walletJob = async { refreshWalletQuietly() }
                val agents = get("/agents")
                walletJob.await()
                agents
            }
            Page.Calls -> get("/calls")
            Page.Detail -> {
                val callId = item.str("call_id")
                if (callId.isBlank()) throw ApiError(400, "Missing call ID.")
                get("/calls/$callId")
            }
            Page.Bookings -> get("/appointments")
            Page.Contacts -> get("/contacts")
            Page.Wallet -> coroutineScope {
                val wJob = async { refreshWalletQuietly() }
                val tiersJob = async { loadTiersQuietly() }
                val historyJob = async { loadTopupHistoryQuietly() }
                val rawWallet = wJob.await()
                tiersJob.await()
                historyJob.await()
                rawWallet ?: JSONObject()
            }
            Page.BuyCoins -> coroutineScope {
                val wJob = async { refreshWalletQuietly() }
                val tiersJob = async { loadTiersQuietly() }
                val rawWallet = wJob.await()
                tiersJob.await()
                rawWallet ?: JSONObject()
            }
            Page.Profile, Page.More -> {
                refreshWalletQuietly()
                JSONObject()
            }
            Page.FollowUps -> get("/follow-ups")
            Page.Handoffs -> get("/handoffs")
            Page.Agent -> get("/agents/$id")
            Page.Business, Page.Voice, Page.Persona -> get("/agents/$id/versions/" + item.getString("draft"))
            Page.Incoming -> get("/live-call/incoming/$id")
            Page.AgentKnowledge -> get("/knowledge/documents")
            Page.AgentTools -> coroutineScope {
                val definitions = async { get("/tools") }
                val tools = get("/tools/agent-versions/" + item.getString("draft"))
                tools.put("definitions", definitions.await().getJSONArray("items"))
            }
            in featurePages -> loadFeature(target, item)
            Page.Lab -> coroutineScope {
                val walletJob = async { refreshWalletQuietly() }
                val destinations = get("/live-call/destinations")
                destinations.put("wallet", walletJob.await())
            }
            else -> JSONObject()
        }
    }

    fun submitTopup(tierId: String) {
        if (!topupLock.compareAndSet(false, true)) return
        if (busy || submittingTopup) {
            topupLock.set(false)
            return
        }
        val shot = topupScreenshot
        val error = validateTopupInput(tierId, shot?.dataUri.orEmpty(), topupUtr)
        if (error != null) {
            message = error
            topupLock.set(false)
            return
        }
        submittingTopup = true
        busy = true
        message = ""
        viewModelScope.launch {
            try {
                val payload = buildTopupPayload(
                    tierId = tierId,
                    screenshotBase64 = shot!!.dataUri,
                    utr = topupUtr,
                    filename = shot.filename
                )
                val created = api.request("/coins/topup-requests", "POST", payload, workspace)
                submittedTopup = created
                clearTopupScreenshot()
                topupUtr = ""
                refreshWalletQuietly()
                loadTopupHistoryQuietly()
            } catch (e: CancellationException) {
                throw e
            } catch (e: ApiError) {
                if (e.status == 401) {
                    reset()
                    message = "Session expired. Please sign in."
                } else message = e.message.orEmpty()
            } catch (_: Exception) {
                message = "Couldn't submit payment proof. Check your connection and check Wallet history before retrying."
            } finally {
                submittingTopup = false
                busy = false
                topupLock.set(false)
            }
        }
    }

    fun reconcileCalls() = run {
        val result = api.request("/coins/reconcile", "POST", JSONObject(), workspace)
        val count = result.optInt("reconciled_count")
        open(Page.Wallet)
        message = if (count > 0) "Reconciled $count call${if (count == 1) "" else "s"}." else "No stuck calls found."
    }

    fun save(
        path: String,
        body: JSONObject,
        target: Page,
        method: String = "POST",
        item: JSONObject = JSONObject()
    ) = run {
        val result = api.request(path, method, body, workspace)
        val next = if (path == "/live-call" || path == "/agents") result else item
        open(target, next)
        if (path == "/live-call") {
            refreshWalletQuietly()
        }
    }

    fun draft(version: String) = run {
        val id = selected.getString("id")
        val draft = api.request(
            "/agents/$id/versions?clone_from_version_id=$version",
            "POST",
            workspace = workspace
        )
        open(Page.Business, JSONObject(selected.toString()).put("draft", draft.getString("id")))
    }

    fun requestDeletion() = run {
        api.request("/auth/account-deletion", "POST", json("confirmation" to "DELETE"))
        message = "Your deletion request is awaiting review."
    }

    fun simulate() = run {
        val result = api.request("/calls/test", "POST", json("agent_id" to selected.getString("id")), workspace)
        open(Page.Detail, result)
    }

    fun sendTurn(text: String?) = run {
        val id = data.getString("call_id")
        val action = if (text == null) "end" else "user-turn"
        api.request("/calls/$id/$action", "POST", text?.let { json("text" to it) }, workspace)
        open(Page.Detail, selected)
    }

    fun destination(path: String, body: JSONObject, method: String = "POST") = run {
        api.request("/live-call/destinations$path", method, body, workspace)
        open(Page.Lab, selected)
    }
}
