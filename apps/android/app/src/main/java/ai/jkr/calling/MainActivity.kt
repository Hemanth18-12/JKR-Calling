package ai.jkr.calling

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.core.view.WindowCompat
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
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
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.*
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel

val Shape = RoundedCornerShape(16.dp)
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
            val prefs = remember { getSharedPreferences("welcome", MODE_PRIVATE) }
            var showTour by remember { mutableStateOf(!prefs.getBoolean("seen", false)) }
            fun finishTour() {
                prefs.edit().putBoolean("seen", true).apply()
                showTour = false
            }
            LaunchedEffect(model.starting, model.page) {
                if (!model.starting && model.page != Page.Login && showTour) finishTour()
            }
            val entry = model.page == Page.Login || model.page == Page.Setup
            val dark = entry || isSystemInDarkTheme()
            SideEffect {
                val bars = WindowCompat.getInsetsController(window, window.decorView)
                bars.isAppearanceLightStatusBars = !dark
                bars.isAppearanceLightNavigationBars = !dark
            }
            PremiumTheme(forceNight = entry) {
                if (showTour && !model.starting && model.page == Page.Login) WelcomeTour(::finishTour)
                else App(model)
            }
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
    val ambient = Gold.copy(alpha = .08f)
    val base = MaterialTheme.colorScheme.background
    val compactNav = LocalDensity.current.fontScale > 1.3f
    Scaffold(modifier = Modifier.imePadding().drawBehind {
        drawRect(base)
        drawRect(Brush.radialGradient(listOf(ambient, Color.Transparent),
            center = Offset(size.width * .88f, 0f), radius = size.width * 1.2f))
    }, containerColor = Color.Transparent, contentColor = MaterialTheme.colorScheme.onBackground, bottomBar = {
        if (signed && main) NavigationBar(containerColor = Panel.copy(.94f), tonalElevation = 0.dp) {
            tabs.forEach { (page, label, icon) ->
                NavigationBarItem(
                    m.page == page,
                    { m.go(page) },
                    { Icon(icon, if (compactNav) label else null) },
                    label = if (compactNav) null else { { Text(label, maxLines = 1) } },
                    colors = NavigationBarItemDefaults.colors(
                        selectedTextColor = Gold, unselectedTextColor = Muted,
                        selectedIconColor = MaterialTheme.colorScheme.onSecondaryContainer,
                        unselectedIconColor = Muted
                    ),
                    enabled = !m.busy
                )
            }
        }
    }) { padding ->
        Column(Modifier.padding(padding).fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            if (signed) Row(
                Modifier.widthIn(max = 688.dp).fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                if (!main) {
                    IconButton(onClick = { m.back() }, modifier = Modifier.size(48.dp)) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Back")
                    }
                } else if (!compactNav) Wave(sizeDp = 32)
                Text(
                    m.name,
                    modifier = Modifier.weight(1f).padding(horizontal = 8.dp),
                    style = MaterialTheme.typography.titleSmall,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis
                )
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(4.dp)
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
                        modifier = Modifier.size(48.dp)
                    ) {
                        Icon(Icons.Rounded.Refresh, "Refresh", modifier = Modifier.size(20.dp))
                    }
                }
            }
            if (m.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (m.message.isNotBlank()) Surface(
                color = Panel, shape = Shape,
                modifier = Modifier.widthIn(max = 688.dp).fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
                    .semantics { liveRegion = LiveRegionMode.Polite }
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(m.message, Modifier.weight(1f).padding(12.dp), color = Gold, fontSize = 14.sp)
                    IconButton(onClick = { m.message = "" }) { Icon(Icons.Rounded.Close, "Dismiss") }
                }
            }
            key(m.revision) {
                Column(
                    Modifier.widthIn(max = if (signed) 688.dp else 464.dp).fillMaxSize()
                        .verticalScroll(rememberScrollState()).padding(16.dp, 8.dp),
                    verticalArrangement = Arrangement.spacedBy(16.dp)
                ) {
                    if (signed) Text(m.page.title, style = MaterialTheme.typography.headlineLarge)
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
                        m.page == Page.Home -> Dashboard(m)
                        m.page in featurePages -> Features(m)
                        m.page in listOf(
                            Page.Agents, Page.Create, Page.Agent, Page.Business, Page.Incoming,
                            Page.Voice, Page.Persona, Page.AgentTools, Page.AgentKnowledge
                        ) -> Agents(m)
                        m.page == Page.Lab -> TestLab(m)
                        else -> Operations(m)
                    }
                    Spacer(Modifier.height(24.dp))
                }
            }
        }
    }
}

@Composable
fun Wave(sizeDp: Int = 40) {
    val stroke = Ink
    Canvas(Modifier.size(sizeDp.dp).background(Gold, RoundedCornerShape((sizeDp * 0.32f).dp)).padding((sizeDp * 0.2f).dp)) {
        listOf(.27f, .59f, 1f, .68f, .45f, .23f).forEachIndexed { i, v ->
            val x = size.width * (i + .5f) / 6
            drawLine(
                stroke,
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
    Spacer(Modifier.height(8.dp))
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Wave()
        Text("JKR Calling", fontWeight = FontWeight.Bold, fontSize = 20.sp)
    }
    VoiceRibbon(Modifier.fillMaxWidth().height(56.dp), Gold)
}

@Composable
fun Heading(title: String) = Text(title, fontWeight = FontWeight.SemiBold, fontSize = 20.sp)

@Composable
fun Note(text: String) = Text(text, color = Muted, fontSize = 14.sp, lineHeight = 20.sp)

@Composable
fun Action(label: String, enabled: Boolean = true, click: () -> Unit) {
    Button(
        onClick = click, enabled = enabled, shape = RoundedCornerShape(12.dp),
        modifier = Modifier.fillMaxWidth().heightIn(min = 56.dp)
    ) {
        Text(label, fontWeight = FontWeight.Bold, fontSize = 14.sp)
    }
}

@Composable
fun Tile(title: String, subtitle: String, icon: ImageVector, click: (() -> Unit)? = null) {
    Row(
        Modifier.fillMaxWidth().clip(Shape)
            .background(Panel.copy(.9f)).border(1.dp, MaterialTheme.colorScheme.outlineVariant, Shape)
            .then(if (click == null) Modifier else Modifier.clickable(onClick = click))
            .padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(16.dp)
    ) {
        Box(Modifier.size(40.dp).background(Gold.copy(.10f), CircleShape), contentAlignment = Alignment.Center) {
            Icon(icon, null, tint = Gold, modifier = Modifier.size(20.dp))
        }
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
    var passwordVisible by remember { mutableStateOf(false) }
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
        shape = RoundedCornerShape(12.dp),
        keyboardOptions = KeyboardOptions(keyboardType = type, capitalization = capitalization),
        trailingIcon = if (type == KeyboardType.Password) {
            {
                IconButton(onClick = { passwordVisible = !passwordVisible }) {
                    Icon(
                        if (passwordVisible) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                        if (passwordVisible) "Hide password" else "Show password"
                    )
                }
            }
        } else null,
        visualTransformation = if (!passwordVisible && (type == KeyboardType.Password || type == KeyboardType.NumberPassword))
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
    var register by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf(false) }
    BackHandler(enabled = register && !m.busy) { register = false; m.message = "" }
    Text(if (register) "Create account" else "Welcome back", fontSize = 32.sp, fontWeight = FontWeight.Bold)
    TextButton(enabled = !m.busy, onClick = { register = !register; m.message = "" }) {
        Text(if (register) "I already have an account" else "Create an account")
    }
    val activity = androidx.activity.compose.LocalActivity.current
    val googleState = remember(activity) {
        activity?.let { googleSignInStatus(it) } ?: GoogleSignInState.NOT_CONFIGURED
    }
    if (activity != null && googleState == GoogleSignInState.READY) {
        OutlinedButton(
            onClick = { m.google { googleLogin(activity) } },
            enabled = !m.busy,
            shape = RoundedCornerShape(12.dp),
            modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
        ) {
            Text("Continue with Google")
        }
    }
    if (!register && googleState != GoogleSignInState.READY) {
        Note(if (googleState == GoogleSignInState.SIGNATURE_MISMATCH)
            "This build’s signature isn’t registered with Google. Request a code at your existing email."
        else "Used Google on the website? Request a code at the same email to open your workspace.")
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
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.fillMaxWidth().heightIn(min = 52.dp)
            ) {
                Text("Email me a sign-in code")
            }
        }
    }

}

@Composable
fun Setup(m: Workspace) {
    Brand()
    Heading("Create your workspace")
    val name = field("Business name", limit = 200)
    val slug = field("Workspace ID", limit = 100).trim().lowercase()
    Note("Use lowercase letters, numbers and hyphens.")
    val zone = field("Time zone", java.time.ZoneId.systemDefault().id).trim()
    val validZone = remember(zone) { runCatching { java.time.ZoneId.of(zone) }.isSuccess }
    if (!validZone) Note("Enter a time zone such as Asia/Kolkata.")
    Action("Create workspace", !m.busy && validZone && name.isNotBlank() && slug.matches(Regex("[a-z0-9][a-z0-9-]*[a-z0-9]"))) {
        m.setup(json("name" to name.trim(), "slug" to slug, "timezone" to zone))
    }
    TextButton(onClick = { m.logout() }) { Text("Sign out") }
}
