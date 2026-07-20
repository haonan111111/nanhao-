package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicReference

enum class BleCapability {
    AVAILABLE,
    ADAPTER_ABSENT,
    ADAPTER_DISABLED,
    OPERATION_UNSUPPORTED,
    CHECK_FAILED,
}

enum class BlePermissionState {
    GRANTED,
    MISSING_REQUIRED,
    CHECK_FAILED,
}

enum class BlePermissionKind {
    LEGACY_LOCATION,
    SCAN,
    ADVERTISE,
    CONNECT,
}

object BlePermissionPolicy {
    fun requiredPermissionsFor(sdkInt: Int): Set<BlePermissionKind> =
        if (sdkInt >= 31) {
            setOf(
                BlePermissionKind.SCAN,
                BlePermissionKind.ADVERTISE,
                BlePermissionKind.CONNECT,
            )
        } else {
            setOf(BlePermissionKind.LEGACY_LOCATION)
        }
}

enum class BleOperationOutcome {
    NOT_ATTEMPTED,
    STARTED_AND_STOPPED,
    START_FAILED,
    TIMED_OUT,
    CANCELLED,
    EXCEPTION,
    STOP_FAILED,
}

data class BleAssessment(
    val status: CheckStatus,
    val code: String,
)

interface BleOperationCallback {
    fun succeeded()
    fun failed()
}

interface BleOperation {
    fun start(callback: BleOperationCallback)
    fun stop()
}

class BoundedBleOperationRunner(
    private val awaitCompletion: (CountDownLatch, Long) -> Boolean = { latch, timeoutMs ->
        latch.await(timeoutMs, TimeUnit.MILLISECONDS)
    },
) {
    fun run(
        operation: BleOperation,
        timeoutMs: Long = MAX_OPERATION_DURATION_MS,
    ): BleOperationOutcome {
        val completion = AtomicReference<BleOperationOutcome?>(null)
        val completionLatch = CountDownLatch(1)
        val acceptingCallbacks = AtomicBoolean(true)
        val callback = object : BleOperationCallback {
            override fun succeeded() {
                complete(BleOperationOutcome.STARTED_AND_STOPPED)
            }

            override fun failed() {
                complete(BleOperationOutcome.START_FAILED)
            }

            private fun complete(candidate: BleOperationOutcome) {
                if (acceptingCallbacks.get() && completion.compareAndSet(null, candidate)) {
                    completionLatch.countDown()
                }
            }
        }
        var outcome: BleOperationOutcome? = null
        var restoreInterrupt = false

        try {
            operation.start(callback)
            outcome = completion.get()
            if (outcome == null) {
                val completed = awaitCompletion(
                    completionLatch,
                    timeoutMs.coerceIn(1L, MAX_OPERATION_DURATION_MS),
                )
                outcome = completion.get() ?: if (completed) {
                    BleOperationOutcome.START_FAILED
                } else {
                    BleOperationOutcome.TIMED_OUT
                }
            }
        } catch (_: InterruptedException) {
            outcome = BleOperationOutcome.CANCELLED
            restoreInterrupt = true
        } catch (_: Throwable) {
            outcome = completion.get() ?: BleOperationOutcome.EXCEPTION
        } finally {
            acceptingCallbacks.set(false)
            try {
                operation.stop()
            } catch (_: Throwable) {
                outcome = BleOperationOutcome.STOP_FAILED
            }
            if (restoreInterrupt) Thread.currentThread().interrupt()
        }

        return outcome ?: BleOperationOutcome.TIMED_OUT
    }

    private companion object {
        const val MAX_OPERATION_DURATION_MS = 5_000L
    }
}

object BleCheckPolicy {
    fun assess(
        capability: BleCapability,
        permission: BlePermissionState,
        operation: BleOperationOutcome,
        physicalSampleConfirmed: Boolean,
    ): BleAssessment {
        if (permission != BlePermissionState.GRANTED) {
            return BleAssessment(
                status = CheckStatus.BLOCKED,
                code = if (permission == BlePermissionState.MISSING_REQUIRED) {
                    "ble_permission_missing"
                } else {
                    "ble_permission_check_failed"
                },
            )
        }

        when (capability) {
            BleCapability.ADAPTER_ABSENT ->
                return BleAssessment(CheckStatus.NOT_RUN, "ble_adapter_absent")
            BleCapability.ADAPTER_DISABLED ->
                return BleAssessment(CheckStatus.NOT_RUN, "ble_adapter_disabled")
            BleCapability.OPERATION_UNSUPPORTED ->
                return BleAssessment(CheckStatus.NOT_RUN, "ble_operation_unsupported")
            BleCapability.CHECK_FAILED ->
                return BleAssessment(CheckStatus.NOT_RUN, "ble_capability_check_failed")
            BleCapability.AVAILABLE -> Unit
        }

        return when (operation) {
            BleOperationOutcome.NOT_ATTEMPTED ->
                BleAssessment(CheckStatus.NOT_RUN, "ble_operation_not_attempted")
            BleOperationOutcome.STARTED_AND_STOPPED -> if (physicalSampleConfirmed) {
                BleAssessment(CheckStatus.PASS, "ble_operation_pass")
            } else {
                BleAssessment(CheckStatus.NOT_RUN, "physical_verification_required")
            }
            BleOperationOutcome.START_FAILED ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_start_failed")
            BleOperationOutcome.TIMED_OUT ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_timeout")
            BleOperationOutcome.CANCELLED ->
                BleAssessment(CheckStatus.NOT_RUN, "ble_operation_cancelled")
            BleOperationOutcome.EXCEPTION ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_failed")
            BleOperationOutcome.STOP_FAILED ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_stop_failed")
        }
    }
}
