package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus

data class ReconnectAssessment(
    val status: CheckStatus,
    val code: String,
    val interruptionStartedAtEpochMs: Long?,
    val networkAvailableAtEpochMs: Long?,
    val backendConnectedAtEpochMs: Long?,
    val reconnectDurationMs: Long?,
)

class ReconnectTracker {
    private var interruptionStartedAtEpochMs: Long? = null
    private var networkAvailableAtEpochMs: Long? = null
    private var backendConnectedAtEpochMs: Long? = null
    private var terminalAssessment: ReconnectAssessment? = null

    @Synchronized
    fun beginIntentionalInterruption(atEpochMs: Long): ReconnectAssessment {
        terminalAssessment?.let { return it }
        if (interruptionStartedAtEpochMs != null) return currentAssessment()
        if (atEpochMs < 0L) return terminateNotRun("reconnect_time_invalid")

        interruptionStartedAtEpochMs = atEpochMs
        return currentAssessment()
    }

    @Synchronized
    fun networkAvailable(atEpochMs: Long): ReconnectAssessment {
        terminalAssessment?.let { return it }
        val interruptionStartedAt = interruptionStartedAtEpochMs
            ?: return currentAssessment()
        if (networkAvailableAtEpochMs != null) return currentAssessment()

        networkAvailableAtEpochMs = atEpochMs
        if (atEpochMs < 0L || atEpochMs < interruptionStartedAt) {
            return terminateNotRun("reconnect_time_invalid")
        }
        return currentAssessment()
    }

    @Synchronized
    fun backendConnected(atEpochMs: Long): ReconnectAssessment {
        terminalAssessment?.let { return it }
        if (interruptionStartedAtEpochMs == null) return currentAssessment()
        if (backendConnectedAtEpochMs != null) return currentAssessment()

        backendConnectedAtEpochMs = atEpochMs
        val networkAvailableAt = networkAvailableAtEpochMs
            ?: return terminateNotRun("reconnect_event_order_invalid")
        if (atEpochMs < 0L || atEpochMs < networkAvailableAt) {
            return terminateNotRun("reconnect_time_invalid")
        }

        val durationMs = atEpochMs - networkAvailableAt
        val assessment = ReconnectAssessment(
            status = if (durationMs <= RECONNECT_LIMIT_MS) CheckStatus.PASS else CheckStatus.FAILED,
            code = if (durationMs <= RECONNECT_LIMIT_MS) {
                "backend_reconnected_within_limit"
            } else {
                "backend_reconnect_limit_exceeded"
            },
            interruptionStartedAtEpochMs = interruptionStartedAtEpochMs,
            networkAvailableAtEpochMs = networkAvailableAtEpochMs,
            backendConnectedAtEpochMs = backendConnectedAtEpochMs,
            reconnectDurationMs = durationMs,
        )
        terminalAssessment = assessment
        return assessment
    }

    private fun terminateNotRun(code: String): ReconnectAssessment = ReconnectAssessment(
        status = CheckStatus.NOT_RUN,
        code = code,
        interruptionStartedAtEpochMs = interruptionStartedAtEpochMs,
        networkAvailableAtEpochMs = networkAvailableAtEpochMs,
        backendConnectedAtEpochMs = backendConnectedAtEpochMs,
        reconnectDurationMs = null,
    ).also { terminalAssessment = it }

    private fun currentAssessment(): ReconnectAssessment = when {
        interruptionStartedAtEpochMs == null -> ReconnectAssessment(
            status = CheckStatus.NOT_RUN,
            code = "intentional_interruption_not_started",
            interruptionStartedAtEpochMs = null,
            networkAvailableAtEpochMs = null,
            backendConnectedAtEpochMs = null,
            reconnectDurationMs = null,
        )

        networkAvailableAtEpochMs == null -> ReconnectAssessment(
            status = CheckStatus.NOT_RUN,
            code = "network_recovery_pending",
            interruptionStartedAtEpochMs = interruptionStartedAtEpochMs,
            networkAvailableAtEpochMs = null,
            backendConnectedAtEpochMs = null,
            reconnectDurationMs = null,
        )

        else -> ReconnectAssessment(
            status = CheckStatus.NOT_RUN,
            code = "backend_reconnect_pending",
            interruptionStartedAtEpochMs = interruptionStartedAtEpochMs,
            networkAvailableAtEpochMs = networkAvailableAtEpochMs,
            backendConnectedAtEpochMs = null,
            reconnectDurationMs = null,
        )
    }

    private companion object {
        const val RECONNECT_LIMIT_MS = 60_000L
    }
}
