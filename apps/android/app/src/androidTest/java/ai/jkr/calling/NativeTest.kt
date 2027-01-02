package ai.jkr.calling

import android.content.pm.ActivityInfo
import android.content.res.Configuration
import androidx.activity.ComponentActivity
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import kotlinx.coroutines.delay
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

private class Fake(
    val balance: Int = 120,
    val trialSeconds: Int = 60,
    val roleKey: String = "workspace_owner",
    val walletStatus: Int = 200,
    val topupStatus: Int = 200,
    val topupDelayMs: Long = 0L
) : Backend {
    var requests = 0
    var topupPosts = 0
    override suspend fun signedIn() = true
    override suspend fun clear() = Unit
    override suspend fun request(path: String, method: String, body: JSONObject?, workspace: String): JSONObject {
        if (method == "POST" && path == "/coins/topup-requests") {
            topupPosts++
            if (topupDelayMs > 0) delay(topupDelayMs)
            if (topupStatus != 200) throw ApiError(topupStatus, "Top-up rejected ($topupStatus).")
            return json(
                "id" to "topup-12345678",
                "request_code" to "JKR-99",
                "tier_id" to body!!.getString("tier_id"),
                "price_inr" to 250,
                "total_coins" to 850,
                "utr_reference" to body.getString("utr_reference"),
                "status" to "pending"
            )
        }
        if (method != "GET") {
            requests++
            error("Unexpected write")
        }
        if (path == "/auth/me") return json(
            "user" to json(
                "id" to "u1",
                "full_name" to "Ravi Kumar",
                "email" to "ravi@example.com",
                "is_platform_super_admin" to false,
                "created_at" to "2026-01-10T10:00:00Z"
            ),
            "active_workspace_id" to "w",
            "memberships" to JSONArray().put(
                json("workspace_id" to "w", "workspace_name" to "Sample clinic", "role_key" to roleKey)
            )
        )
        if (path == "/coins/tiers") return json(
            "items" to JSONArray()
                .put(json("id" to "tier_100", "price_inr" to 100, "base_coins" to 300, "bonus_coins" to 0, "total_coins" to 300, "label" to "Starter"))
                .put(json("id" to "tier_250", "price_inr" to 250, "base_coins" to 800, "bonus_coins" to 50, "total_coins" to 850, "label" to "Most Popular", "tag" to "+50 Bonus"))
        )
        require(workspace == "w")
        return when (path) {
            "/coins/wallet" -> {
                if (walletStatus != 200) throw ApiError(walletStatus, "Wallet error ($walletStatus).")
                json(
                    "workspace_id" to "w",
                    "balance_coins" to balance,
                    "trial_seconds_remaining" to trialSeconds,
                    "reserved_seconds" to 0,
                    "available_seconds" to (balance + trialSeconds),
                    "total_recharged_coins" to balance,
                    "total_spent_coins" to 0
                )
            }
            "/coins/topup-requests" -> json(
                "items" to JSONArray().put(
                    json(
                        "id" to "r1",
                        "request_code" to "JKR-01",
                        "price_inr" to 250,
                        "total_coins" to 850,
                        "utr_reference" to "428190182746",
                        "status" to "pending",
                        "created_at" to "2026-03-01T10:00:00Z"
                    )
                )
            )
            "/coins/transactions" -> json(
                "items" to JSONArray().put(
                    json(
                        "id" to "t1",
                        "transaction_type" to "welcome_trial",
                        "amount_coins" to 0,
                        "description" to "120 free calling seconds",
                        "balance_after" to balance,
                        "created_at" to "2026-01-10T10:00:00Z"
                    )
                )
            )
            "/follow-ups" -> json(
                "items" to JSONArray().put(
                    json(
                        "id" to "task", "status" to "pending",
                        "contact_name" to "Sample caller", "call_session_id" to "c", "channel" to "phone"
                    )
                )
            )
            "/agents" -> json(
                "items" to JSONArray().put(
                    json(
                        "id" to "a", "name" to "Priya",
                        "published_version_id" to "v", "primary_language" to "te-en-IN"
                    )
                )
            )
            "/agents/a" -> json(
                "id" to "a", "name" to "Priya", "business_identity" to "Sample clinic",
                "published_version_id" to "v", "primary_language" to "te-en-IN"
            )
            "/appointments" -> json(
                "items" to JSONArray().put(
                    json(
                        "id" to "visit", "contact_name" to "Sample visitor",
                        "scheduled_for" to "2099-01-04T12:30:00Z", "status" to "confirmed",
                        "whatsapp_status" to "queued", "call_session_id" to "c"
                    )
                )
            )
            "/live-call/destinations" -> json(
                "enabled" to true, "can_send" to true,
                "items" to JSONArray().put(json("id" to "n", "state" to "verified", "masked" to "•••0123"))
            )
            "/calls" -> json("items" to JSONArray().put(json("call_id" to "c", "contact_name" to "Sample caller")))
            "/calls/c" -> json(
                "call_id" to "c",
                "latency_metrics" to JSONArray().put(json("stage" to "speech_end_to_media", "duration_ms" to 1520)),
                "voice_timings" to JSONArray().put(
                    json(
                        "turn" to "Turn one",
                        "stages" to json("stt_stream_finalize" to JSONArray().put(467))
                    )
                ),
                "turns" to JSONArray().put(json("speaker" to "customer", "text" to "రేపు appointment ఉందా?"))
            )
            else -> error("Unexpected path: $path")
        }
    }
}

class NativeTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun agentEditorAndAppointmentReviewReturnToTheRightPage() {
        val fake = Fake()
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start("ai.jkr.calling.agents") }
        compose.onNodeWithText("Priya").performScrollTo().performClick()
        compose.onNodeWithText("Edit agent details").performScrollTo().performClick()
        compose.onNodeWithText("Agent name").assertExists()
        compose.onNodeWithText("Open Test Lab").performScrollTo().performClick()
        compose.onNodeWithText("Try a text simulation").assertExists()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Open Test Lab").assertExists()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Visits").performClick()
        compose.onNodeWithText("Sample visitor").assertExists()
        compose.onNodeWithText("WhatsApp · queued").assertExists()
        compose.onNodeWithText("Review call").performScrollTo().performClick()
        compose.onNodeWithText("రేపు appointment ఉందా?").assertExists()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Sample visitor").assertExists()
        compose.runOnIdle { assertEquals(0, fake.requests) }
    }

    @Test fun loginRestoresOnceAndOfflineLogoutClearsWorkspace() {
        val backend = object : Backend by Fake() {
            var session = false
            var logins = 0
            override suspend fun signedIn() = session
            override suspend fun clear() { session = false }
            override suspend fun request(path: String, method: String, body: JSONObject?, workspace: String): JSONObject {
                if (path == "/auth/login") {
                    assertEquals("POST", method)
                    session = true
                    logins++
                    return json("id" to "u1")
                }
                if (path == "/auth/logout") throw ApiError(503, "Offline")
                check(session)
                return Fake().request(path, method, body, workspace)
            }
        }
        val app = compose.activity.application
        val first = Workspace(app, backend)
        compose.runOnIdle {
            first.start(null)
        }
        compose.waitUntil(5000) { !first.busy && !first.starting }
        compose.runOnIdle {
            first.login("login", json("email" to "owner@example.test"))
        }
        compose.waitUntil(5000) { !first.busy && first.page == Page.Home }
        val reopened = Workspace(app, backend)
        compose.runOnIdle { reopened.start(null) }
        compose.waitUntil(5000) { !reopened.busy && reopened.wallet != null }
        compose.runOnIdle {
            assertEquals("w", reopened.workspace)
            assertEquals(1, backend.logins)
            reopened.logout()
        }
        compose.waitUntil(5000) { !reopened.busy }
        compose.runOnIdle {
            assertEquals(Page.Login, reopened.page)
            assertFalse(backend.session)
            assertTrue(reopened.workspace.isEmpty())
            assertNull(reopened.wallet)
            assertEquals(0, reopened.me.length())
            assertEquals(0, reopened.data.length())
        }
    }

    @Test fun labRequiresConsentAndConfirmation() {
        val fake = Fake()
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.onNodeWithText("Priya").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").assertIsNotEnabled()
        compose.onNodeWithText("I have permission to place this test call.").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").performScrollTo().performClick()
        compose.onNodeWithText("Cancel").performClick()
        compose.runOnIdle { assertEquals(0, fake.requests) }
    }

    @Test fun zeroBalanceBlocksDialing() {
        val fake = Fake(balance = 0, trialSeconds = 0)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.onNodeWithText("Priya").performScrollTo().performClick()
        compose.onNodeWithText("I have permission to place this test call.").performScrollTo().performClick()
        compose.onNodeWithText("Start phone call").assertIsNotEnabled()
        compose.onNodeWithText("Try a text simulation").assertIsEnabled()
        compose.onNodeWithText("Buy coins").assertExists()
        compose.runOnIdle { assertEquals(0, fake.requests) }
    }

    @Test fun followUpLinksBackWithoutWriting() {
        val fake = Fake()
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null); m.go(Page.FollowUps) }
        compose.onNodeWithText("View conversation").performScrollTo().performClick()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Mark complete").performScrollTo().performClick()
        compose.onNodeWithText("Cancel").performClick()
        compose.runOnIdle { assertEquals(0, fake.requests) }
    }

    @Test fun googleSessionResumesWithoutReplayingToken() {
        val backend = object : Backend by Fake() {
            private val data = Fake()
            var exchanges = 0
            var reads = 0
            override suspend fun request(path: String, method: String, body: JSONObject?, workspace: String): JSONObject {
                if (path == "/auth/google") {
                    assertEquals("POST", method)
                    assertEquals("firebase-fixture", body?.str("id_token"))
                    exchanges++
                    return json("id" to "u1")
                }
                if (path == "/auth/me" && ++reads == 1) throw ApiError(503, "Offline")
                return data.request(path, method, body, workspace)
            }
        }
        val m = Workspace(compose.activity.application, backend)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.google { "firebase-fixture" } }
        compose.onNodeWithText("Reconnect").performScrollTo().performClick()
        compose.waitUntil(5000) { !m.busy && m.page == Page.Home }
        compose.runOnIdle {
            assertEquals("w", m.workspace)
            assertEquals(1, backend.exchanges)
            assertEquals(2, backend.reads)
        }
    }

    @Test fun wrongGoogleSessionNeverOpensAnotherWorkspace() {
        val backend = object : Backend by Fake() {
            var cleared = false
            override suspend fun clear() { cleared = true }
            override suspend fun request(path: String, method: String, body: JSONObject?, workspace: String) =
                if (path == "/auth/google") json("id" to "different-account")
                else Fake().request(path, method, body, workspace)
        }
        val m = Workspace(compose.activity.application, backend)
        compose.runOnIdle { m.google { "firebase-fixture" } }
        compose.waitUntil(5000) { !m.busy }
        compose.runOnIdle {
            assertTrue(backend.cleared)
            assertEquals(Page.Login, m.page)
            assertTrue(m.workspace.isEmpty())
        }
    }

    @Test fun googleCancelMakesNoRequests() {
        val fake = Fake()
        val m = Workspace(compose.activity.application, fake)
        compose.runOnIdle { m.google { null } }
        compose.runOnIdle { assertEquals(0, fake.requests); assertFalse(m.busy) }
    }

    @Test fun googleSignInStatusDoesNotCrashWithoutConfig() {
        val state = googleSignInStatus(compose.activity)
        assertTrue(state in setOf(GoogleSignInState.READY, GoogleSignInState.NOT_CONFIGURED, GoogleSignInState.SIGNATURE_MISMATCH))
    }

    @Test fun transcriptAndBack() {
        val m = Workspace(compose.activity.application, Fake())
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start("ai.jkr.calling.calls") }
        compose.onNodeWithText("Sample caller").performClick()
        compose.onNodeWithText("రేపు appointment ఉందా?").assertExists()
        compose.onNodeWithText("1520 ms").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Turn one", substring = true).performScrollTo().performClick()
        compose.onNodeWithText("467 ms").performScrollTo().assertIsDisplayed()
        compose.onNodeWithContentDescription("Back").performClick()
        compose.onNodeWithText("Sample caller").assertExists()
    }

    @Test fun topBarCoinsOpensWalletAndBuyCoins() {
        val fake = Fake(balance = 1250, trialSeconds = 30)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.waitUntil(5000) { !m.busy && m.wallet != null }
        compose.onNodeWithText("1,250").assertIsDisplayed().performClick()
        compose.waitUntil(5000) { !m.busy && m.page == Page.Wallet }
        compose.onNodeWithText("1,250 coins").assertExists()
        compose.onNodeWithText("JKR-01", substring = true).performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Purchase coins").performScrollTo().performClick()
        compose.waitUntil(5000) { !m.busy && m.page == Page.BuyCoins }
        compose.onNodeWithText(CoinMerchant.UPI_ID, substring = true).performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Copy UPI").assertExists()
        compose.onNodeWithText("Open UPI").assertExists()
        compose.onNodeWithText("I've Paid ₹250 · Submit").performScrollTo().assertIsNotEnabled()
    }

    @Test fun topBarProfileOpensProfileAndRequiresTypedDelete() {
        val fake = Fake(balance = 500)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.onNodeWithContentDescription("Profile").assertIsDisplayed().performClick()
        compose.onNodeWithText("Ravi Kumar").assertExists()
        compose.onNodeWithText("ravi@example.com").assertExists()
        compose.onNodeWithText("Workspace Owner").assertExists()
        compose.onNodeWithText("Request account deletion").performScrollTo().performClick()
        compose.onNodeWithText("Submit request").assertIsNotEnabled()
        compose.onNodeWithText("Type DELETE to confirm").performTextInput("DELETE")
        compose.onNodeWithText("Submit request").assertIsEnabled()
        compose.onNodeWithText("Cancel").performClick()
        compose.runOnIdle { assertEquals(0, fake.requests) }
    }

    @Test fun nonOwnerSeesBillingPermissionWarning() {
        val fake = Fake(balance = 200, roleKey = "workspace_admin")
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.waitUntil(5000) { !m.busy && m.workspace.isNotBlank() }
        compose.runOnIdle { m.openBuyCoins("tier_250") }
        compose.waitUntil(5000) { !m.busy && m.page == Page.BuyCoins }
        compose.onNodeWithText("Owner permission required").assertIsDisplayed()
        compose.onNodeWithText("I've Paid ₹250 · Submit").performScrollTo().assertIsNotEnabled()
    }

    @Test fun wallet401TriggersLoginRecovery() {
        val fake = Fake(walletStatus = 401)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        compose.runOnIdle { m.start(null) }
        compose.waitUntil(5000) { !m.busy && m.page == Page.Login }
        compose.onNodeWithText("Session expired. Please sign in.").assertExists()
    }

    @Test fun submitTopupGuardsDoubleSubmitAndShowsReceipt() {
        val fake = Fake(topupDelayMs = 150L)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        val bmp = android.graphics.Bitmap.createBitmap(10, 10, android.graphics.Bitmap.Config.ARGB_8888)
        val shot = ScreenshotResult("data:image/png;base64," + "A".repeat(120), bmp, "upi.png", 120, "image/png")
        compose.runOnIdle { m.start(null) }
        compose.waitUntil(5000) { !m.busy && m.workspace.isNotBlank() }
        compose.runOnIdle { m.openBuyCoins("tier_250") }
        compose.waitUntil(5000) { !m.busy && m.page == Page.BuyCoins }
        compose.runOnIdle {
            m.attachTopupScreenshot(shot)
            m.topupUtr = "428190182746"
            m.submitTopup("tier_250")
            m.submitTopup("tier_250")
        }
        compose.waitUntil(5000) { !m.busy && m.submittedTopup != null }
        compose.runOnIdle { assertEquals(1, fake.topupPosts) }
        compose.onNodeWithText("Payment proof submitted").assertIsDisplayed()
        compose.onNodeWithText("JKR-99").assertIsDisplayed()
    }

    @Test fun submitTopupErrorKeepsProofForRetry() {
        val fake = Fake(topupStatus = 422)
        val m = Workspace(compose.activity.application, fake)
        compose.setContent { MaterialTheme { App(m) } }
        val bmp = android.graphics.Bitmap.createBitmap(10, 10, android.graphics.Bitmap.Config.ARGB_8888)
        val shot = ScreenshotResult("data:image/png;base64," + "A".repeat(120), bmp, "upi.png", 120, "image/png")
        compose.runOnIdle { m.start(null) }
        compose.waitUntil(5000) { !m.busy && m.workspace.isNotBlank() }
        compose.runOnIdle { m.openBuyCoins("tier_250") }
        compose.waitUntil(5000) { !m.busy && m.page == Page.BuyCoins }
        compose.runOnIdle {
            m.attachTopupScreenshot(shot)
            m.topupUtr = "428190182746"
            m.submitTopup("tier_250")
        }
        compose.waitUntil(5000) { !m.busy && m.message.isNotBlank() }
        compose.runOnIdle {
            assertEquals("428190182746", m.topupUtr)
            assertNotNull(m.topupScreenshot)
            assertNull(m.submittedTopup)
        }
        compose.onNodeWithText("Top-up rejected (422).").assertExists()
    }
}

class LaunchTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    @Test fun launchesNativeSignIn() {
        compose.waitUntil(15000) {
            compose.onAllNodes(hasText("Skip") or hasText("Welcome back")).fetchSemanticsNodes().isNotEmpty()
        }
        if (compose.onAllNodesWithText("Skip").fetchSemanticsNodes().isNotEmpty()) {
            compose.onNodeWithText("Skip").performClick()
        }
        if (hasCompleteFirebaseBuildConfig()) {
            compose.onNodeWithText("Continue with Google").assertExists()
        }
        compose.waitUntil(15000) { compose.onAllNodesWithText("Welcome back").fetchSemanticsNodes().isNotEmpty() }
        compose.onNodeWithText("Create an account").performScrollTo().performClick()
        compose.onNodeWithText("Full name").assertExists()
        val scenario = compose.activityRule.scenario
        scenario.moveToState(Lifecycle.State.CREATED)
        scenario.moveToState(Lifecycle.State.RESUMED)
        compose.onNodeWithText("Full name").assertExists()
        scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE }
        compose.waitUntil(15000) {
            // Rotation temporarily leaves ActivityScenario without a resumed activity.
            runCatching { compose.activity.resources.configuration.orientation }.getOrNull() ==
                Configuration.ORIENTATION_LANDSCAPE
        }
        compose.onNodeWithText("Full name").assertExists()
        scenario.onActivity { it.requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED }
    }
}

class TourTest {
    @get:Rule val compose = createAndroidComposeRule<ComponentActivity>()

    @Test fun allFiveStepsAndBack() {
        var finished = false
        compose.setContent { PremiumTheme(forceNight = true) { WelcomeTour { finished = true } } }
        for (i in 1..5) {
            compose.onNodeWithText("Step $i of 5").assertExists()
            if (i < 5) compose.onNodeWithText("Next").performClick()
        }
        compose.onNodeWithContentDescription("Previous step").performClick()
        compose.onNodeWithText("Step 4 of 5").assertExists()
        compose.onNodeWithText("Next").performClick()
        compose.onNodeWithText("Sign in or create an account").performClick()
        compose.runOnIdle { assertTrue(finished) }
    }

    @Test fun skipMidTour() {
        var finished = false
        compose.setContent { PremiumTheme(forceNight = true) { WelcomeTour { finished = true } } }
        compose.onNodeWithText("Next").performClick()
        compose.onNodeWithText("Step 2 of 5").assertExists()
        compose.onNodeWithText("Skip").performClick()
        compose.runOnIdle { assertTrue(finished) }
    }
}
