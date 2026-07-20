package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.AbstractExecutorService
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class BleOperationBoundaryTest {
    @Test
    fun asynchronousFailureAfterStartReturnsDoesNotPass() {
        lateinit var callback: BleOperationCallback
        var observationWaited = false
        val operation = FakeBleOperation(onStart = {
            callback = it
        })
        val runner = BoundedBleOperationRunner(
            awaitObservation = { latch, _ ->
                observationWaited = true
                callback.failed()
                latch.await(0L, TimeUnit.NANOSECONDS)
            },
        )

        val outcome = runner.run(operation)

        assertEquals(BleOperationOutcome.START_FAILED, outcome)
        assertTrue(observationWaited)
        assertEquals(1, operation.stopCount)
    }

    @Test
    fun successfulOperationCompletesOnlyAfterObservationWindowAndStop() {
        val events = mutableListOf<String>()
        val operation = FakeBleOperation(
            onStart = {
                events += "start_returned"
            },
            onStop = { events += "stop_completed" },
        )
        val runner = BoundedBleOperationRunner(
            awaitObservation = { _, _ ->
                events += "observation_completed"
                false
            },
        )

        val outcome = runner.run(operation)

        assertEquals(BleOperationOutcome.STARTED_AND_STOPPED, outcome)
        assertEquals(
            listOf("start_returned", "observation_completed", "stop_completed"),
            events,
        )
        assertEquals(1, operation.stopCount)
    }

    @Test
    fun blockingStartUsesUnifiedDeadlineWithoutWaitingFiveRealSeconds() {
        val clock = FakeMonotonicClock()
        lateinit var executor: ControlledExecutor
        executor = ControlledExecutor { submission, command ->
            if (submission == 1) {
                clock.nowNanos = TimeUnit.MILLISECONDS.toNanos(5_000L)
            } else {
                command.run()
            }
        }
        val operation = FakeBleOperation(onStart = {})
        val runner = BoundedBleOperationRunner(
            monotonicNanos = clock::read,
            executorFactory = { executor },
            awaitObservation = { _, _ -> error("observation must not start") },
        )

        val outcome = runner.run(operation)

        assertEquals(BleOperationOutcome.START_TIMEOUT, outcome)
        assertEquals(2, executor.submissionCount)
        assertTrue(executor.shutdownNowCalled)
        assertEquals(1, operation.stopCount)
    }

    @Test
    fun blockingStopUsesRemainingUnifiedDeadlineWithoutWaitingFiveRealSeconds() {
        val clock = FakeMonotonicClock()
        lateinit var executor: ControlledExecutor
        executor = ControlledExecutor { submission, command ->
            if (submission == 1) {
                command.run()
            } else {
                clock.nowNanos = TimeUnit.MILLISECONDS.toNanos(5_000L)
            }
        }
        val operation = FakeBleOperation(onStart = {})
        val runner = BoundedBleOperationRunner(
            monotonicNanos = clock::read,
            executorFactory = { executor },
            awaitObservation = { _, _ -> false },
        )

        val outcome = runner.run(operation)

        assertEquals(BleOperationOutcome.STOP_TIMEOUT, outcome)
        assertEquals(2, executor.submissionCount)
        assertTrue(executor.shutdownNowCalled)
        assertEquals(0, operation.stopCount)
    }

    @Test
    fun failureCancellationAndExceptionsStopAtMostOnce() {
        val failure = FakeBleOperation(onStart = { it.failed() })
        val startException = FakeBleOperation(onStart = { error("sensitive device detail") })
        val cancelled = FakeBleOperation(onStart = {})
        val runner = immediateObservationRunner()

        assertEquals(BleOperationOutcome.START_FAILED, runner.run(failure))
        assertEquals(BleOperationOutcome.EXCEPTION, runner.run(startException))
        Thread.currentThread().interrupt()
        try {
            assertEquals(BleOperationOutcome.CANCELLED, runner.run(cancelled))
            assertTrue(Thread.currentThread().isInterrupted)
        } finally {
            Thread.interrupted()
        }

        listOf(failure, startException, cancelled).forEach { operation ->
            assertEquals(1, operation.stopCount)
        }
        assertFalse(runner.run(startException).name.contains("sensitive"))
    }

    @Test
    fun stopFailureHasStableOutcomeWithoutExceptionText() {
        val operation = FakeBleOperation(
            onStart = {},
            onStop = { error("sensitive callback detail") },
        )

        val outcome = immediateObservationRunner().run(operation)

        assertEquals(BleOperationOutcome.STOP_FAILED, outcome)
        assertFalse(outcome.name.contains("sensitive"))
    }

    @Test
    fun assertionErrorPropagatesAfterStopCleanup() {
        val operation = FakeBleOperation(onStart = { throw AssertionError("boundary failure") })

        assertThrows(AssertionError::class.java) {
            immediateObservationRunner().run(operation)
        }

        assertEquals(1, operation.stopCount)
    }

    @Test
    fun requestedTimeoutIsCappedAtFiveSecondsAcrossObservationAndStop() {
        val observedTimeouts = mutableListOf<Long>()
        val runner = BoundedBleOperationRunner(
            awaitObservation = { _, timeoutNanos ->
                observedTimeouts += TimeUnit.NANOSECONDS.toMillis(timeoutNanos)
                false
            },
        )

        val outcome = runner.run(
            FakeBleOperation(onStart = {}),
            timeoutMs = 60_000L,
        )

        assertEquals(BleOperationOutcome.STARTED_AND_STOPPED, outcome)
        assertEquals(listOf(400L), observedTimeouts)
    }

    @Test
    fun bleAssessmentRequiresTrustedPhysicalGate() {
        val missingPermission = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.MISSING_REQUIRED,
            operation = BleOperationOutcome.NOT_ATTEMPTED,
            physicalSampleConfirmed = false,
            runtimeEmulatorLike = false,
        )
        val unconfirmedRun = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.STARTED_AND_STOPPED,
            physicalSampleConfirmed = false,
            runtimeEmulatorLike = false,
        )
        val emulatorLikeRun = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.STARTED_AND_STOPPED,
            physicalSampleConfirmed = true,
            runtimeEmulatorLike = true,
        )
        val confirmedPhysicalRun = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.STARTED_AND_STOPPED,
            physicalSampleConfirmed = true,
            runtimeEmulatorLike = false,
        )
        val emulatorWithoutAdapter = BleCheckPolicy.assess(
            capability = BleCapability.ADAPTER_ABSENT,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.NOT_ATTEMPTED,
            physicalSampleConfirmed = true,
            runtimeEmulatorLike = true,
        )

        assertEquals(BleAssessment(CheckStatus.BLOCKED, "ble_permission_missing"), missingPermission)
        listOf(unconfirmedRun, emulatorLikeRun, emulatorWithoutAdapter).forEach { assessment ->
            assertEquals(
                BleAssessment(CheckStatus.NOT_RUN, "physical_verification_required"),
                assessment,
            )
        }
        assertEquals(BleAssessment(CheckStatus.PASS, "ble_operation_pass"), confirmedPhysicalRun)
    }

    @Test
    fun unavailableOrDisabledBleIsNotRunAndOperationFailuresUseStableCodes() {
        val unavailableCapabilities = listOf(
            BleCapability.ADAPTER_ABSENT to "ble_adapter_absent",
            BleCapability.ADAPTER_DISABLED to "ble_adapter_disabled",
            BleCapability.OPERATION_UNSUPPORTED to "ble_operation_unsupported",
        )

        unavailableCapabilities.forEach { (capability, code) ->
            assertEquals(
                BleAssessment(CheckStatus.NOT_RUN, code),
                BleCheckPolicy.assess(
                    capability = capability,
                    permission = BlePermissionState.GRANTED,
                    operation = BleOperationOutcome.NOT_ATTEMPTED,
                    physicalSampleConfirmed = true,
                    runtimeEmulatorLike = false,
                ),
            )
        }
        assertEquals(
            BleAssessment(CheckStatus.FAILED, "ble_operation_start_timeout"),
            BleCheckPolicy.assess(
                capability = BleCapability.AVAILABLE,
                permission = BlePermissionState.GRANTED,
                operation = BleOperationOutcome.START_TIMEOUT,
                physicalSampleConfirmed = true,
                runtimeEmulatorLike = false,
            ),
        )
        assertEquals(
            BleAssessment(CheckStatus.FAILED, "ble_operation_stop_timeout"),
            BleCheckPolicy.assess(
                capability = BleCapability.AVAILABLE,
                permission = BlePermissionState.GRANTED,
                operation = BleOperationOutcome.STOP_TIMEOUT,
                physicalSampleConfirmed = true,
                runtimeEmulatorLike = false,
            ),
        )
        assertEquals(
            BleAssessment(CheckStatus.NOT_RUN, "ble_operation_cancelled"),
            BleCheckPolicy.assess(
                capability = BleCapability.AVAILABLE,
                permission = BlePermissionState.GRANTED,
                operation = BleOperationOutcome.CANCELLED,
                physicalSampleConfirmed = true,
                runtimeEmulatorLike = false,
            ),
        )
    }

    @Test
    fun api31ScanRequiresScanAndConnectButNotAdvertise() {
        assertEquals(
            setOf(BlePermissionKind.LEGACY_LOCATION),
            BlePermissionPolicy.requiredPermissionsFor(sdkInt = 30),
        )
        assertEquals(
            setOf(BlePermissionKind.SCAN, BlePermissionKind.CONNECT),
            BlePermissionPolicy.requiredPermissionsFor(sdkInt = 31),
        )
    }

    private fun immediateObservationRunner() = BoundedBleOperationRunner(
        awaitObservation = { _, _ -> false },
    )

    private class FakeMonotonicClock {
        var nowNanos: Long = 0L

        fun read(): Long = nowNanos
    }

    private class ControlledExecutor(
        private val onExecute: (submission: Int, command: Runnable) -> Unit,
    ) : AbstractExecutorService() {
        var submissionCount: Int = 0
            private set
        var shutdownNowCalled: Boolean = false
            private set
        private var shutdown = false

        override fun execute(command: Runnable) {
            submissionCount += 1
            onExecute(submissionCount, command)
        }

        override fun shutdown() {
            shutdown = true
        }

        override fun shutdownNow(): MutableList<Runnable> {
            shutdown = true
            shutdownNowCalled = true
            return mutableListOf()
        }

        override fun isShutdown(): Boolean = shutdown

        override fun isTerminated(): Boolean = shutdown

        override fun awaitTermination(timeout: Long, unit: TimeUnit): Boolean = shutdown
    }

    private class FakeBleOperation(
        private val onStart: (BleOperationCallback) -> Unit,
        private val onStop: () -> Unit = {},
    ) : BleOperation {
        var stopCount: Int = 0
            private set

        override fun start(callback: BleOperationCallback) = onStart(callback)

        override fun stop() {
            stopCount += 1
            onStop()
        }
    }
}
