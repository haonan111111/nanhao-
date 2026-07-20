package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import java.util.concurrent.CountDownLatch
import java.util.concurrent.ExecutionException
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException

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
            setOf(BlePermissionKind.SCAN, BlePermissionKind.CONNECT)
        } else {
            setOf(BlePermissionKind.LEGACY_LOCATION)
        }
}

enum class BleOperationOutcome {
    NOT_ATTEMPTED,
    STARTED_AND_STOPPED,
    START_FAILED,
    START_TIMEOUT,
    STOP_TIMEOUT,
    CANCELLED,
    EXCEPTION,
    STOP_FAILED,
}

data class BleAssessment(
    val status: CheckStatus,
    val code: String,
)

interface BleOperationCallback {
    fun failed()
}

interface BleOperation {
    fun start(callback: BleOperationCallback)
    fun stop()
}

class BoundedBleOperationRunner(
    private val monotonicNanos: () -> Long = System::nanoTime,
    private val executorFactory: () -> ExecutorService = {
        Executors.newCachedThreadPool { runnable ->
            Thread(runnable, "ble-operation").apply { isDaemon = true }
        }
    },
    private val awaitObservation: (CountDownLatch, Long) -> Boolean = { latch, timeoutNanos ->
        latch.await(timeoutNanos, TimeUnit.NANOSECONDS)
    },
) {
    fun run(
        operation: BleOperation,
        timeoutMs: Long = MAX_OPERATION_DURATION_MS,
    ): BleOperationOutcome {
        val budgetNanos = TimeUnit.MILLISECONDS.toNanos(
            timeoutMs.coerceIn(1L, MAX_OPERATION_DURATION_MS),
        )
        val startedAtNanos = monotonicNanos()
        val callbackLock = Any()
        val failureLatch = CountDownLatch(1)
        var acceptingCallbacks = true
        var failureObserved = false
        val callback = object : BleOperationCallback {
            override fun failed() {
                synchronized(callbackLock) {
                    if (acceptingCallbacks) {
                        failureObserved = true
                        failureLatch.countDown()
                    }
                }
            }
        }

        var executor: ExecutorService? = null
        var outcome: BleOperationOutcome? = null
        var pendingError: Error? = null
        var restoreInterrupt = false

        try {
            executor = executorFactory()
            val startFuture = executor.submit { operation.start(callback) }
            when (val startResult = awaitFuture(
                startFuture,
                remainingNanos(startedAtNanos, budgetNanos),
            )) {
                TimedCallResult.SUCCESS -> Unit
                TimedCallResult.TIMEOUT -> outcome = BleOperationOutcome.START_TIMEOUT
                TimedCallResult.INTERRUPTED -> {
                    outcome = BleOperationOutcome.CANCELLED
                    restoreInterrupt = true
                }
                TimedCallResult.EXCEPTION -> outcome = synchronized(callbackLock) {
                    if (failureObserved) BleOperationOutcome.START_FAILED else BleOperationOutcome.EXCEPTION
                }
                is TimedCallResult.FATAL -> pendingError = startResult.error
            }

            if (outcome == null && pendingError == null) {
                val observationNanos = minOf(
                    OBSERVATION_WINDOW_NANOS,
                    remainingNanos(startedAtNanos, budgetNanos),
                )
                if (observationNanos <= 0L) {
                    outcome = BleOperationOutcome.START_TIMEOUT
                } else {
                    try {
                        awaitObservation(failureLatch, observationNanos)
                        outcome = synchronized(callbackLock) {
                            acceptingCallbacks = false
                            if (failureObserved) BleOperationOutcome.START_FAILED else null
                        }
                    } catch (_: InterruptedException) {
                        outcome = BleOperationOutcome.CANCELLED
                        restoreInterrupt = true
                    } catch (_: Exception) {
                        outcome = BleOperationOutcome.EXCEPTION
                    } catch (error: Error) {
                        pendingError = error
                    }
                }
            }
        } catch (_: InterruptedException) {
            outcome = BleOperationOutcome.CANCELLED
            restoreInterrupt = true
        } catch (_: Exception) {
            outcome = synchronized(callbackLock) {
                if (failureObserved) BleOperationOutcome.START_FAILED else BleOperationOutcome.EXCEPTION
            }
        } catch (error: Error) {
            pendingError = error
        } finally {
            synchronized(callbackLock) {
                acceptingCallbacks = false
            }

            val activeExecutor = executor
            if (activeExecutor != null) {
                try {
                    val stopFuture = activeExecutor.submit { operation.stop() }
                    when (val stopResult = awaitFuture(
                        stopFuture,
                        remainingNanos(startedAtNanos, budgetNanos),
                    )) {
                        TimedCallResult.SUCCESS -> if (outcome == null && pendingError == null) {
                            outcome = BleOperationOutcome.STARTED_AND_STOPPED
                        }
                        TimedCallResult.TIMEOUT -> if (outcome == null && pendingError == null) {
                            outcome = BleOperationOutcome.STOP_TIMEOUT
                        }
                        TimedCallResult.INTERRUPTED -> {
                            if (outcome == null && pendingError == null) {
                                outcome = BleOperationOutcome.CANCELLED
                            }
                            restoreInterrupt = true
                        }
                        TimedCallResult.EXCEPTION -> if (outcome == null && pendingError == null) {
                            outcome = BleOperationOutcome.STOP_FAILED
                        }
                        is TimedCallResult.FATAL -> if (pendingError == null) {
                            pendingError = stopResult.error
                        }
                    }
                } catch (_: Exception) {
                    if (outcome == null && pendingError == null) {
                        outcome = BleOperationOutcome.STOP_FAILED
                    }
                } catch (error: Error) {
                    if (pendingError == null) pendingError = error
                } finally {
                    try {
                        activeExecutor.shutdownNow()
                    } catch (_: Exception) {
                        if (outcome == null && pendingError == null) {
                            outcome = BleOperationOutcome.STOP_FAILED
                        }
                    } catch (error: Error) {
                        if (pendingError == null) pendingError = error
                    }
                }
            }

            if (restoreInterrupt) Thread.currentThread().interrupt()
        }

        pendingError?.let { throw it }
        return outcome ?: BleOperationOutcome.STOP_FAILED
    }

    private fun remainingNanos(startedAtNanos: Long, budgetNanos: Long): Long {
        val elapsedNanos = (monotonicNanos() - startedAtNanos).coerceAtLeast(0L)
        return (budgetNanos - elapsedNanos).coerceAtLeast(0L)
    }

    private fun awaitFuture(future: Future<*>, timeoutNanos: Long): TimedCallResult {
        if (timeoutNanos <= 0L) {
            future.cancel(true)
            return TimedCallResult.TIMEOUT
        }
        return try {
            future.get(timeoutNanos, TimeUnit.NANOSECONDS)
            TimedCallResult.SUCCESS
        } catch (_: TimeoutException) {
            future.cancel(true)
            TimedCallResult.TIMEOUT
        } catch (_: InterruptedException) {
            future.cancel(true)
            TimedCallResult.INTERRUPTED
        } catch (failure: ExecutionException) {
            when (val cause = failure.cause) {
                is Error -> TimedCallResult.FATAL(cause)
                else -> TimedCallResult.EXCEPTION
            }
        } catch (_: Exception) {
            TimedCallResult.EXCEPTION
        } catch (error: Error) {
            TimedCallResult.FATAL(error)
        }
    }

    private sealed interface TimedCallResult {
        data object SUCCESS : TimedCallResult
        data object TIMEOUT : TimedCallResult
        data object INTERRUPTED : TimedCallResult
        data object EXCEPTION : TimedCallResult
        data class FATAL(val error: Error) : TimedCallResult
    }

    private companion object {
        const val MAX_OPERATION_DURATION_MS = 5_000L
        val OBSERVATION_WINDOW_NANOS: Long = TimeUnit.MILLISECONDS.toNanos(400L)
    }
}

object BleCheckPolicy {
    fun assess(
        capability: BleCapability,
        permission: BlePermissionState,
        operation: BleOperationOutcome,
        physicalSampleConfirmed: Boolean,
        runtimeEmulatorLike: Boolean,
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

        if (physicalSampleConfirmed && runtimeEmulatorLike) {
            return BleAssessment(CheckStatus.NOT_RUN, "physical_verification_required")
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
            BleOperationOutcome.STARTED_AND_STOPPED -> if (
                physicalSampleConfirmed && !runtimeEmulatorLike
            ) {
                BleAssessment(CheckStatus.PASS, "ble_operation_pass")
            } else {
                BleAssessment(CheckStatus.NOT_RUN, "physical_verification_required")
            }
            BleOperationOutcome.START_FAILED ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_start_failed")
            BleOperationOutcome.START_TIMEOUT ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_start_timeout")
            BleOperationOutcome.STOP_TIMEOUT ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_stop_timeout")
            BleOperationOutcome.CANCELLED ->
                BleAssessment(CheckStatus.NOT_RUN, "ble_operation_cancelled")
            BleOperationOutcome.EXCEPTION ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_failed")
            BleOperationOutcome.STOP_FAILED ->
                BleAssessment(CheckStatus.FAILED, "ble_operation_stop_failed")
        }
    }
}
