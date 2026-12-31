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
}
