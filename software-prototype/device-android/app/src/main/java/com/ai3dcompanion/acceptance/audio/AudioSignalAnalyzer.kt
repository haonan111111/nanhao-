package com.ai3dcompanion.acceptance.audio

import java.nio.ByteBuffer
import java.nio.ByteOrder

/**
 * Pure, side-effect-free analysis of signed 16-bit little-endian PCM.
 *
 * The analyzer only ever copies aggregate statistics out of the input buffer;
 * it never retains the original PCM bytes, so callers may reuse or clear the
 * source array immediately after [analyze] returns.
 */
data class AudioAnalysis(
    val sampleCount: Int,
    val rms: Double,
    val peak: Int,
    val nonZeroSampleCount: Int,
    val clippedSampleRatio: Double,
)

object AudioSignalAnalyzer {
    private const val CLIP_RAIL = 32767

    fun analyze(pcm16Le: ByteArray): AudioAnalysis {
        val sampleCount = pcm16Le.size / 2
        if (sampleCount == 0) {
            return AudioAnalysis(0, 0.0, 0, 0, 0.0)
        }
        val buffer = ByteBuffer.wrap(pcm16Le).order(ByteOrder.LITTLE_ENDIAN)
        var sumSquares = 0.0
        var peak = 0
        var nonZero = 0
        var clipped = 0
        repeat(sampleCount) {
            val sample = buffer.short.toInt()
            val magnitude = kotlin.math.abs(sample)
            if (magnitude > peak) peak = magnitude
            if (sample != 0) nonZero++
            if (magnitude >= CLIP_RAIL) clipped++
            sumSquares += sample.toDouble() * sample.toDouble()
        }
        val rms = kotlin.math.sqrt(sumSquares / sampleCount)
        return AudioAnalysis(
            sampleCount = sampleCount,
            rms = rms,
            peak = peak,
            nonZeroSampleCount = nonZero,
            clippedSampleRatio = clipped.toDouble() / sampleCount,
        )
    }
}
