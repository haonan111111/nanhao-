package com.ai3dcompanion.acceptance.audio

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Test

class AudioCapturePolicyTest {
    @Test
    fun cancelledCaptureNeverPasses() {
        val assessment = AudioCapturePolicy.assess(
            cancelled = true,
            readError = null,
            analysis = signalAnalysis(),
        )

        assertEquals(CheckStatus.NOT_RUN, assessment.status)
        assertEquals("capture_cancelled", assessment.code)
    }

    @Test
    fun negativeReadIsReportedAsReadFailure() {
        val assessment = AudioCapturePolicy.assess(
            cancelled = false,
            readError = -3,
            analysis = AudioSignalAnalyzer.analyze(ByteArray(0)),
        )

        assertEquals(CheckStatus.NOT_RUN, assessment.status)
        assertEquals("capture_read_failed", assessment.code)
    }

    @Test
    fun zeroLengthCaptureIsNoSignal() {
        val assessment = AudioCapturePolicy.assess(
            cancelled = false,
            readError = null,
            analysis = AudioSignalAnalyzer.analyze(ByteArray(0)),
        )

        assertEquals(CheckStatus.NOT_RUN, assessment.status)
        assertEquals("capture_no_signal", assessment.code)
    }

    @Test
    fun silentCaptureIsNoSignal() {
        val assessment = AudioCapturePolicy.assess(
            cancelled = false,
            readError = null,
            analysis = AudioSignalAnalyzer.analyze(ByteArray(320)),
        )

        assertEquals(CheckStatus.NOT_RUN, assessment.status)
        assertEquals("capture_no_signal", assessment.code)
    }

    @Test
    fun positiveNonZeroCapturePassesLocalSignalCheck() {
        val assessment = AudioCapturePolicy.assess(
            cancelled = false,
            readError = null,
            analysis = signalAnalysis(),
        )

        assertEquals(CheckStatus.PASS, assessment.status)
        assertEquals("capture_ok", assessment.code)
    }

    private fun signalAnalysis(): AudioAnalysis = AudioAnalysis(
        sampleCount = 2,
        rms = 100.0,
        peak = 100,
        nonZeroSampleCount = 2,
        clippedSampleRatio = 0.0,
    )
}
