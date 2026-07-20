package com.ai3dcompanion.acceptance.metrics

import android.os.PowerManager
import com.ai3dcompanion.acceptance.model.CheckStatus

data class ThermalDecision(
    val stopStress: Boolean,
    val status: CheckStatus,
    val code: String?,
    val operationErrorCodes: List<String> = emptyList(),
)

class ThermalMonitor {
    fun handleStatus(
        status: Int?,
        preservePartialReport: () -> Unit,
        stopStress: () -> Unit,
    ): ThermalDecision {
        if (status == null || status < PowerManager.THERMAL_STATUS_NONE) {
            return ThermalDecision(
                stopStress = false,
                status = CheckStatus.NOT_RUN,
                code = "thermal_unavailable",
            )
        }
        if (status < PowerManager.THERMAL_STATUS_SEVERE) {
            return ThermalDecision(stopStress = false, status = CheckStatus.PASS, code = null)
        }

        val operationErrorCodes = mutableListOf<String>()
        try {
            preservePartialReport()
        } catch (_: Exception) {
            operationErrorCodes += "thermal_partial_report_preserve_failed"
        }
        try {
            stopStress()
        } catch (_: Exception) {
            operationErrorCodes += "thermal_stress_stop_failed"
        }
        return ThermalDecision(
            stopStress = true,
            status = CheckStatus.FAILED,
            code = "thermal_severe",
            operationErrorCodes = operationErrorCodes.toList(),
        )
    }
}
