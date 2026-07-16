package com.ai3dcompanion.acceptance.render

data class FrameTimingSnapshot(
    val sampleCount: Long,
    val intervalCount: Long,
    val totalDurationNanos: Long?,
    val minIntervalNanos: Long?,
    val maxIntervalNanos: Long?,
    val averageIntervalNanos: Double?,
    val fps: Double?,
    val stallCount: Long,
) {
    val timestampCount: Long
        get() = sampleCount
}

class FrameTimingAggregator {
    private var lastTimestampNanos: Long? = null
    private var sampleCount = 0L
    private var intervalCount = 0L
    private var totalDurationNanos = 0L
    private var minIntervalNanos = Long.MAX_VALUE
    private var maxIntervalNanos = Long.MIN_VALUE
    private var stallCount = 0L

    @Synchronized
    fun record(frameTimeNanos: Long) {
        val previousTimestamp = lastTimestampNanos
        if (previousTimestamp == null) {
            lastTimestampNanos = frameTimeNanos
            sampleCount = 1L
            return
        }
        if (frameTimeNanos <= previousTimestamp) return

        val intervalNanos = frameTimeNanos - previousTimestamp
        lastTimestampNanos = frameTimeNanos
        sampleCount += 1L
        intervalCount += 1L
        totalDurationNanos += intervalNanos
        minIntervalNanos = minOf(minIntervalNanos, intervalNanos)
        maxIntervalNanos = maxOf(maxIntervalNanos, intervalNanos)
        if (intervalNanos > STALL_THRESHOLD_NANOS) stallCount += 1L
    }

    @Synchronized
    fun snapshot(): FrameTimingSnapshot {
        val hasIntervals = intervalCount > 0L
        return FrameTimingSnapshot(
            sampleCount = sampleCount,
            intervalCount = intervalCount,
            totalDurationNanos = totalDurationNanos.takeIf { hasIntervals },
            minIntervalNanos = minIntervalNanos.takeIf { hasIntervals },
            maxIntervalNanos = maxIntervalNanos.takeIf { hasIntervals },
            averageIntervalNanos = if (hasIntervals) {
                totalDurationNanos.toDouble() / intervalCount.toDouble()
            } else {
                null
            },
            fps = if (hasIntervals) {
                intervalCount.toDouble() * NANOS_PER_SECOND / totalDurationNanos.toDouble()
            } else {
                null
            },
            stallCount = stallCount,
        )
    }

    private companion object {
        const val NANOS_PER_SECOND = 1_000_000_000.0
        const val STALL_THRESHOLD_NANOS = 50_000_000L
    }
}
