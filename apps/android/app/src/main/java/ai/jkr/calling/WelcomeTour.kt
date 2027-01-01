package ai.jkr.calling

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.drawscope.*
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

private val steps = listOf(
    "Start with your business" to "Sign in with Google or create an account. Enter your business name to set up a workspace.",
    "Give your agent a voice" to "Open Agents and create an agent. Pick a voice and choose how it greets callers in Telugu, Hindi or English.",
    "Teach it the answers" to "Add your services, prices and opening hours in Knowledge. Start with the questions customers ask most.",
    "Try a conversation" to "Open Test Lab and type a customer question. Check the reply and adjust your agent before making a phone call.",
    "Review calls and visits" to "Open Calls to read conversations. Check Visits for booked appointments and upcoming dates."
)

@Composable
fun WelcomeTour(finish: () -> Unit) {
    val pager = rememberPagerState { steps.size }
    val scope = rememberCoroutineScope()
    val index = pager.currentPage
    fun move(delta: Int) {
        if (!pager.isScrollInProgress) scope.launch { pager.animateScrollToPage(index + delta) }
    }
    BackHandler(enabled = index > 0) { move(-1) }
    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.safeDrawingPadding().fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
            Row(Modifier.widthIn(max = 520.dp).fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Wave(32)
                Text("JKR Calling", Modifier.padding(start = 10.dp).weight(1f), fontWeight = FontWeight.Bold, fontSize = 17.sp)
                TextButton(onClick = finish) { Text("Skip") }
            }
            HorizontalPager(pager, Modifier.weight(1f).fillMaxWidth()) { i ->
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(24.dp),
                    horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                    TourImage(i)
                    Spacer(Modifier.height(24.dp))
                    Text("Step ${i + 1} of ${steps.size}", color = Gold, style = MaterialTheme.typography.labelLarge)
                    Text(steps[i].first, Modifier.padding(vertical = 12.dp).semantics { heading() },
                        style = MaterialTheme.typography.headlineLarge, textAlign = TextAlign.Center)
                    Text(steps[i].second, Modifier.widthIn(max = 380.dp), color = Muted, fontSize = 16.sp,
                        lineHeight = 25.sp, textAlign = TextAlign.Center)
                }
            }
            Row(Modifier.padding(vertical = 10.dp), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                repeat(steps.size) { i ->
                    Box(Modifier.size(if (index == i) 26.dp else 7.dp, 7.dp)
                        .background(if (index == i) Gold else PanelRaised, CircleShape))
                }
            }
            Row(Modifier.widthIn(max = 520.dp).fillMaxWidth().padding(20.dp, 12.dp),
                verticalAlignment = Alignment.CenterVertically) {
                if (index > 0) IconButton(onClick = { move(-1) }, modifier = Modifier.padding(end = 12.dp)) {
                    Icon(Icons.AutoMirrored.Rounded.ArrowBack, "Previous step")
                }
                if (index == steps.lastIndex) Action("Sign in or create an account", click = finish)
                else Action("Next", !pager.isScrollInProgress) { move(1) }
            }
        }
    }
}

// Original vector illustrations scale with the window and work offline.
@Composable
private fun TourImage(step: Int) {
    val gold = Gold
    val dark = Ink
    val paper = Color(0xFFF5F5F5)
    val slate = Color(0xFF27272A)
    Canvas(Modifier.widthIn(max = 340.dp).fillMaxWidth().aspectRatio(320f / 228)) {
        scale(size.width / 320f, pivot = Offset.Zero) {
            fun box(x: Int, y: Int, w: Int, h: Int, r: Int, color: Color) =
                drawRoundRect(color, Offset(x.toFloat(), y.toFloat()), Size(w.toFloat(), h.toFloat()), CornerRadius(r.toFloat()))
            fun circle(x: Int, y: Int, r: Int, color: Color) =
                drawCircle(color, r.toFloat(), Offset(x.toFloat(), y.toFloat()))
            fun line(x: Int, y: Int, xx: Int, yy: Int, color: Color, width: Float = 5f) =
                drawLine(color, Offset(x.toFloat(), y.toFloat()), Offset(xx.toFloat(), yy.toFloat()), width, StrokeCap.Round)
            fun check(x: Int, y: Int) {
                circle(x,y,28,dark)
                circle(x,y,24,gold)
                line(x-10,y,x-3,y+7,dark)
                line(x-3,y+7,x+11,y-8,dark)
            }
            val origin = Offset(160f,114f)
            drawCircle(Brush.radialGradient(listOf(gold.copy(.22f), Color.Transparent), origin, 114f),114f,origin)
            for (r in listOf(92f,112f)) drawCircle(gold.copy(.18f), r, origin, style = Stroke(1f))
            for ((x,y) in listOf(41 to 73, 265 to 43, 282 to 158)) {
                line(x-5,y,x+5,y,gold,2f)
                line(x,y-5,x,y+5,gold,2f)
            }
            when(step) {
                0 -> {
                    box(84,78,152,110,10,paper)
                    box(105,117,53,50,6,slate)
                    box(174,117,41,71,5,dark)
                    circle(183,154,3,gold)
                    box(72,47,176,38,10,gold)
                    repeat(6) { box(70+30*it,68,30,33,14,if(it%2==0) gold else Color(0xFFE9A511)) }
                    line(68,190,252,190,paper)
                    check(232,177)
                }
                1 -> {
                    box(68,83,184,61,22,gold)
                    box(87,50,146,129,51,paper)
                    box(98,66,124,98,40,dark)
                    listOf(18,42,63,32,48,20).forEachIndexed { i,h -> box(116+i*16,115-h/2,8,h,4,gold) }
                    line(244,117,244,159,gold)
                    line(244,159,212,185,gold)
                    box(177,177,41,16,8,gold)
                }
                2 -> {
                    rotate(-12f, origin) { box(88,44,134,155,14,gold) }
                    rotate(7f, origin) {
                        box(100,30,134,167,14,paper)
                        box(117,49,44,11,5,dark)
                        repeat(4) { i ->
                            box(117,81+i*24,12,12,4,Color(0xFFC89302))
                            box(139,83+i*24,if(i==3) 39 else 73,7,3,slate)
                        }
                    }
                    check(224,168)
                }
                3 -> {
                    box(62,43,157,76,22,paper)
                    box(62,81,23,48,6,paper)
                    line(86,70,190,70,slate,8f)
                    line(86,90,145,90,slate,8f)
                    box(113,107,150,83,24,dark)
                    box(118,112,140,73,20,gold)
                    box(232,156,26,39,6,gold)
                    repeat(3) { circle(165+it*23,148,7,dark) }
                }
                4 -> {
                    box(73,48,174,141,15,paper)
                    box(73,48,174,44,14,gold)
                    box(73,76,174,16,0,gold)
                    for(x in listOf(113,207)) line(x,35,x,63,slate,11f)
                    repeat(12) { i -> box(94+i%4*36,106+i/4*25,21,14,4,if(i==6) gold else slate) }
                    check(234,171)
                }
            }
        }
    }
}
