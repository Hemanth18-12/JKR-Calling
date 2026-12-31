package ai.jkr.calling

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import org.json.JSONObject
import kotlin.math.roundToLong

private val stageNames = linkedMapOf(
    "answer_to_first_media" to "Greeting",
    "speech_end_to_media" to "Speech end to first audio sent",
    "speech_end_to_commit" to "Speech endpoint detection",
    "turn_to_first_media" to "Committed turn to first audio sent",
    "twilio_recording_fetch" to "Recording retrieval",
    "stt_stream_finalize" to "Recognition finalization",
    "stt_transcribe" to "Speech recognition",
    "llm_ttft" to "First token",
    "engine_llm_ttft" to "Engine first token",
    "engine_generation" to "Reply generation",
    "tts_stream_first_audio" to "First synthesized audio",
    "tts_synthesize" to "Speech synthesis",
    "turn_total_backend" to "Backend turn total"
)

private val inputs = mapOf(
    "recognized" to "Customer speech recognized",
    "silence" to "No speech detected",
    "unrecognized" to "Audio received without a transcript",
    "recording_missing" to "Recording missing",
    "recording_fetch_failed" to "Recording could not be retrieved",
    "audio_invalid" to "Audio decoding failed",
    "stt_failed" to "Speech recognition failed",
    "turn_processing_failed" to "Reply processing failed or timed out"
)

fun timingMeans(call: JSONObject, simulated: Boolean): Map<String,Long> =
    call.rows("latency_metrics").filter {
        (call.optBoolean("is_mock") || it.optBoolean("is_simulated")) == simulated
    }.mapNotNull { row ->
        val ms = (row.opt("duration_ms") as? Number)?.toDouble() ?: return@mapNotNull null
        val stage = row.str("stage")
        if (stage.isBlank() || !ms.isFinite() || ms < 0) null else stage to ms
    }.groupBy({ it.first },{ it.second }).mapValues { it.value.average().roundToLong() }

@Composable
private fun TimingRow(stage: String, value: String) {
    Row(Modifier.fillMaxWidth(),horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(stageNames[stage] ?: stage.replace('_',' '),Modifier.weight(1f),color = Muted)
        Text(value,fontWeight = FontWeight.SemiBold,modifier = Modifier.widthIn(max = 128.dp))
    }
}

@Composable
fun Diagnostics(call: JSONObject) {
    val attempts = call.rows("audio_input_diagnostics")
    if (attempts.isNotEmpty()) Heading("Listening")
    attempts.forEach { d ->
        val status = d.str("status")
        val label = inputs[status] ?: "Unknown input event"
        val detail = listOf(label,d.str("language_code"),d.str("provider_http_status").let {
            if (it.isBlank()) "" else "HTTP $it"
        }).filter(String::isNotBlank)
        Text(detail.joinToString(" · "),color = if (status == "recognized") Mint else Gold)
    }
    Heading("Response timing")
    Note("Backend averages in milliseconds. The phone may play audio later. Stages can overlap.")
    val turns = call.rows("voice_timings")
    for (simulated in listOf(false,true)) {
        val means = timingMeans(call,simulated)
        if (means.isEmpty() && (simulated || call.optBoolean("is_mock"))) continue
        Text(if (simulated) "Simulated" else "Measured backend",fontWeight = FontWeight.Bold)
        if (!simulated && !means.containsKey("speech_end_to_media")) {
            TimingRow("speech_end_to_media","Not measured")
        }
        (stageNames.keys + means.keys).forEach { stage ->
            means[stage]?.let { TimingRow(stage,"$it ms") }
        }
    }
    turns.forEachIndexed { i, turn ->
        var expanded by remember { mutableStateOf(false) }
        TextButton(onClick = { expanded = !expanded }) {
            Text(turn.str("turn","Turn ${i + 1}") + if (expanded) "  −" else "  +")
        }
        if (expanded) {
            val stages = turn.optJSONObject("stages") ?: JSONObject()
            stages.keys().forEach { stage ->
                val values = stages.optJSONArray(stage)
                val samples = (0 until (values?.length() ?: 0)).mapNotNull { n ->
                    (values?.opt(n) as? Number)?.toLong()?.takeIf { it >= 0 }
                }
                if (samples.isNotEmpty()) TimingRow(stage,samples.joinToString() + " ms")
            }
        }
    }
}
