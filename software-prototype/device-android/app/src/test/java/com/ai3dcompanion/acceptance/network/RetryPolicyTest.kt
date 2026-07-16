package com.ai3dcompanion.acceptance.network

import org.junit.Assert.assertEquals
import org.junit.Assert.fail
import org.junit.Test

class RetryPolicyTest {
    @Test
    fun midpointJitterStartsAtOneSecond() {
        assertEquals(1_000L, RetryPolicy().delayMs(attempt = 0, jitterUnit = 0.5))
    }

    @Test
    fun jitterMapsToHalfThroughOneAndAHalf() {
        val policy = RetryPolicy()

        assertEquals(500L, policy.delayMs(attempt = 0, jitterUnit = 0.0))
        assertEquals(1_500L, policy.delayMs(attempt = 0, jitterUnit = 1.0))
    }

    @Test
    fun delayIsBoundedAtThirtySecondsAfterJitter() {
        assertEquals(30_000L, RetryPolicy().delayMs(attempt = 20, jitterUnit = 0.5))
        assertEquals(30_000L, RetryPolicy().delayMs(attempt = Int.MAX_VALUE, jitterUnit = 1.0))
    }

    @Test
    fun invalidInputsAreRejected() {
        assertInvalid { RetryPolicy().delayMs(attempt = -1, jitterUnit = 0.5) }
        assertInvalid { RetryPolicy().delayMs(attempt = 0, jitterUnit = -0.01) }
        assertInvalid { RetryPolicy().delayMs(attempt = 0, jitterUnit = 1.01) }
        assertInvalid { RetryPolicy().delayMs(attempt = 0, jitterUnit = Double.NaN) }
        assertInvalid { RetryPolicy(baseDelayMs = 0) }
        assertInvalid { RetryPolicy(maxDelayMs = 0) }
    }

    private fun assertInvalid(block: () -> Unit) {
        try {
            block()
            fail("Expected IllegalArgumentException")
        } catch (_: IllegalArgumentException) {
            Unit
        }
    }
}
