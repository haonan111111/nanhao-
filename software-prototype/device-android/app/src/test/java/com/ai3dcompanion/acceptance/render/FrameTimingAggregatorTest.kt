package com.ai3dcompanion.acceptance.render

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

class FrameTimingAggregatorTest {
    @Test
    fun sixtyEvenIntervalsReportSixtyFps() {
        val aggregator = FrameTimingAggregator()
        val intervalNanos = 16_666_667L

        repeat(61) { index -> aggregator.record(index * intervalNanos) }

        val snapshot = aggregator.snapshot()
        assertEquals(61L, snapshot.sampleCount)
        assertEquals(60L, snapshot.intervalCount)
        assertEquals(1_000_000_020L, snapshot.totalDurationNanos)
        assertEquals(intervalNanos, snapshot.minIntervalNanos)
        assertEquals(intervalNanos, snapshot.maxIntervalNanos)
        assertEquals(intervalNanos.toDouble(), snapshot.averageIntervalNanos!!, 0.0)
        assertEquals(59.9999988, snapshot.fps!!, 0.000001)
    }

    @Test
    fun onlyIntervalsStrictlyOverFiftyMillisecondsCountAsStalls() {
        val aggregator = FrameTimingAggregator()

        listOf(0L, 50_000_000L, 100_000_001L).forEach(aggregator::record)

        val snapshot = aggregator.snapshot()
        assertEquals(1L, snapshot.stallCount)
        assertEquals(50_000_000L, snapshot.minIntervalNanos)
        assertEquals(50_000_001L, snapshot.maxIntervalNanos)
    }

    @Test
    fun emptyAndSingleSamplesRemainNotRun() {
        val aggregator = FrameTimingAggregator()

        assertNotRun(aggregator.snapshot(), expectedSamples = 0L)

        aggregator.record(123L)

        assertNotRun(aggregator.snapshot(), expectedSamples = 1L)
    }

    @Test
    fun duplicateAndBackwardTimestampsAreIgnoredWithoutCorruptingMetrics() {
        val aggregator = FrameTimingAggregator()

        listOf(100L, 100L, 90L, 150L).forEach(aggregator::record)

        val snapshot = aggregator.snapshot()
        assertEquals(2L, snapshot.sampleCount)
        assertEquals(2L, snapshot.timestampCount)
        assertEquals(1L, snapshot.intervalCount)
        assertEquals(50L, snapshot.totalDurationNanos)
        assertEquals(50L, snapshot.minIntervalNanos)
        assertEquals(50L, snapshot.maxIntervalNanos)
        assertEquals(50.0, snapshot.averageIntervalNanos!!, 0.0)
        assertEquals(20_000_000.0, snapshot.fps!!, 0.0)
        assertEquals(0L, snapshot.stallCount)
    }

    @Test
    fun recordingAndSnapshottingAreThreadSafe() {
        val aggregator = FrameTimingAggregator()
        val writerFinished = AtomicBoolean(false)
        val readerFailure = AtomicReference<Throwable?>(null)
        val writer = Thread {
            repeat(10_000) { index -> aggregator.record(index.toLong() + 1L) }
            writerFinished.set(true)
        }
        val reader = Thread {
            try {
                while (!writerFinished.get()) {
                    val snapshot = aggregator.snapshot()
                    assertEquals((snapshot.sampleCount - 1L).coerceAtLeast(0L), snapshot.intervalCount)
                    assertTrue(snapshot.stallCount <= snapshot.intervalCount)
                }
            } catch (failure: Throwable) {
                readerFailure.set(failure)
            }
        }

        writer.start()
        reader.start()
        writer.join()
        reader.join()
        readerFailure.get()?.let { throw it }

        val snapshot = aggregator.snapshot()
        assertEquals(10_000L, snapshot.sampleCount)
        assertEquals(9_999L, snapshot.intervalCount)
    }

    private fun assertNotRun(snapshot: FrameTimingSnapshot, expectedSamples: Long) {
        assertEquals(expectedSamples, snapshot.sampleCount)
        assertEquals(expectedSamples, snapshot.timestampCount)
        assertEquals(0L, snapshot.intervalCount)
        assertNull(snapshot.totalDurationNanos)
        assertNull(snapshot.minIntervalNanos)
        assertNull(snapshot.maxIntervalNanos)
        assertNull(snapshot.averageIntervalNanos)
        assertNull(snapshot.fps)
        assertEquals(0L, snapshot.stallCount)
    }
}
