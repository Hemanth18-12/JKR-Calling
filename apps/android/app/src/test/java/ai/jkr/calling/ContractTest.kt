package ai.jkr.calling

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class ContractTest {
    @Test fun acceptsExactlyOneDestination() {
        assertThrows(IllegalArgumentException::class.java) { callPayload("agent", "", "") }
        assertThrows(IllegalArgumentException::class.java) { callPayload("agent", "id", "+12025550123") }
        assertThrows(IllegalArgumentException::class.java) { callPayload("", "id", "") }
    }

    @Test fun savedNumbersAreOpaque() {
        val payload = callPayload("agent", "saved", "")
        assertEquals("saved", payload.getString("destination_id"))
        assertFalse(payload.has("to_number"))
    }

    @Test fun manualNumberKeepsPrefix() {
        val payload = callPayload("agent", "", " +12025550123 ")
        assertEquals("+12025550123", payload.getString("to_number"))
        assertFalse(payload.has("destination_id"))
    }

    @Test fun shortcutsNeverStartCalls() {
        assertEquals(Page.Home, shortcut("https://untrusted.example/"))
        assertEquals(Page.Home, shortcut("ai.jkr.calling.dial"))
        assertEquals(Page.Calls, shortcut("ai.jkr.calling.calls"))
        assertEquals(Page.Bookings, shortcut("ai.jkr.calling.appointments"))
        assertEquals(Page.Wallet, shortcut("ai.jkr.calling.billing"))
        assertEquals(Page.BuyCoins, shortcut("ai.jkr.calling.buy-coins"))
        assertEquals(Page.Profile, shortcut("ai.jkr.calling.profile"))
        assertEquals(Page.Agents, shortcut("ai.jkr.calling.agents"))
    }

    @Test fun nullIsNotAString() {
        assertEquals("Unknown", JSONObject("""{"name":null}""").str("name", "Unknown"))
    }

    @Test fun normalizesExactlyOneInternationalNumber() {
        assertEquals("+12025550123", normalizePhone(" +1 (202) 555-0123 "))
        for (v in listOf("1234567890", "+12025550123,+12025550124", "*", "+01234567", "+1234567 ext 123")) {
            assertEquals("", normalizePhone(v))
        }
    }

    @Test fun simulatedDelaysNeverDistortMeasuredAverages() {
        val call = JSONObject(
            """{"latency_metrics":[
            {"stage":"speech_end_to_media","duration_ms":1400,"is_simulated":false},
            {"stage":"speech_end_to_media","duration_ms":1800,"is_simulated":false},
            {"stage":"speech_end_to_media","duration_ms":25,"is_simulated":true},
            {"stage":"speech_end_to_media","duration_ms":-1},
            {"stage":"missing","duration_ms":null}]}"""
        )
        assertEquals(mapOf("speech_end_to_media" to 1600L), timingMeans(call, false))
        assertEquals(mapOf("speech_end_to_media" to 25L), timingMeans(call, true))
        assertTrue(timingMeans(call.put("is_mock", true), false).isEmpty())
    }

    @Test fun missingOnsetIsNeverInferredByAddingStages() {
        val call = JSONObject(
            """{"latency_metrics":[
            {"stage":"stt_transcribe","duration_ms":1100},{"stage":"engine_generation","duration_ms":720}]}"""
        )
        assertFalse(timingMeans(call, false).containsKey("speech_end_to_media"))
    }

    @Test fun formatsCoinsCurrencyAndTalkTime() {
        assertEquals("0", formatCoins(0))
        assertEquals("0", formatCoins(-5))
        assertEquals("850", formatCoins(850))
        assertEquals("1,350", formatCoins(1350))
        assertEquals("1,25,000", formatCoins(125000))
        assertEquals("₹250", formatInr(250))
        assertEquals("₹1,000", formatInr(1000))
        assertEquals("5 min", formatTalkMinutes(300))
        assertEquals("14m 10s", formatTalkMinutes(850))
        assertEquals("0m 0s", seconds(-10))
        assertEquals("2m 5s", seconds(125))
    }

    @Test fun parsesCoinTiersAndSkipsInvalidRows() {
        val raw = json(
            "items" to JSONArray()
                .put(
                    json(
                        "id" to "tier_100",
                        "price_inr" to 100,
                        "base_coins" to 300,
                        "bonus_coins" to 0,
                        "total_coins" to 300,
                        "label" to "Starter",
                        "tag" to JSONObject.NULL
                    )
                )
                .put(
                    json(
                        "id" to "tier_250",
                        "price_inr" to 250,
                        "base_coins" to 800,
                        "bonus_coins" to 50,
                        "total_coins" to 850,
                        "label" to "Most Popular",
                        "tag" to "+50 Bonus"
                    )
                )
                .put(json("id" to "", "price_inr" to 100, "base_coins" to 300))
                .put(json("id" to "bad_price", "price_inr" to 0, "base_coins" to 100, "total_coins" to 100))
        )
        val tiers = parseCoinTiers(raw)
        assertEquals(2, tiers.size)
        assertEquals("tier_100", tiers[0].id)
        assertEquals("", tiers[0].tag)
        assertEquals("tier_250", tiers[1].id)
        assertEquals(50, tiers[1].bonusCoins)
        assertEquals("+50 Bonus", tiers[1].tag)
    }

    @Test fun parsesWalletWithoutFakingZeroOnMissingFields() {
        assertNull(parseCoinWallet(JSONObject()))
        assertNull(parseCoinWallet(json("available_seconds" to 120)))
        assertNull(parseCoinWallet(json("balance_coins" to JSONObject.NULL, "available_seconds" to 0)))

        val parsed = parseCoinWallet(
            json(
                "workspace_id" to "w1",
                "balance_coins" to 850,
                "trial_seconds_remaining" to 60,
                "reserved_seconds" to 10,
                "available_seconds" to 910,
                "total_recharged_coins" to 850,
                "total_spent_coins" to 0
            )
        )
        assertNotNull(parsed)
        assertEquals(850, parsed!!.balanceCoins)
        assertEquals(60, parsed.trialSecondsRemaining)
        assertEquals(10, parsed.reservedSeconds)
        assertEquals(910, parsed.availableSeconds)
        assertEquals(850, parsed.totalRechargedCoins)
        assertEquals(0, parsed.totalSpentCoins)
    }

    @Test fun validatesTopupInputAndBuildsExactPayload() {
        val validShot = "data:image/png;base64," + "A".repeat(120)
        assertNull(validateTopupInput("tier_250", validShot, " 428190182746 "))
        assertNotNull(validateTopupInput("", validShot, "428190182746"))
        assertNotNull(validateTopupInput("tier_250", "", "428190182746"))
        assertNotNull(validateTopupInput("tier_250", "data:image/svg+xml;base64," + "A".repeat(120), "428190182746"))
        assertNotNull(validateTopupInput("tier_250", "data:image/png;base64," + "A".repeat(20), "428190182746"))
        assertNotNull(validateTopupInput("tier_250", "data:image/png;base64," + "!".repeat(120), "428190182746"))
        assertNotNull(validateTopupInput("tier_250", "data:image/png;base64," + "A".repeat(2_100_000), "428190182746"))
        assertNotNull(validateTopupInput("tier_250", validShot, "123"))
        assertNotNull(validateTopupInput("tier_250", validShot, "1".repeat(65)))

        val payload = buildTopupPayload("tier_250", validShot, " 428190182746 ", "upi_payment.png")
        assertEquals("tier_250", payload.getString("tier_id"))
        assertEquals(validShot, payload.getString("screenshot_base64"))
        assertEquals("428190182746", payload.getString("utr_reference"))
        assertEquals("upi_payment.png", payload.getString("screenshot_filename"))
        assertThrows(IllegalArgumentException::class.java) {
            buildTopupPayload("tier_250", validShot, "12")
        }
    }

    @Test fun buildsEncodedUpiPaymentUri() {
        val tier = CoinTier("tier_250", 250, 800, 50, 850, "Most Popular", "+50 Bonus")
        val uri = buildUpiPaymentUri(tier, "Sri Clinic")
        assertTrue(uri.startsWith("upi://pay?"))
        assertTrue(uri.contains("pa=8019101606%40ybl"))
        assertTrue(uri.contains("pn=tejavath%20Hemanth"))
        assertTrue(uri.contains("am=250.00"))
        assertTrue(uri.contains("cu=INR"))
        assertTrue(uri.contains("tn=JKR%20Calling%20tier_250%20Sri%20Clinic"))
        assertFalse(uri.contains(" "))
    }

    @Test fun computesUserInitialsAndRoleLabelsSafely() {
        assertEquals("TH", userInitials("tejavath Hemanth", "h@example.com"))
        assertEquals("A", userInitials("Ananya", "a@example.com"))
        assertEquals("R", userInitials("   ", "ravi@example.com"))
        assertEquals("J", userInitials("", ""))
        assertEquals("Workspace Owner", formatRoleKey("workspace_owner"))
        assertEquals("Workspace Admin", formatRoleKey("workspace_admin"))
        assertEquals("Viewer", formatRoleKey("viewer"))
        assertEquals("Platform Admin", formatRoleKey("platform_super_admin"))
    }
}
