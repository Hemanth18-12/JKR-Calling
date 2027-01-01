package ai.jkr.calling

import android.media.MediaDataSource
import android.media.MediaPlayer
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalView
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import androidx.lifecycle.findViewTreeLifecycleOwner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import org.json.JSONObject

// Keep the authenticated archive in memory. Never send its URL or cookies to a second app.
private class RecordingData(private val bytes: ByteArray) : MediaDataSource() {
    override fun getSize(): Long = bytes.size.toLong()

    @Synchronized
    override fun readAt(position: Long, buffer: ByteArray, offset: Int, size: Int): Int {
        if (position < 0 || position >= bytes.size) return -1
        val count = minOf(size, bytes.size - position.toInt())
        bytes.copyInto(buffer, offset, position.toInt(), position.toInt() + count)
        return count
    }

    @Synchronized
    override fun close() { bytes.fill(0) }
}

@Composable
internal fun CallRecording(m: Workspace, call: JSONObject) {
    if (call.optBoolean("is_mock") || call.str("recording_url").isEmpty()) {
        Note(if (call.optBoolean("is_mock")) "Simulation · no phone recording" else "No archived recording available.")
        return
    }
    val api = m.api as? Api ?: return
    val callId = call.str("call_id")
    val workspace = m.workspace
    val scope = rememberCoroutineScope()
    val owner = LocalView.current.findViewTreeLifecycleOwner()
    var player by remember { mutableStateOf<MediaPlayer?>(null) }
    var download by remember { mutableStateOf<Job?>(null) }
    var playing by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }

    fun stop() {
        download?.cancel()
        download = null
        val previous = player
        player = null
        previous?.release()
        playing = false
        loading = false
    }

    DisposableEffect(owner, callId, workspace) {
        val observer = LifecycleEventObserver { _, event -> if (event == Lifecycle.Event.ON_PAUSE) stop() }
        owner?.lifecycle?.addObserver(observer)
        onDispose {
            owner?.lifecycle?.removeObserver(observer)
            stop()
        }
    }
    OutlinedButton(enabled = !loading, onClick = {
        error = ""
        if (playing) {
            stop()
        } else {
            loading = true
            download = scope.launch {
                try {
                    val bytes = api.recording(callId, workspace)
                    val current = MediaPlayer()
                    player = current
                    current.setOnPreparedListener {
                        if (player === it) {
                            loading = false
                            playing = true
                            it.start()
                        }
                    }
                    current.setOnErrorListener { failed, _, _ ->
                        if (player === failed) {
                            stop()
                            error = "This recording could not be played."
                        }
                        true
                    }
                    current.setOnCompletionListener { if (player === it) stop() }
                    current.setDataSource(RecordingData(bytes))
                    current.prepareAsync()
                } catch (e: CancellationException) {
                    throw e
                } catch (e: Exception) {
                    error = (e as? ApiError)?.message ?: "Recording unavailable. Check your connection and retry."
                    stop()
                }
            }
        }
    }) {
        Text(when { loading -> "Loading recording…" ; playing -> "Stop playback" ; else -> "Play recording" })
    }
    if (error.isNotEmpty()) Note(error)
}
