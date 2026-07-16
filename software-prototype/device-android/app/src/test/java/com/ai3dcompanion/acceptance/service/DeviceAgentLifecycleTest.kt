package com.ai3dcompanion.acceptance.service

import com.ai3dcompanion.acceptance.config.DeviceAgentStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceAgentLifecycleTest {
    @Test
    fun missingOrExpectedInvalidConfigDecidesNotConfigured() {
        assertSame(DeviceAgentStartDecision.NotConfigured, decideDeviceAgentStart { null })
    }

    @Test
    fun operationalConfigFailureDecidesFailedWithoutLeakingDetails() {
        assertSame(
            DeviceAgentStartDecision.Failed,
            decideDeviceAgentStart { throw IllegalStateException("secret-token https://private.invalid") },
        )
    }

    @Test
    fun notConfiguredRecordsFixedStatusAndStopsForegroundService() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)

        lifecycle.finish(DeviceAgentStatus.NOT_CONFIGURED)

        assertEquals(listOf("status:not_configured", "reset", "foreground", "self"), calls)
    }

    @Test
    fun failedConfigRecordsFixedStatusAndStopsForegroundService() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)

        lifecycle.finish(DeviceAgentStatus.FAILED)

        assertEquals(listOf("status:failed", "reset", "foreground", "self"), calls)
    }

    @Test
    fun recoverableExceptionRecordsFixedFailureAndAlwaysCleansUp() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)
        val worker = DeviceAgentWorker(
            runLoop = { throw IllegalStateException("payload and token must stay private") },
            finish = lifecycle::finish,
        )

        worker.run()

        assertEquals(listOf("status:failed", "reset", "foreground", "self"), calls)
        assertEquals(false, calls.joinToString().contains("payload"))
    }

    @Test
    fun interruptionRestoresFlagAndRecordsStoppedWithCleanup() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)
        Thread.interrupted()
        try {
            DeviceAgentWorker(
                runLoop = { throw InterruptedException("stop") },
                finish = lifecycle::finish,
            ).run()

            assertTrue(Thread.currentThread().isInterrupted)
            assertEquals(listOf("status:stopped", "reset", "foreground", "self"), calls)
        } finally {
            Thread.interrupted()
        }
    }

    @Test
    fun errorPropagatesAfterFixedFailureAndCleanup() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)
        val failure = AssertionError("vm-fatal")
        val worker = DeviceAgentWorker(
            runLoop = { throw failure },
            finish = lifecycle::finish,
        )

        val thrown = assertThrows(AssertionError::class.java, worker::run)

        assertSame(failure, thrown)
        assertEquals(listOf("status:failed", "reset", "foreground", "self"), calls)
    }

    @Test
    fun normalLoopExitRecordsStoppedAndCleansUp() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)

        DeviceAgentWorker(runLoop = {}, finish = lifecycle::finish).run()

        assertEquals(listOf("status:stopped", "reset", "foreground", "self"), calls)
    }

    private fun lifecycle(calls: MutableList<String>) = DeviceAgentLifecycle(
        recordStatus = { calls += "status:${it.storedValue}" },
        resetLoopStarted = { calls += "reset" },
        stopForeground = { calls += "foreground" },
        stopService = { calls += "self" },
    )
}
