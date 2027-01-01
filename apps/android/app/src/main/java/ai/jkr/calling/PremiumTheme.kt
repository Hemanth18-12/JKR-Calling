package ai.jkr.calling

import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.PI
import kotlin.math.sin

// Existing screen components consume the same contrast pairs in both themes.
val Gold: Color @Composable get() = MaterialTheme.colorScheme.primary
val Ink: Color @Composable get() = MaterialTheme.colorScheme.onPrimary
val Panel: Color @Composable get() = MaterialTheme.colorScheme.surface
val Muted: Color @Composable get() = MaterialTheme.colorScheme.onSurfaceVariant
val Mint: Color @Composable get() = MaterialTheme.colorScheme.tertiary
val Amber: Color @Composable get() = MaterialTheme.colorScheme.secondary
val Coral: Color @Composable get() = MaterialTheme.colorScheme.error
val PanelRaised: Color @Composable get() = MaterialTheme.colorScheme.surfaceVariant

private val night = darkColorScheme(
    primary = Color(0xFF55E3EC), onPrimary = Color(0xFF002F36),
    secondary = Color(0xFFFFC978), tertiary = Color(0xFF76E0B7),
    background = Color(0xFF08101D), onBackground = Color(0xFFF3F6FC),
    surface = Color(0xFF121E2D), onSurface = Color(0xFFF3F6FC),
    surfaceVariant = Color(0xFF1B2D40), onSurfaceVariant = Color(0xFFB2C3D7),
    secondaryContainer = Color(0xFF164450), onSecondaryContainer = Color(0xFF8DF5FA),
    outline = Color(0xFF6D829B), outlineVariant = Color(0xFF304258),
    error = Color(0xFFFFA1AB)
)
private val day = lightColorScheme(
    primary = Color(0xFF006B77), onPrimary = Color.White,
    secondary = Color(0xFF925209), tertiary = Color(0xFF006844),
    background = Color(0xFFF1F5FA), onBackground = Color(0xFF111C2D),
    surface = Color.White, onSurface = Color(0xFF111C2D),
    surfaceVariant = Color(0xFFE4EDF3), onSurfaceVariant = Color(0xFF465970),
    secondaryContainer = Color(0xFFC1EFF1), onSecondaryContainer = Color(0xFF004B56),
    outline = Color(0xFF708299), outlineVariant = Color(0xFFC8D5E0),
    error = Color(0xFFB32440)
)
private val caption = TextStyle(fontSize = 12.sp, lineHeight = 16.sp, fontWeight = FontWeight.Medium)
private val body = TextStyle(fontSize = 14.sp, lineHeight = 20.sp)
private val section = TextStyle(fontSize = 20.sp, lineHeight = 28.sp, fontWeight = FontWeight.SemiBold)
private val headline = TextStyle(fontSize = 32.sp, lineHeight = 40.sp, fontWeight = FontWeight.Bold)
private val typeScale = Typography(
    displayLarge = headline, displayMedium = headline, displaySmall = headline,
    headlineLarge = headline, headlineMedium = headline, headlineSmall = section,
    titleLarge = section, titleMedium = section, titleSmall = body.copy(fontWeight = FontWeight.SemiBold),
    bodyLarge = body, bodyMedium = body, bodySmall = caption,
    labelLarge = body.copy(fontWeight = FontWeight.SemiBold), labelMedium = caption, labelSmall = caption
)

@Composable
fun PremiumTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) night else day, typography = typeScale, content = content)
}

/** Decorative phase curves. No microphone access or fabricated audio samples. */
@Composable
fun VoiceRibbon(modifier: Modifier, accent: Color) {
    val cycle = rememberInfiniteTransition(label = "Voice ribbon")
    val phase by cycle.animateFloat(
        0f, (PI * 2).toFloat(),
        infiniteRepeatable(tween(9400, easing = LinearEasing)), label = "Phase"
    )
    Canvas(modifier) {
        val width = size.width
        val height = size.height
        val light = Offset(width * .72f, height * .5f)
        val radius = width * .33f
        drawCircle(Brush.radialGradient(listOf(accent.copy(.2f), Color.Transparent), light, radius), radius, light)
        val brush = Brush.horizontalGradient(
            listOf(Color.Transparent, accent, Color(0xFF8D94F8), Color.Transparent)
        )
        val path = Path()
        for (strand in 0..12) {
            path.reset()
            for (step in 0..96) {
                val t = step / 96f
                val envelope = sin(PI * t).toFloat()
                val angle = t * 11f + strand * .19f + phase
                val y = height * (.5f + .44f * envelope * sin(angle))
                if (step == 0) path.moveTo(0f, y) else path.lineTo(width * t, y)
            }
            drawPath(path, brush, alpha = .26f + strand * .038f, style = Stroke(width = 1.dp.toPx()))
        }
    }
}
