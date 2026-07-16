package com.ai3dcompanion.acceptance.network

import kotlin.math.min
import kotlin.math.pow

class RetryPolicy(
    private val baseDelayMs: Long = 1_000L,
    private val maxDelayMs: Long = 30_000L,
) {
    init {
        require(baseDelayMs > 0L) { "retry_base_delay_invalid" }
        require(maxDelayMs > 0L) { "retry_max_delay_invalid" }
    }

    fun delayMs(attempt: Int, jitterUnit: Double): Long {
        require(attempt >= 0) { "retry_attempt_invalid" }
        require(jitterUnit.isFinite() && jitterUnit in 0.0..1.0) { "retry_jitter_invalid" }

        val exponential = baseDelayMs.toDouble() * 2.0.pow(attempt.toDouble())
        val jittered = exponential * (0.5 + jitterUnit)
        return min(jittered, maxDelayMs.toDouble()).toLong()
    }
}
