package ai.jkr.calling

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.util.Locale

fun userInitials(fullName: String, email: String): String {
    val cleanParts = fullName.trim()
        .split(Regex("\\s+"))
        .map { part -> part.firstOrNull { it.isLetterOrDigit() } }
        .filterNotNull()
    return when {
        cleanParts.size >= 2 -> "${cleanParts.first()}${cleanParts.last()}".uppercase(Locale.ROOT)
        cleanParts.size == 1 -> cleanParts.first().toString().uppercase(Locale.ROOT)
        else -> email.trim().firstOrNull { it.isLetterOrDigit() }?.toString()?.uppercase(Locale.ROOT) ?: "J"
    }
}

fun formatRoleKey(roleKey: String): String = when (roleKey.lowercase(Locale.ROOT)) {
    "platform_super_admin" -> "Platform Admin"
    "jkr_admin" -> "JKR Admin"
    "workspace_owner" -> "Workspace Owner"
    "workspace_admin" -> "Workspace Admin"
    "campaign_manager" -> "Campaign Manager"
    "sales_manager" -> "Sales Manager"
    "agent_operator" -> "Agent Operator"
    "analyst" -> "Analyst"
    "viewer" -> "Viewer"
    "" -> "Member"
    else -> roleKey.replace('_', ' ').replaceFirstChar { it.uppercase() }
}

@Composable
fun ProfileAvatarButton(
    fullName: String,
    email: String,
    selected: Boolean = false,
    onClick: () -> Unit
) {
    val initials = remember(fullName, email) { userInitials(fullName, email) }
    Box(
        modifier = Modifier
            .size(48.dp)
            .clip(CircleShape)
            .background(if (selected) Gold else Gold.copy(alpha = 0.16f))
            .border(1.5.dp, if (selected) Gold else Gold.copy(alpha = 0.55f), CircleShape)
            .semantics { contentDescription = "Profile" }
            .clickable(role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Text(
            text = initials,
            color = if (selected) Ink else Gold,
            fontSize = 12.sp,
            fontWeight = FontWeight.Bold,
            maxLines = 1
        )
    }
}

@Composable
fun DeletionConfirmDialogButton(
    enabled: Boolean,
    onConfirm: () -> Unit
) {
    var open by remember { mutableStateOf(false) }
    var typed by remember { mutableStateOf("") }
    OutlinedButton(
        enabled = enabled,
        onClick = { typed = ""; open = true },
        shape = RoundedCornerShape(16.dp),
        border = BorderStroke(1.dp, Coral.copy(alpha = 0.55f)),
        colors = ButtonDefaults.outlinedButtonColors(contentColor = Coral),
        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
    ) {
        Icon(Icons.Rounded.DeleteForever, null, modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(8.dp))
        Text("Request account deletion", fontWeight = FontWeight.SemiBold)
    }
    if (open) {
        AlertDialog(
            onDismissRequest = { open = false },
            title = { Text("Request account deletion") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        "This queues your account for manual deletion review. Shared business records, call logs, and billing records may be retained where required.",
                        color = Muted,
                        fontSize = 14.sp
                    )
                    OutlinedTextField(
                        value = typed,
                        onValueChange = { if (it.length <= 16) typed = it },
                        label = { Text("Type DELETE to confirm") },
                        singleLine = true,
                        shape = RoundedCornerShape(12.dp),
                        modifier = Modifier.fillMaxWidth()
                    )
                }
            },
            confirmButton = {
                TextButton(
                    enabled = enabled && typed.trim() == "DELETE",
                    onClick = { open = false; onConfirm() }
                ) {
                    Text("Submit request", color = if (typed.trim() == "DELETE") Coral else Muted)
                }
            },
            dismissButton = {
                TextButton(onClick = { open = false }) { Text("Cancel") }
            }
        )
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ProfileScreen(m: Workspace) {
    val user = m.me.optJSONObject("user")
    val fullName = user?.str("full_name", "JKR User") ?: "JKR User"
    val email = user?.str("email").orEmpty()
    val phone = user?.str("phone").orEmpty()
    val createdAt = user?.str("created_at").orEmpty()
    val isSuperAdmin = user?.optBoolean("is_platform_super_admin") == true
    val emailVerified = if (user?.has("email_verified") == true && !user.isNull("email_verified")) {
        user.optBoolean("email_verified")
    } else null
    val authProvider = user?.str("auth_provider").orEmpty()
    val roleLabel = formatRoleKey(m.activeRoleKey)
    val initials = remember(fullName, email) { userInitials(fullName, email) }

    // Identity hero card
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape)
            .border(1.dp, Gold.copy(alpha = 0.25f), Shape)
            .padding(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Box(
            Modifier.size(68.dp).clip(CircleShape)
                .background(Gold.copy(alpha = 0.18f))
                .border(2.dp, Gold, CircleShape),
            contentAlignment = Alignment.Center
        ) {
            Text(initials, color = Gold, fontSize = 20.sp, fontWeight = FontWeight.Bold)
        }
        Text(fullName, fontSize = 20.sp, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (email.isNotBlank()) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Icon(Icons.Rounded.Email, null, tint = Muted, modifier = Modifier.size(16.dp))
                Text(email, color = Muted, fontSize = 14.sp)
            }
        }
        if (phone.isNotBlank()) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Icon(Icons.Rounded.Phone, null, tint = Muted, modifier = Modifier.size(16.dp))
                Text(phone, color = Muted, fontSize = 14.sp)
            }
        }
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally),
            verticalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            Surface(
                shape = RoundedCornerShape(50),
                color = Gold.copy(alpha = 0.15f),
                border = BorderStroke(1.dp, Gold.copy(alpha = 0.45f))
            ) {
                Text(roleLabel, color = Gold, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(10.dp, 4.dp))
            }
            if (isSuperAdmin) {
                Surface(
                    shape = RoundedCornerShape(50),
                    color = Mint.copy(alpha = 0.14f),
                    border = BorderStroke(1.dp, Mint.copy(alpha = 0.45f))
                ) {
                    Text("Platform Admin", color = Mint, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(10.dp, 4.dp))
                }
            }
            if (emailVerified == true) {
                Surface(
                    shape = RoundedCornerShape(50),
                    color = Mint.copy(alpha = 0.14f),
                    border = BorderStroke(1.dp, Mint.copy(alpha = 0.45f))
                ) {
                    Text("Verified", color = Mint, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(10.dp, 4.dp))
                }
            }
        }
        val metaLines = listOfNotNull(
            authProvider.takeIf { it.isNotBlank() }?.let { "Signed in with ${it.replaceFirstChar { c -> c.uppercase() }}" },
            createdAt.takeIf { it.isNotBlank() }?.let { "Member since ${displayDate(it)}" }
        )
        if (metaLines.isNotEmpty()) Note(metaLines.joinToString(" · "))
        Note("Account details are managed by your JKR login. Active workspace: ${m.name}.")
    }

    // Wallet quick summary card
    Heading("Coins & wallet")
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape)
            .border(1.dp, MaterialTheme.colorScheme.outlineVariant, Shape)
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        when (val ws = m.walletState) {
            is WalletState.Ready -> {
                val w = ws.wallet
                FlowRow(
                    Modifier.fillMaxWidth(),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Icon(Icons.Rounded.MonetizationOn, null, tint = Gold, modifier = Modifier.size(26.dp))
                        Column {
                            Text("${formatCoins(w.balanceCoins)} coins", fontSize = 20.sp, fontWeight = FontWeight.Bold)
                            Text("Available time: ${seconds(w.availableSeconds)}", color = Muted, fontSize = 12.sp)
                        }
                    }
                    if (w.trialSecondsRemaining > 0) {
                        Surface(
                            shape = RoundedCornerShape(50),
                            color = Mint.copy(alpha = 0.14f),
                            border = BorderStroke(1.dp, Mint.copy(alpha = 0.4f))
                        ) {
                            Text("${w.trialSecondsRemaining}s trial", color = Mint, fontSize = 12.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(10.dp, 4.dp))
                        }
                    }
                }
            }
            WalletState.Loading -> Note("Loading coin balance...")
            WalletState.Unavailable -> Note("Coin balance unavailable right now. Open Wallet to retry.")
            WalletState.Forbidden -> Note("Billing access requires Workspace Owner or Admin role.")
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(
                onClick = { m.openBuyCoins() },
                enabled = !m.busy,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
            ) {
                Icon(Icons.Rounded.AddCard, null, modifier = Modifier.size(16.dp))
                Spacer(Modifier.width(6.dp))
                Text("Buy coins", fontWeight = FontWeight.Bold)
            }
            OutlinedButton(
                onClick = { m.go(Page.Wallet) },
                enabled = !m.busy,
                shape = RoundedCornerShape(12.dp),
                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
            ) {
                Text("Open Wallet")
            }
        }
    }

    // Workspaces switcher
    Heading("Workspaces")
    val memberships = m.me.rows("memberships")
    if (memberships.isEmpty()) Note("No active workspaces found.")
    memberships.forEach { row ->
        val id = row.str("workspace_id")
        val active = id == m.workspace
        Tile(
            title = row.str("workspace_name"),
            subtitle = formatRoleKey(row.str("role_key")) + if (active) " · Active" else "",
            icon = if (active) Icons.Rounded.CheckCircle else Icons.Rounded.Business,
            click = if (active || m.busy) null else ({ m.switch(id) })
        )
    }

    // Privacy & App info
    Heading("Privacy & app info")
    Column(
        Modifier.fillMaxWidth().background(Panel, Shape).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        SummaryRow("App version", "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
        SummaryRow("Platform", "Native Android (Kotlin + Compose)")
        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
        Note("JKR Calling stores only an encrypted session cookie in Android Keystore. No phone, contacts, microphone, SMS, or broad storage permissions are required.")
    }

    // Account actions
    Heading("Account actions")
    val activity = androidx.activity.compose.LocalActivity.current
    if (activity != null && remember(activity) { canUseGoogle(activity) }) {
        Confirm(
            "Switch Google account",
            "Sign out of this account and open the Google account picker? Cancelling will leave you signed out.",
            !m.busy
        ) { m.switchGoogle { googleLogin(activity) } }
    }
    DeletionConfirmDialogButton(enabled = !m.busy) { m.requestDeletion() }
    Confirm(
        label = "Sign out",
        detail = "Sign out of JKR Calling on this device? Your saved session will be cleared.",
        enabled = !m.busy
    ) { m.logout() }
}
