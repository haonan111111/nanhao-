package com.ai3dcompanion.acceptance.metrics

import android.os.PowerManager
import com.ai3dcompanion.acceptance.model.CheckStatus

data class ThermalDecision(
    val stopStress: Boolean,
    val status: CheckStatus,
    val code: String?,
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

        try {
            preservePartialReport()
        } catch (_: Exception) {
            throw IllegalStateException("thermal_partial_report_preserve_failed")
        }
        stopStress()
        return ThermalDecision(
            stopStress = true,
            status = CheckStatus.FAILED,
            code = "thermal_severe",
        )
    }
}
