package com.ai3dcompanion.acceptance.service

import com.ai3dcompanion.acceptance.config.DeviceAgentStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Test

class DeviceAgentLifecycleTest {
    @Test
    fun missingOrInvalidConfigDecidesNotConfiguredWithoutLeakingFailure() {
        assertSame(DeviceAgentStartDecision.NotConfigured, decideDeviceAgentStart { null })
        assertSame(
            DeviceAgentStartDecision.NotConfigured,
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
    fun unexpectedThrowableRecordsFixedFailureAndAlwaysCleansUp() {
        val calls = mutableListOf<String>()
        val lifecycle = lifecycle(calls)
        val worker = DeviceAgentWorker(
            runLoop = { throw AssertionError("payload and token must stay private") },
            finish = lifecycle::finish,
        )

        worker.run()

        assertEquals(listOf("status:failed", "reset", "foreground", "self"), calls)
        assertEquals(false, calls.joinToString().contains("payload"))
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
