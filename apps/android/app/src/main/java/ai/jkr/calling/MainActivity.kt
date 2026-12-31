package ai.jkr.calling

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.*
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel

val Gold = Color(0xFFFFC443)
val Ink = Color(0xFF0B0E14)
val Panel = Color(0xFF181D27)
val Muted = Color(0xFFABB6C8)
val Mint = Color(0xFF74DFB0)
val Shape = RoundedCornerShape(18.dp)
private val tabs = listOf(
    Triple(Page.Home, "Home", Icons.Rounded.Home),
    Triple(Page.Agents, "Agents", Icons.Rounded.GraphicEq),
    Triple(Page.Calls, "Calls", Icons.Rounded.Call),
    Triple(Page.Bookings, "Visits", Icons.Rounded.Event),
    Triple(Page.More, "More", Icons.Rounded.MoreHoriz)
)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            val model: Workspace = viewModel()
            LaunchedEffect(Unit) { model.start(intent.action) }
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = Gold, onPrimary = Ink, background = Ink, surface = Ink,
                    surfaceVariant = Panel, onSurfaceVariant = Muted,
                    secondaryContainer = Gold.copy(alpha = .18f), onSecondaryContainer = Gold
                )
            ) { App(model) }
        }
    }
}

@Composable
fun App(m: Workspace) {
    val signed = !m.starting && m.page != Page.Login && m.page != Page.Setup
    val main = tabs.any { it.first == m.page }
    val user = m.me.optJSONObject("user")
    val userName = user?.str("full_name").orEmpty()
    val userEmail = user?.str("email").orEmpty()
    BackHandler(enabled = signed && (m.page != Page.Home || m.busy)) { m.back() }
    Scaffold(modifier = Modifier.imePadding(), bottomBar = {
        if (signed && main) NavigationBar(containerColor = Panel) {
            tabs.forEach { (page, label, icon) ->
                NavigationBarItem(
                    m.page == page,
                    { m.go(page) },
                    { Icon(icon, null) },
                    label = { Text(label, maxLines = 1) },
                    enabled = !m.busy
                )
            }
        }
    }) { padding ->
        Column(Modifier.padding(padding).fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            if (signed) Row(
                Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (!main) {
                    IconButton(onClick = { m.back() }, modifier = Modifier.size(38.dp)) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back")
                    }
                } else Wave(sizeDp = 34)
                Column(Modifier.weight(1f).padding(start = 8.dp, end = 6.dp)) {
                    Text(
                        m.name,
                        color = Muted,
                        fontSize = 11.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                    Text(
                        m.page.title,
                        fontSize = 18.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(5.dp)
                ) {
                    CoinsTopBarChip(
                        walletState = m.walletState,
                        selected = m.page == Page.Wallet || m.page == Page.BuyCoins,
                        onClick = { if (!m.busy && m.page != Page.Wallet) m.go(Page.Wallet) }
                    )
                    ProfileAvatarButton(
                        fullName = userName,
                        email = userEmail,
                        selected = m.page == Page.Profile,
                        onClick = { if (!m.busy && m.page != Page.Profile) m.go(Page.Profile) }
                    )
                    IconButton(
                        onClick = { m.refresh() },
                        enabled = !m.busy,
                        modifier = Modifier.size(36.dp)
                    ) {
                        Icon(Icons.Rounded.Refresh, "Refresh", modifier = Modifier.size(20.dp))
                    }
                }
            }
            if (m.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (m.message.isNotBlank()) Surface(
                color = Panel, shape = Shape,
                modifier = Modifier.widthIn(max = 640.dp).fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp)
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(m.message, Modifier.weight(1f).padding(12.dp), color = Gold, fontSize = 13.sp)
                    IconButton(onClick = { m.message = "" }) { Icon(Icons.Rounded.Close, "Dismiss") }
                }
            }
            key(m.revision) {
                Column(
                    Modifier.widthIn(max = 640.dp).fillMaxSize()
                        .verticalScroll(rememberScrollState()).padding(20.dp, 12.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    when {
                        m.starting -> {
                            Brand()
                            if (!m.busy) {
                                Note("Reconnect to load your account and workspace without submitting your sign-in again.")
                                Action("Reconnect") { m.retry() }
                                TextButton(onClick = { m.logout() }) { Text("Sign out") }
                            }
                        }
                        m.page == Page.Login -> Login(m)
                        m.page == Page.Setup -> Setup(m)
                        m.busy && m.data.length() == 0 && m.page !in listOf(
                            Page.Create, Page.NewBooking, Page.Move, Page.AddContact,
                            Page.More, Page.Profile, Page.Wallet, Page.BuyCoins
                        ) -> {
                            Box(
                                Modifier.fillMaxWidth().padding(vertical = 32.dp),
                                contentAlignment = Alignment.Center
                            ) {
                                CircularProgressIndicator(color = Gold, modifier = Modifier.size(28.dp), strokeWidth = 2.5.dp)
                            }
                        }
                        m.page in listOf(Page.Home, Page.Agents, Page.Create, Page.Agent, Page.Business) -> Agents(m)
                        m.page == Page.Lab -> TestLab(m)
                        else -> Operations(m)
                    }
                    Spacer(Modifier.height(18.dp))
                }
            }
        }
    }
}

@Composable
fun Wave(sizeDp: Int = 44) {
    Canvas(Modifier.size(sizeDp.dp).background(Gold, RoundedCornerShape((sizeDp * 0.32f).dp)).padding((sizeDp * 0.2f).dp)) {
        listOf(.25f, .62f, 1f, .44f, .73f, .3f).forEachIndexed { i, v ->
            val x = size.width * (i + .5f) / 6
            drawLine(
                Ink,
                Offset(x, size.height * (1 - v) / 2),
                Offset(x, size.height * (1 + v) / 2),
                strokeWidth = 2.4.dp.toPx(),
                cap = StrokeCap.Round
            )
        }
    }
}

@Composable
fun Brand() {
    Spacer(Modifier.height(24.dp))
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Wave()
        Text("JKR Calling", fontWeight = FontWeight.Bold, fontSize = 24.sp)
    }
    Spacer(Modifier.height(12.dp))
}

@Composable
fun Heading(title: String) = Text(title, fontWeight = FontWeight.SemiBold, fontSize = 20.sp)

@Composable
fun Note(text: String) = Text(text, color = Muted, fontSize = 14.sp, lineHeight = 20.sp)

@Composable
fun Action(label: String, enabled: Boolean = true, click: () -> Unit) {
    Button(
        onClick = click, enabled = enabled, shape = RoundedCornerShape(14.dp),
        modifier = Modifier.fillMaxWidth().heightIn(min = 54.dp)
    ) {
        Text(label, fontWeight = FontWeight.Bold, fontSize = 16.sp)
    }
}

@Composable
fun Tile(title: String, subtitle: String, icon: ImageVector, click: (() -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().background(Panel, Shape)
            .then(if (click == null) Modifier else Modifier.clickable(onClick = click))
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        Icon(icon, null, tint = Gold)
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            if (subtitle.isNotBlank()) Note(subtitle)
        }
        if (click != null) Icon(Icons.Rounded.ChevronRight, null, tint = Muted)
    }
}

@Composable
fun field(
    label: String,
    initial: String = "",
    type: KeyboardType = KeyboardType.Text,
    multiline: Boolean = false,
    limit: Int = 500
): String {
    var value by remember(initial) { mutableStateOf(initial) }
    val capitalization = when (type) {
        KeyboardType.Email, KeyboardType.Password, KeyboardType.NumberPassword, KeyboardType.Uri ->
            KeyboardCapitalization.None
        else -> KeyboardCapitalization.Sentences
    }
    OutlinedTextField(
        value,
        { if (it.length <= limit) value = it },
        modifier = Modifier.fillMaxWidth(),
        label = { Text(label) },
        singleLine = !multiline,
        minLines = if (multiline) 2 else 1,
        maxLines = if (multiline) 6 else 1,
        shape = RoundedCornerShape(14.dp),
        keyboardOptions = KeyboardOptions(keyboardType = type, capitalization = capitalization),
        visualTransformation = if (type == KeyboardType.Password || type == KeyboardType.NumberPassword)
            PasswordVisualTransformation() else VisualTransformation.None
    )
    return value
}

@Composable
fun select(label: String, choices: Map<String, String>, initial: String): String {
    var current by remember(initial) { mutableStateOf(initial) }
    var expanded by remember { mutableStateOf(false) }
    Box {
        Tile(label, choices[current] ?: current, Icons.Rounded.ExpandMore) { expanded = true }
        DropdownMenu(expanded, { expanded = false }) {
            choices.forEach { (value, name) ->
                DropdownMenuItem(text = { Text(name) }, onClick = { current = value; expanded = false })
            }
        }
    }
    return current
}

@Composable
fun Login(m: Workspace) {
    Brand()
    val step = m.challenge
    BackHandler(enabled = step != null && !m.busy) {
        m.challenge = null
        m.message = ""
    }
    if (step != null) {
        Heading("Check your email")
        val email = step.str("email")
        Note("Enter the six-digit code sent to $email.")
        val code = field("Email code", type = KeyboardType.NumberPassword, limit = 6)
        val request = json("email" to email, "purpose" to step.str("purpose"))
        Action("Verify code", !m.busy && code.matches(Regex("[0-9]{6}"))) {
            m.login("verify-otp", request.put("code", code))
        }
        TextButton(enabled = !m.busy, onClick = { m.login("resend-otp", request) }) { Text("Resend code") }
        TextButton(enabled = !m.busy, onClick = { m.challenge = null; m.message = "" }) { Text("Change email") }
        return
    }
    var register by remember { mutableStateOf(false) }
    Text(if (register) "Create account" else "Welcome back", fontSize = 32.sp, fontWeight = FontWeight.Bold)
    val activity = androidx.activity.compose.LocalActivity.current
    val googleState = remember(activity) {
        activity?.let { googleSignInStatus(it) } ?: GoogleSignInState.NOT_CONFIGURED
    }
    if (activity != null && googleState == GoogleSignInState.READY) {
        OutlinedButton(
            onClick = { m.google { googleLogin(activity) } },
            enabled = !m.busy,
            shape = RoundedCornerShape(14.dp),
            modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
        ) {
            Text("Continue with Google")
        }
    }
    if (!register && googleState != GoogleSignInState.READY) {
        Note(if (googleState == GoogleSignInState.SIGNATURE_MISMATCH)
            "This app signature is not registered for Google sign-in."
        else "Google sign-in is unavailable in this build.")
        Note("Used Google on the website? Enter the same email and request a code to open your existing workspace.")
    }
    key(register) {
        val name = if (register) field("Full name", limit = 200) else ""
        val email = field("Email", type = KeyboardType.Email, limit = 254).trim()
        val password = field(
            if (register) "Password (10+ characters)" else "Password",
            type = KeyboardType.Password,
            limit = 200
        )
        Action(
            if (register) "Create account" else "Sign in",
            !m.busy && email.isNotBlank() && password.isNotEmpty() &&
                (!register || (name.isNotBlank() && password.length >= 10))
        ) {
            val payload = json("email" to email, "password" to password)
            if (register) m.login("signup", payload.put("full_name", name.trim()))
            else m.login("login", payload)
        }
        if (!register) {
            OutlinedButton(
                onClick = { m.login("request-otp", json("email" to email)) },
                enabled = !m.busy && email.isNotBlank(),
                shape = RoundedCornerShape(14.dp),
                modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
            ) {
                Text("Email me a sign-in code")
            }
        }
    }
    TextButton(enabled = !m.busy, onClick = { register = !register; m.message = "" }) {
        Text(if (register) "I already have an account" else "Create an account")
    }
}

@Composable
fun Setup(m: Workspace) {
    Brand()
    Heading("Create your workspace")
    val name = field("Business name", limit = 200)
    val slug = field("Workspace ID", limit = 100).trim().lowercase()
    Note("Use lowercase letters, numbers and hyphens.")
    val zone = field("Time zone", java.time.ZoneId.systemDefault().id)
    Action("Create workspace", !m.busy && name.isNotBlank() && slug.matches(Regex("[a-z0-9][a-z0-9-]*[a-z0-9]"))) {
        m.setup(json("name" to name.trim(), "slug" to slug, "timezone" to zone))
    }
    TextButton(onClick = { m.logout() }) { Text("Sign out") }
}
