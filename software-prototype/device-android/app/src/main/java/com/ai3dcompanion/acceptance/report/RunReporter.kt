package com.ai3dcompanion.acceptance.report

import com.ai3dcompanion.acceptance.identity.DeviceIdentity
import com.ai3dcompanion.acceptance.model.AcceptanceCheck
import com.ai3dcompanion.acceptance.model.AcceptanceReport
import com.ai3dcompanion.acceptance.model.CheckStatus
import java.io.File
import java.time.Instant
import java.util.concurrent.ConcurrentHashMap

/**
 * Accumulates the checks and metrics produced while the agent processes commands
 * during a single run (one agent start = one [runId]) and persists them as
 * `hardware.acceptance.v1` reports.
 *
 * [writeActive] writes an in-progress report (`endedAt = null`) that the retention
 * policy never evicts, while [finalize] writes the completed report (`endedAt`
 * set) which is eligible for the 50-report retention window. Checks are keyed by
 * id and de-duplicated on overwrite, so command retries replace rather than
 * duplicate prior results.
 */
class RunReporter(
    val runId: String,
    private val identity: DeviceIdentity,
    private val reportStore: AcceptanceReportStore,
    private val clock: () -> Long = { System.currentTimeMillis() },
) {
    private val startedAt = Instant.ofEpochMilli(clock()).toString()
    private val checks = ConcurrentHashMap<String, AcceptanceCheck>()
    private val metrics = ConcurrentHashMap<String, Double>()

    fun addCheck(check: AcceptanceCheck) {
        checks[check.id] = check
    }

    fun addMetric(name: String, value: Double) {
        require(value.isFinite()) { "metric_value_must_be_finite" }
        metrics[name] = value
    }

    fun recordCommandChecks(commandId: String, commandChecks: List<AcceptanceCheck>) {
        commandChecks.forEach { check ->
            val id = if (check.id.endsWith("_$commandId") || check.id == commandId) {
                check.id
            } else {
                "${check.id}_$commandId"
            }
            checks[id] = check.copy(id = id)
        }
    }

    fun writeActive(): File? = reportStore.write(buildReport(null))

    fun finalize(): File? = reportStore.write(buildReport(Instant.ofEpochMilli(clock()).toString()))

    private fun buildReport(endedAt: String?): AcceptanceReport = AcceptanceReport(
        runId = runId,
        deviceId = identity.deviceId,
        supplier = identity.supplier,
        sampleId = identity.sampleId,
        boardModel = identity.boardModel,
        firmwareVersion = identity.firmwareVersion,
        appVersion = identity.appVersion,
        androidBuild = identity.androidBuild,
        startedAt = startedAt,
        endedAt = endedAt,
        checks = checks.values.sortedBy { it.id },
        metrics = metrics.toMap(),
        overallStatus = worstStatus(checks.values.toList()),
    )

    private companion object {
        fun worstStatus(checks: List<AcceptanceCheck>): CheckStatus {
            if (checks.isEmpty()) return CheckStatus.NOT_RUN
            var worst = CheckStatus.PASS
            for (check in checks) {
                worst = maxSeverity(worst, check.status)
            }
            return worst
        }

        fun maxSeverity(first: CheckStatus, second: CheckStatus): CheckStatus {
            val order = mapOf(
                CheckStatus.PASS to 0,
                CheckStatus.NOT_RUN to 1,
                CheckStatus.BLOCKED to 2,
                CheckStatus.FAILED to 3,
            )
            return if (order.getValue(first) >= order.getValue(second)) first else second
        }
    }
}
