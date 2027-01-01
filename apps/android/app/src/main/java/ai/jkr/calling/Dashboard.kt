package ai.jkr.calling

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

@Composable
fun Dashboard(m: Workspace) {
    val agents = m.data.rows("items")
    val ready = agents.filter { it.str("published_version_id").isNotBlank() }
    val accent = Color(0xFF65E7F0)
    val wallet = m.wallet
    Column(
        Modifier.fillMaxWidth().clip(Shape)
            .background(Brush.linearGradient(listOf(Color(0xFF0E2339), Color(0xFF112E42), Color(0xFF111D33))))
            .border(1.dp, accent.copy(alpha = .2f), Shape)
            .clickable { m.go(Page.Wallet) }.padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Available calling time", Modifier.weight(1f), color = Color(0xFFCEDFEB))
            Icon(Icons.Rounded.ArrowOutward, "Open wallet", tint = accent, modifier = Modifier.size(20.dp))
        }
        if (wallet == null) {
            Text(when (m.walletState) {
                WalletState.Forbidden -> "Restricted by role"
                WalletState.Loading -> "Loading balance…"
                else -> "Balance unavailable"
            }, style = MaterialTheme.typography.titleLarge, color = Color.White)
        } else {
            Text(seconds(wallet.availableSeconds), style = MaterialTheme.typography.headlineLarge, color = Color.White)
            VoiceRibbon(Modifier.fillMaxWidth().height(48.dp), accent)
            HorizontalDivider(color = Color.White.copy(.18f))
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                listOf(
                    "Paid balance" to "${formatCoins(wallet.balanceCoins)} coins",
                    "Free trial" to seconds(wallet.trialSecondsRemaining)
                ).forEach { (label, value) ->
                    Column(Modifier.weight(1f)) {
                        Text(label, style = MaterialTheme.typography.labelSmall, color = Color(0xFFC1D2E1))
                        Text(value, color = Color.White, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }
    }
    if (!m.data.has("items")) {
        Tile("Agents unavailable", "Tap to retry", Icons.Rounded.Refresh) { m.refresh() }
    } else if (ready.isEmpty()) {
        Heading(if (agents.isEmpty()) "Create your first agent" else "Finish setting up your agent")
        Note("Add your business details, choose a voice and publish a version to test it.")
        Action(if (agents.isEmpty()) "Create agent" else "Open drafts") {
            m.go(if (agents.isEmpty()) Page.Create else Page.Agents)
        }
    } else {
        Row(verticalAlignment = Alignment.CenterVertically, modifier = Modifier.fillMaxWidth()) {
            Heading("Test Lab")
            Spacer(Modifier.weight(1f))
            TextButton(onClick = { m.go(Page.Agents) }) { Text("All agents") }
        }
        ready.take(3).forEach { agent ->
            Tile(agent.str("name"), agent.str("business_identity", "Open Test Lab"), Icons.Rounded.GraphicEq) {
                m.go(Page.Lab, agent)
            }
        }
    }
    Heading("Workspace")
    val shortcuts = listOf(
        Triple(Page.Contacts, "Contacts", Icons.Rounded.People),
        Triple(Page.Campaigns, "Campaigns", Icons.Rounded.Campaign),
        Triple(Page.Knowledge, "Knowledge", Icons.Rounded.MenuBook),
        Triple(Page.Analytics, "Analytics", Icons.Rounded.Insights),
        Triple(Page.BuyCoins, "Buy coins", Icons.Rounded.AddCard),
        Triple(Page.LiveCalls, "Live calls", Icons.Rounded.PhoneInTalk)
    )
    BoxWithConstraints(Modifier.fillMaxWidth()) {
        val columns = when {
            maxWidth >= 560.dp -> 3
            maxWidth >= 272.dp -> 2
            else -> 1
        }
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            shortcuts.chunked(columns).forEach { group ->
                Row(Modifier.height(IntrinsicSize.Max), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    group.forEach { (page, label, icon) ->
                        Column(
                            Modifier.weight(1f).fillMaxHeight().clip(Shape)
                                .background(Panel.copy(.9f)).border(1.dp, MaterialTheme.colorScheme.outlineVariant, Shape)
                                .clickable { m.go(page) }.padding(16.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Icon(icon, null, tint = Gold)
                            Text(label, fontWeight = FontWeight.Medium)
                        }
                    }
                }
            }
        }
    }
}
