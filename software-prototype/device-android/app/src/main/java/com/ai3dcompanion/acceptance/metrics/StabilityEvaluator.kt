package com.ai3dcompanion.acceptance.metrics

import android.os.PowerManager
import com.ai3dcompanion.acceptance.model.CheckStatus

data class StabilityEvaluation(
    val status: CheckStatus,
    val memoryRatio: Double?,
    val stopStress: Boolean,
    val code: String,
)

object StabilityEvaluator {
    private val requiredMetricFields = setOf(
        SystemMetricsSnapshot.FIELD_TOTAL_MEMORY_BYTES,
        SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES,
        SystemMetricsSnapshot.FIELD_APP_PSS_KB,
        SystemMetricsSnapshot.FIELD_PROCESS_CPU_TIME_MS,
    )

    fun evaluate(
        baseline: SystemMetricsSnapshot,
        end: SystemMetricsSnapshot,
        thermalHistory: List<Int?>,
    ): StabilityEvaluation {
        if (thermalHistory.filterNotNull().any { it >= PowerManager.THERMAL_STATUS_SEVERE }) {
            return StabilityEvaluation(
                status = CheckStatus.FAILED,
                memoryRatio = memoryRatioOrNull(baseline.appPssKb, end.appPssKb),
                stopStress = true,
                code = "thermal_severe",
            )
        }
        if (thermalHistory.isEmpty() || thermalHistory.any {
                it == null || it < PowerManager.THERMAL_STATUS_NONE
            }
        ) {
            return notRun("thermal_unavailable")
        }
        if (hasUnavailableRequiredMetrics(baseline) || hasUnavailableRequiredMetrics(end)) {
            return notRun("metrics_unavailable")
        }
        if (!hasValidRequiredMetrics(baseline, isBaseline = true) ||
            !hasValidRequiredMetrics(end, isBaseline = false)
        ) {
            return notRun("metrics_invalid")
        }
        if (end.capturedAtEpochMillis < baseline.capturedAtEpochMillis ||
            end.processCpuTimeMs!! < baseline.processCpuTimeMs!!
        ) {
            return notRun("metrics_invalid")
        }

        val baselinePss = baseline.appPssKb!!
        val endPss = end.appPssKb!!
        val memoryRatio = endPss.toDouble() / baselinePss.toDouble()
        val growthAllowance = baselinePss / 5L
        val threshold = if (baselinePss > Long.MAX_VALUE - growthAllowance) {
            Long.MAX_VALUE
        } else {
            baselinePss + growthAllowance
        }
        return if (endPss > threshold) {
            StabilityEvaluation(
                status = CheckStatus.FAILED,
                memoryRatio = memoryRatio,
                stopStress = false,
                code = "memory_growth_exceeded",
            )
        } else {
            StabilityEvaluation(
                status = CheckStatus.PASS,
                memoryRatio = memoryRatio,
                stopStress = false,
                code = "stability_pass",
            )
        }
    }

    private fun hasUnavailableRequiredMetrics(snapshot: SystemMetricsSnapshot): Boolean =
        snapshot.totalMemoryBytes == null ||
            snapshot.availableMemoryBytes == null ||
            snapshot.appPssKb == null ||
            snapshot.processCpuTimeMs == null ||
            snapshot.unavailableFieldCodes.any(requiredMetricFields::contains)

    private fun hasValidRequiredMetrics(
        snapshot: SystemMetricsSnapshot,
        isBaseline: Boolean,
    ): Boolean {
        val totalMemory = snapshot.totalMemoryBytes!!
        val availableMemory = snapshot.availableMemoryBytes!!
        val appPss = snapshot.appPssKb!!
        val processCpuTime = snapshot.processCpuTimeMs!!
        return totalMemory > 0L &&
            availableMemory in 0L..totalMemory &&
            (if (isBaseline) appPss > 0L else appPss >= 0L) &&
            processCpuTime >= 0L
    }

    private fun memoryRatioOrNull(baselinePss: Long?, endPss: Long?): Double? =
        if (baselinePss != null && baselinePss > 0L && endPss != null && endPss >= 0L) {
            endPss.toDouble() / baselinePss.toDouble()
        } else {
            null
        }

    private fun notRun(code: String): StabilityEvaluation = StabilityEvaluation(
        status = CheckStatus.NOT_RUN,
        memoryRatio = null,
        stopStress = false,
        code = code,
    )
}
