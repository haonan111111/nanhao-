package com.ai3dcompanion.acceptance.audio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder

class AudioSignalAnalyzerTest {
    @Test
    fun silenceReportsZeroEnergyAndNoClip() {
        val pcm = pcmOf(samples = IntArray(1024) { 0 })

        val analysis = AudioSignalAnalyzer.analyze(pcm)

        assertEquals(1024, analysis.sampleCount)
        assertEquals(0.0, analysis.rms, 0.0)
        assertEquals(0, analysis.peak)
        assertEquals(0, analysis.nonZeroSampleCount)
        assertEquals(0.0, analysis.clippedSampleRatio, 0.0)
    }

    @Test
    fun normalSignalReportsEnergyWithoutClip() {
        // Moderate sine well below the 16-bit rail.
        val samples = IntArray(4096) { i ->
            (Math.sin(2.0 * Math.PI * i / 32.0) * 10000.0).toInt().coerceIn(-32767, 32767)
        }
        val pcm = pcmOf(samples)

        val analysis = AudioSignalAnalyzer.analyze(pcm)

        assertTrue("rms should be positive", analysis.rms > 0.0)
        assertTrue("peak should be positive and below rail", analysis.peak in 1..32767)
        assertTrue("most samples should be non-zero", analysis.nonZeroSampleCount > 3500)
        assertEquals(0.0, analysis.clippedSampleRatio, 0.0)
    }

    @Test
    fun clippedSignalReportsFullClipRatio() {
        val samples = IntArray(2048) { 32767 }
        val pcm = pcmOf(samples)

        val analysis = AudioSignalAnalyzer.analyze(pcm)

        assertEquals(32767, analysis.peak)
        assertEquals(32767.0, analysis.rms, 0.0)
        assertEquals(2048, analysis.nonZeroSampleCount)
        assertEquals(1.0, analysis.clippedSampleRatio, 0.0)
    }

    @Test
    fun partialClipReportsClipRatioBetweenZeroAndOne() {
        val samples = IntArray(2000) { i -> if (i % 2 == 0) 32767 else 5000 }
        val pcm = pcmOf(samples)

        val analysis = AudioSignalAnalyzer.analyze(pcm)

        assertEquals(0.5, analysis.clippedSampleRatio, 0.0)
        assertEquals(32767, analysis.peak)
        assertTrue(analysis.nonZeroSampleCount > 0)
    }

    @Test
    fun analyzerDoesNotRetainInputPcm() {
        // Mutable input: if the analyzer kept a live reference, mutating the
        // source after analysis would change the result. It must not.
        val source = pcmOf(IntArray(512) { 12345 })
        val analysis = AudioSignalAnalyzer.analyze(source)

        // Flip every byte; a correct analyzer already copied only aggregates.
        source.fill(0)

        assertEquals(0.0, analysis.clippedSampleRatio, 0.0)
        assertTrue(analysis.rms > 0.0)
        assertEquals(512, analysis.sampleCount)
    }

    @Test
    fun emptyPcmReportsZeroCounts() {
        val analysis = AudioSignalAnalyzer.analyze(ByteArray(0))

        assertEquals(0, analysis.sampleCount)
        assertEquals(0.0, analysis.rms, 0.0)
        assertEquals(0, analysis.peak)
        assertEquals(0, analysis.nonZeroSampleCount)
        assertEquals(0.0, analysis.clippedSampleRatio, 0.0)
    }

    @Test
    fun oddLengthPcmIgnoresTrailingByte() {
        // 3 bytes -> 1 full 16-bit sample, trailing byte ignored.
        val pcm = pcmOf(intArrayOf(1000)) + byteArrayOf(0x55.toByte())
        val analysis = AudioSignalAnalyzer.analyze(pcm)

        assertEquals(1, analysis.sampleCount)
        assertEquals(1000, analysis.peak)
    }

    private companion object {
        fun pcmOf(samples: IntArray): ByteArray {
            val buffer = ByteBuffer.allocate(samples.size * 2).order(ByteOrder.LITTLE_ENDIAN)
            for (sample in samples) {
                buffer.putShort(sample.toShort())
            }
            return buffer.array()
        }
    }
}
