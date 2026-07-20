package com.ai3dcompanion.acceptance.audio

import com.ai3dcompanion.acceptance.model.CheckStatus

internal data class CaptureAssessment(
    val status: CheckStatus,
    val code: String,
)

internal object AudioCapturePolicy {
    fun assess(
        cancelled: Boolean,
        readError: Int?,
        analysis: AudioAnalysis,
    ): CaptureAssessment = when {
        cancelled -> CaptureAssessment(CheckStatus.NOT_RUN, "capture_cancelled")
        readError != null -> CaptureAssessment(CheckStatus.NOT_RUN, "capture_read_failed")
        analysis.sampleCount == 0 || analysis.nonZeroSampleCount == 0 ->
            CaptureAssessment(CheckStatus.NOT_RUN, "capture_no_signal")
        else -> CaptureAssessment(CheckStatus.PASS, "capture_ok")
    }
}
