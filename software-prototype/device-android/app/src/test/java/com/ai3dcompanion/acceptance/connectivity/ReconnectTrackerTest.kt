package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class ReconnectTrackerTest {
    @Test
    fun backendReconnectAtExactlySixtySecondsPasses() {
        val tracker = ReconnectTracker()
        tracker.beginIntentionalInterruption(atEpochMs = 1_000L)
        val networkRecovered = tracker.networkAvailable(atEpochMs = 2_000L)

        val result = tracker.backendConnected(atEpochMs = 62_000L)

        assertEquals(CheckStatus.NOT_RUN, networkRecovered.status)
        assertEquals("backend_reconnect_pending", networkRecovered.code)
        assertEquals(CheckStatus.PASS, result.status)
        assertEquals("backend_reconnected_within_limit", result.code)
        assertEquals(60_000L, result.reconnectDurationMs)
    }

    @Test
    fun backendReconnectAtSixtySecondsAndOneMillisecondFails() {
        val tracker = ReconnectTracker()
        tracker.beginIntentionalInterruption(atEpochMs = 1_000L)
        tracker.networkAvailable(atEpochMs = 2_000L)

        val result = tracker.backendConnected(atEpochMs = 62_001L)

        assertEquals(CheckStatus.FAILED, result.status)
        assertEquals("backend_reconnect_limit_exceeded", result.code)
        assertEquals(60_001L, result.reconnectDurationMs)
    }

    @Test
    fun backendConnectionWithoutIntentionalInterruptionIsNotRun() {
        val result = ReconnectTracker().backendConnected(atEpochMs = 5_000L)

        assertEquals(CheckStatus.NOT_RUN, result.status)
        assertEquals("intentional_interruption_not_started", result.code)
        assertNull(result.interruptionStartedAtEpochMs)
        assertNull(result.networkAvailableAtEpochMs)
        assertNull(result.backendConnectedAtEpochMs)
    }

    @Test
    fun backendConnectionBeforeNetworkRecoveryIsTerminalNotRun() {
        val tracker = ReconnectTracker()
        tracker.beginIntentionalInterruption(atEpochMs = 1_000L)

        val invalid = tracker.backendConnected(atEpochMs = 2_000L)
        val laterNetworkEvent = tracker.networkAvailable(atEpochMs = 3_000L)

        assertEquals(CheckStatus.NOT_RUN, invalid.status)
        assertEquals("reconnect_event_order_invalid", invalid.code)
        assertEquals(invalid, laterNetworkEvent)
    }

    @Test
    fun timestampRollbackIsTerminalNotRun() {
        val beforeInterruption = ReconnectTracker().apply {
            beginIntentionalInterruption(atEpochMs = 2_000L)
        }.networkAvailable(atEpochMs = 1_999L)
        val beforeNetworkRecovery = ReconnectTracker().apply {
            beginIntentionalInterruption(atEpochMs = 1_000L)
            networkAvailable(atEpochMs = 2_000L)
        }.backendConnected(atEpochMs = 1_999L)

        listOf(beforeInterruption, beforeNetworkRecovery).forEach { result ->
            assertEquals(CheckStatus.NOT_RUN, result.status)
            assertEquals("reconnect_time_invalid", result.code)
            assertNull(result.reconnectDurationMs)
        }
    }

    @Test
    fun duplicateEventsDoNotOverwriteFirstValidEvidence() {
        val tracker = ReconnectTracker()
        tracker.beginIntentionalInterruption(atEpochMs = 1_000L)
        tracker.beginIntentionalInterruption(atEpochMs = 1_500L)
        tracker.networkAvailable(atEpochMs = 2_000L)
        tracker.networkAvailable(atEpochMs = 4_000L)
        val firstBackend = tracker.backendConnected(atEpochMs = 62_000L)

        val duplicateBackend = tracker.backendConnected(atEpochMs = 99_000L)

        assertEquals(firstBackend, duplicateBackend)
        assertEquals(1_000L, duplicateBackend.interruptionStartedAtEpochMs)
        assertEquals(2_000L, duplicateBackend.networkAvailableAtEpochMs)
        assertEquals(62_000L, duplicateBackend.backendConnectedAtEpochMs)
        assertEquals(60_000L, duplicateBackend.reconnectDurationMs)
        assertEquals(CheckStatus.PASS, duplicateBackend.status)
    }
}
