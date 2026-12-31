package ai.jkr.calling

import org.junit.Assert.*
import org.junit.Test

class ContractTest {
    @Test fun acceptsExactlyOneDestination() {
        assertThrows(IllegalArgumentException::class.java) { callPayload("agent","","") }
        assertThrows(IllegalArgumentException::class.java) { callPayload("agent","id","+12025550123") }
        assertThrows(IllegalArgumentException::class.java) { callPayload("","id","") }
    }
    @Test fun savedNumbersAreOpaque() {
        val payload = callPayload("agent","saved","")
        assertEquals("saved",payload.getString("destination_id"))
        assertFalse(payload.has("to_number"))
    }
    @Test fun manualNumberKeepsPrefix() {
        val payload = callPayload("agent",""," +12025550123 ")
        assertEquals("+12025550123",payload.getString("to_number"))
        assertFalse(payload.has("destination_id"))
    }
    @Test fun shortcutsNeverStartCalls() {
        assertEquals(Page.Home,shortcut("https://untrusted.example/"))
        assertEquals(Page.Home,shortcut("ai.jkr.calling.dial"))
        assertEquals(Page.Calls,shortcut("ai.jkr.calling.calls"))
        assertEquals(Page.Bookings,shortcut("ai.jkr.calling.appointments"))
        assertEquals(Page.Wallet,shortcut("ai.jkr.calling.billing"))
        assertEquals(Page.Agents,shortcut("ai.jkr.calling.agents"))
    }
    @Test fun nullIsNotAString() {
        assertEquals("Unknown",org.json.JSONObject("""{"name":null}""").str("name","Unknown"))
    }
    @Test fun normalizesExactlyOneInternationalNumber() {
        assertEquals("+12025550123",normalizePhone(" +1 (202) 555-0123 "))
        for (v in listOf("1234567890","+12025550123,+12025550124","*","+01234567","+1234567 ext 123")) {
            assertEquals("",normalizePhone(v))
        }
    }
    @Test fun simulatedDelaysNeverDistortMeasuredAverages() {
        val call = org.json.JSONObject("""{"latency_metrics":[
            {"stage":"speech_end_to_media","duration_ms":1400,"is_simulated":false},
            {"stage":"speech_end_to_media","duration_ms":1800,"is_simulated":false},
            {"stage":"speech_end_to_media","duration_ms":25,"is_simulated":true},
            {"stage":"speech_end_to_media","duration_ms":-1},
            {"stage":"missing","duration_ms":null}]}""")
        assertEquals(mapOf("speech_end_to_media" to 1600L),timingMeans(call,false))
        assertEquals(mapOf("speech_end_to_media" to 25L),timingMeans(call,true))
        assertTrue(timingMeans(call.put("is_mock",true),false).isEmpty())
    }
    @Test fun missingOnsetIsNeverInferredByAddingStages() {
        val call = org.json.JSONObject("""{"latency_metrics":[
            {"stage":"stt_transcribe","duration_ms":1100},{"stage":"engine_generation","duration_ms":720}]}""")
        assertFalse(timingMeans(call,false).containsKey("speech_end_to_media"))
    }
}
