package ai.jkr.calling

import android.app.Application
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

private class Fake(val balance: Int = 120) : Backend {
    var requests = 0
    override suspend fun signedIn() = true
    override suspend fun clear() = Unit
    override suspend fun request(path: String, method: String, body: JSONObject?, workspace: String): JSONObject {
        if (method != "GET") {
            requests++
            error("Unexpected write")
        }
        if (path == "/auth/me") return json("memberships" to JSONArray().put(
            json("workspace_id" to "w","workspace_name" to "Sample clinic")))
        require(workspace == "w")
        return when (path) {
            "/coins/wallet" -> json("available_seconds" to balance)
            "/follow-ups" -> json("items" to JSONArray().put(json("id" to "task","status" to "pending",
                "contact_name" to "Sample caller","call_session_id" to "c","channel" to "phone")))
            "/agents" -> json("items" to JSONArray().put(json("id" to "a","name" to "Priya",
                "published_version_id" to "v","primary_language" to "te-en-IN")))
            "/live-call/destinations" -> json("enabled" to true, "can_send" to true,
                "items" to JSONArray().put(json("id" to "n","state" to "verified","masked" to "•••0123")))
            "/calls" -> json("items" to JSONArray().put(json("call_id" to "c","contact_name" to "Sample caller")))
            "/calls/c" -> json("call_id" to "c",
                "latency_metrics" to JSONArray().put(json("stage" to "speech_end_to_media","duration_ms" to 1520)),
                "voice_timings" to JSONArray().put(json("turn" to "Turn one",
                    "stages" to json("stt_stream_finalize" to JSONArray().put(467)))) ,"turns" to JSONArray().put(
                json("speaker" to "customer","text" to "రేపు appointment ఉందా?")))
            else -> error("Unexpected path")
        }
    }
}

class NativeTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()
    @Test fun labRequiresConsentAndConfirmation() {
        val fake = Fake()
        val m = Workspace(compose.activity.application,fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.onNodeWithText("Priya").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").assertIsNotEnabled()
        compose.onNodeWithText("I have permission to place this test call.").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").performScrollTo().performClick()
        compose.onNodeWithText("Cancel").performClick()
        compose.runOnIdle { assertEquals(0,fake.requests) }
    }
    @Test fun zeroBalanceBlocksDialing() {
        val fake = Fake(0)
        val m = Workspace(compose.activity.application,fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.onNodeWithText("Priya").performScrollTo().performClick()
        compose.onNodeWithText("I have permission to place this test call.").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").assertIsNotEnabled()
        compose.onNodeWithText("Try a text simulation").assertIsEnabled()
        compose.runOnIdle { assertEquals(0,fake.requests) }
    }
    @Test fun followUpLinksBackWithoutWriting() {
        val fake = Fake()
        val m = Workspace(compose.activity.application,fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null); m.go(Page.FollowUps) }
        compose.onNodeWithText("View conversation").performScrollTo().performClick()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Mark complete").performScrollTo().performClick()
        compose.onNodeWithText("Cancel").performClick()
        compose.runOnIdle { assertEquals(0,fake.requests) }
    }
    @Test fun googleCancelMakesNoRequests() {
        val fake = Fake()
        val m = Workspace(compose.activity.application,fake)
        compose.runOnIdle { m.google { null } }
        compose.runOnIdle { assertEquals(0,fake.requests); assertFalse(m.busy) }
    }
    @Test fun transcriptAndBack() {
        val m = Workspace(compose.activity.application,Fake())
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start("ai.jkr.calling.calls") }
        compose.onNodeWithText("Sample caller").performClick()
        compose.onNodeWithText("రేపు appointment ఉందా?").assertExists()
        compose.onNodeWithText("1520 ms").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Turn one",substring = true).performScrollTo().performClick()
        compose.onNodeWithText("467 ms").performScrollTo().assertIsDisplayed()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Sample caller").assertExists()
    }
}

class LaunchTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    @Test fun launchesNativeSignIn() {
        compose.waitUntil(15000) { compose.onAllNodesWithText("Welcome back").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("Create an account").performScrollTo().performClick()
        compose.onNodeWithText("Full name").assertExists()
    }
}
