package com.ai3dcompanion.acceptance.metrics

import android.os.PowerManager
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class StabilityEvaluatorTest {
    @Test
    fun endPssAtExactlyOneHundredTwentyPercentPasses() {
        val result = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = 100L),
            end = snapshot(appPssKb = 120L),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_NONE),
        )

        assertEquals(CheckStatus.PASS, result.status)
        assertEquals(1.2, result.memoryRatio!!, 0.0)
        assertFalse(result.stopStress)
        assertEquals("stability_pass", result.code)
    }

    @Test
    fun endPssAboveOneHundredTwentyPercentFails() {
        val result = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = 100L),
            end = snapshot(appPssKb = 121L),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_MODERATE),
        )

        assertEquals(CheckStatus.FAILED, result.status)
        assertEquals(1.21, result.memoryRatio!!, 0.0)
        assertFalse(result.stopStress)
        assertEquals("memory_growth_exceeded", result.code)
    }

    @Test
    fun severeThermalFailsAndStopsEvenWhenMemoryMetricsAreMissing() {
        val result = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = null),
            end = snapshot(appPssKb = null),
            thermalHistory = listOf(null, PowerManager.THERMAL_STATUS_SEVERE),
        )

        assertEquals(CheckStatus.FAILED, result.status)
        assertNull(result.memoryRatio)
        assertTrue(result.stopStress)
        assertEquals("thermal_severe", result.code)
    }

    @Test
    fun missingRequiredMemoryMetricIsNotRun() {
        val result = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = null),
            end = snapshot(appPssKb = 120L),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_LIGHT),
        )

        assertEquals(CheckStatus.NOT_RUN, result.status)
        assertNull(result.memoryRatio)
        assertFalse(result.stopStress)
        assertEquals("metrics_unavailable", result.code)
    }

    @Test
    fun emptyOrUnavailableThermalHistoryIsNotRun() {
        val empty = StabilityEvaluator.evaluate(snapshot(), snapshot(), emptyList())
        val unavailable = StabilityEvaluator.evaluate(snapshot(), snapshot(), listOf(null))

        listOf(empty, unavailable).forEach { result ->
            assertEquals(CheckStatus.NOT_RUN, result.status)
            assertFalse(result.stopStress)
            assertEquals("thermal_unavailable", result.code)
        }
    }

    @Test
    fun unavailableRequiredPhysicalMetricIsNotRun() {
        val result = StabilityEvaluator.evaluate(
            baseline = snapshot(totalMemoryBytes = null),
            end = snapshot(),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_NONE),
        )

        assertEquals(CheckStatus.NOT_RUN, result.status)
        assertEquals("metrics_unavailable", result.code)
    }

    @Test
    fun comparisonIsOverflowSafeAndInvalidBaselineIsNotRun() {
        val overflowSafePass = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = Long.MAX_VALUE - 10L),
            end = snapshot(appPssKb = Long.MAX_VALUE),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_NONE),
        )
        val zeroBaseline = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = 0L),
            end = snapshot(appPssKb = 1L),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_NONE),
        )
        val negativeBaseline = StabilityEvaluator.evaluate(
            baseline = snapshot(appPssKb = -1L),
            end = snapshot(appPssKb = 1L),
            thermalHistory = listOf(PowerManager.THERMAL_STATUS_NONE),
        )

        assertEquals(CheckStatus.PASS, overflowSafePass.status)
        listOf(zeroBaseline, negativeBaseline).forEach { result ->
            assertEquals(CheckStatus.NOT_RUN, result.status)
            assertNull(result.memoryRatio)
            assertEquals("metrics_invalid", result.code)
        }
    }

    @Test
    fun snapshotCopiesAndSortsUnavailableFieldCodes() {
        val source = mutableListOf("storage_total_bytes", "app_pss_kb", "app_pss_kb")
        val snapshot = snapshot(unavailableFieldCodes = source)

        source.clear()

        assertEquals(listOf("app_pss_kb", "storage_total_bytes"), snapshot.unavailableFieldCodes)
        try {
            (snapshot.unavailableFieldCodes as MutableList<String>).add("board")
            fail("Expected unavailable field codes to be immutable")
        } catch (_: UnsupportedOperationException) {
            // Expected from the immutable snapshot view.
        }
    }

    @Test
    fun thermalDecisionMapsLowerAndUnavailableStatuses() {
        val monitor = ThermalMonitor()

        val lower = monitor.handleStatus(
            status = PowerManager.THERMAL_STATUS_MODERATE,
            preservePartialReport = { fail("Preservation is severe-only") },
            stopStress = { fail("Stop is severe-only") },
        )
        val unavailable = monitor.handleStatus(
            status = null,
            preservePartialReport = { fail("Preservation is severe-only") },
            stopStress = { fail("Stop is severe-only") },
        )

        assertEquals(ThermalDecision(false, CheckStatus.PASS, null), lower)
        assertEquals(
            ThermalDecision(false, CheckStatus.NOT_RUN, "thermal_unavailable"),
            unavailable,
        )
    }

    @Test
    fun severeThermalPreservesPartialReportBeforeStoppingStress() {
        val calls = mutableListOf<String>()

        val decision = ThermalMonitor().handleStatus(
            status = PowerManager.THERMAL_STATUS_SEVERE,
            preservePartialReport = { calls += "preserve" },
            stopStress = { calls += "stop" },
        )

        assertEquals(listOf("preserve", "stop"), calls)
        assertEquals(ThermalDecision(true, CheckStatus.FAILED, "thermal_severe"), decision)
    }

    @Test
    fun preservationFailureIsSanitizedAndDoesNotSilentlyStopStress() {
        val calls = mutableListOf<String>()

        try {
            ThermalMonitor().handleStatus(
                status = PowerManager.THERMAL_STATUS_SEVERE,
                preservePartialReport = {
                    calls += "preserve"
                    error("sensitive report path")
                },
                stopStress = { calls += "stop" },
            )
            fail("Expected preservation failure")
        } catch (exception: IllegalStateException) {
            assertEquals("thermal_partial_report_preserve_failed", exception.message)
            assertFalse(exception.message.orEmpty().contains("sensitive"))
        }

        assertEquals(listOf("preserve"), calls)
    }

    private fun snapshot(
        totalMemoryBytes: Long? = 8_000_000_000L,
        appPssKb: Long? = 100L,
        unavailableFieldCodes: Collection<String> = emptyList(),
    ): SystemMetricsSnapshot = SystemMetricsSnapshot(
        capturedAtEpochMillis = 1_700_000_000_000L,
        board = "board",
        product = "product",
        manufacturer = "manufacturer",
        sdkInt = 31,
        release = "12",
        fingerprint = "fingerprint",
        totalMemoryBytes = totalMemoryBytes,
        availableMemoryBytes = 4_000_000_000L,
        appPssKb = appPssKb,
        processCpuTimeMs = 1_000L,
        storageTotalBytes = 64_000_000_000L,
        storageFreeBytes = 32_000_000_000L,
        displayMode = DisplayModeSnapshot(1, 1920, 1080, 60.0f),
        appVersionName = "0.1.0",
        appVersionCode = 1L,
        thermalStatus = PowerManager.THERMAL_STATUS_NONE,
        unavailableFieldCodes = unavailableFieldCodes,
    )
}
