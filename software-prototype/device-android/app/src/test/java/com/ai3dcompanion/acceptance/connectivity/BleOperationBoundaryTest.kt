package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch

class BleOperationBoundaryTest {
    @Test
    fun firstCompletionWinsAndSuccessfulOperationStopsExactlyOnce() {
        val operation = FakeBleOperation(onStart = { callback ->
            callback.succeeded()
            callback.failed()
            callback.succeeded()
        })

        val outcome = BoundedBleOperationRunner().run(operation)

        assertEquals(BleOperationOutcome.STARTED_AND_STOPPED, outcome)
        assertEquals(1, operation.stopCount)
    }

    @Test
    fun failureTimeoutCancellationAndExceptionsAlwaysStop() {
        val failure = FakeBleOperation(onStart = { it.failed() })
        val timeout = FakeBleOperation(onStart = {})
        val startException = FakeBleOperation(onStart = { error("sensitive device detail") })
        val cancelled = FakeBleOperation(onStart = {})
        val runner = BoundedBleOperationRunner()

        assertEquals(BleOperationOutcome.START_FAILED, runner.run(failure))
        assertEquals(BleOperationOutcome.TIMED_OUT, runner.run(timeout, timeoutMs = 1L))
        assertEquals(BleOperationOutcome.EXCEPTION, runner.run(startException))
        Thread.currentThread().interrupt()
        try {
            assertEquals(BleOperationOutcome.CANCELLED, runner.run(cancelled))
            assertTrue(Thread.currentThread().isInterrupted)
        } finally {
            Thread.interrupted()
        }

        listOf(failure, timeout, startException, cancelled).forEach { operation ->
            assertEquals(1, operation.stopCount)
        }
        assertFalse(runner.run(startException).name.contains("sensitive"))
    }

    @Test
    fun stopFailureHasStableOutcomeWithoutExceptionText() {
        val operation = FakeBleOperation(
            onStart = { it.succeeded() },
            onStop = { error("sensitive callback detail") },
        )

        val outcome = BoundedBleOperationRunner().run(operation)

        assertEquals(BleOperationOutcome.STOP_FAILED, outcome)
        assertFalse(outcome.name.contains("sensitive"))
    }

    @Test
    fun requestedTimeoutIsCappedAtFiveSeconds() {
        var observedTimeoutMs: Long? = null
        val runner = BoundedBleOperationRunner { _: CountDownLatch, timeoutMs: Long ->
            observedTimeoutMs = timeoutMs
            false
        }

        val outcome = runner.run(FakeBleOperation(onStart = {}), timeoutMs = 60_000L)

        assertEquals(BleOperationOutcome.TIMED_OUT, outcome)
        assertEquals(5_000L, observedTimeoutMs)
    }

    @Test
    fun bleAssessmentRequiresPermissionAndExplicitPhysicalConfirmation() {
        val missingPermission = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.MISSING_REQUIRED,
            operation = BleOperationOutcome.NOT_ATTEMPTED,
            physicalSampleConfirmed = false,
        )
        val emulatorLikeRun = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.STARTED_AND_STOPPED,
            physicalSampleConfirmed = false,
        )
        val confirmedPhysicalRun = BleCheckPolicy.assess(
            capability = BleCapability.AVAILABLE,
            permission = BlePermissionState.GRANTED,
            operation = BleOperationOutcome.STARTED_AND_STOPPED,
            physicalSampleConfirmed = true,
        )

        assertEquals(BleAssessment(CheckStatus.BLOCKED, "ble_permission_missing"), missingPermission)
        assertEquals(
            BleAssessment(CheckStatus.NOT_RUN, "physical_verification_required"),
            emulatorLikeRun,
        )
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
                ),
            )
        }
        assertEquals(
            BleAssessment(CheckStatus.FAILED, "ble_operation_timeout"),
            BleCheckPolicy.assess(
                capability = BleCapability.AVAILABLE,
                permission = BlePermissionState.GRANTED,
                operation = BleOperationOutcome.TIMED_OUT,
                physicalSampleConfirmed = true,
            ),
        )
        assertEquals(
            BleAssessment(CheckStatus.NOT_RUN, "ble_operation_cancelled"),
            BleCheckPolicy.assess(
                capability = BleCapability.AVAILABLE,
                permission = BlePermissionState.GRANTED,
                operation = BleOperationOutcome.CANCELLED,
                physicalSampleConfirmed = true,
            ),
        )
    }

    @Test
    fun requiredBlePermissionsBranchAtApiThirtyOne() {
        assertEquals(
            setOf(BlePermissionKind.LEGACY_LOCATION),
            BlePermissionPolicy.requiredPermissionsFor(sdkInt = 30),
        )
        assertEquals(
            setOf(
                BlePermissionKind.SCAN,
                BlePermissionKind.ADVERTISE,
                BlePermissionKind.CONNECT,
            ),
            BlePermissionPolicy.requiredPermissionsFor(sdkInt = 31),
        )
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
