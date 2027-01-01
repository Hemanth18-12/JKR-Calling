package ai.jkr.calling

import java.time.Instant
import org.junit.Assert.*
import org.junit.Test

class ParityTest {
    @Test fun rejectsInvalidAndOverlappingReceptionHours() {
        assertTrue(validAnsweringHours(emptyList()))
        assertTrue(validAnsweringHours(listOf("13:00-24:00", "09:00-13:00")))
        assertFalse(validAnsweringHours(listOf("9:00-18:00")))
        assertFalse(validAnsweringHours(listOf("00:00-24:01")))
        assertFalse(validAnsweringHours(listOf("23:00-02:00")))
        assertFalse(validAnsweringHours(listOf("10:00-10:00")))
        assertFalse(validAnsweringHours(listOf("08:00-12:30", "12:00-17:00")))
        assertFalse(validAnsweringHours((0..4).map { "0$it:00-0$it:30" }))
    }

    @Test fun upcomingConfirmedAndRescheduledBookingsCanChange() {
        val now = Instant.parse("2027-01-01T12:00:00Z")
        val future = json("scheduled_for" to "2027-01-01T18:00:00+05:30")
        for (status in listOf("scheduled", "confirmed", "rescheduled")) {
            assertTrue(canChangeAppointment(future.put("status", status), now))
            assertFalse(canChangeAppointment(future, now.plusSeconds(1800)))
        }
        assertFalse(canChangeAppointment(future.put("status", "cancelled"), now))
        assertFalse(canChangeAppointment(json("status" to "scheduled", "scheduled_for" to "bad"), now))
    }
}
