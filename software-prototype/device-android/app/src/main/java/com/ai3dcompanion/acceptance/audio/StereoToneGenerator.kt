package com.ai3dcompanion.acceptance.audio

import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sin

internal object StereoToneGenerator {
    private const val SAMPLE_RATE = 44_100
    private const val FREQUENCY_HZ = 440.0
    private const val MAX_DURATION_MS = 3_000L
    private const val AMPLITUDE = (0.3 * Short.MAX_VALUE).toInt()

    fun generate(channel: SpeakerChannel, durationMs: Long): ByteArray {
        val boundedMs = durationMs.coerceIn(1L, MAX_DURATION_MS)
        val frameCount = (boundedMs * SAMPLE_RATE / 1_000L).toInt()
        val stereo = ByteBuffer.allocate(frameCount * BYTES_PER_STEREO_FRAME)
            .order(ByteOrder.LITTLE_ENDIAN)
        repeat(frameCount) { frame ->
            val sample = (sin(2.0 * Math.PI * frame * FREQUENCY_HZ / SAMPLE_RATE) * AMPLITUDE)
                .toInt()
                .toShort()
            when (channel) {
                SpeakerChannel.LEFT -> {
                    stereo.putShort(sample)
                    stereo.putShort(0)
                }
                SpeakerChannel.RIGHT -> {
                    stereo.putShort(0)
                    stereo.putShort(sample)
                }
            }
        }
        return stereo.array()
    }

    private const val BYTES_PER_STEREO_FRAME = 4
}
