package com.ai3dcompanion.acceptance.audio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.abs

class StereoToneGeneratorTest {
    @Test
    fun leftToneIsBoundedAndOnlyRoutesToLeftChannel() {
        val frames = frames(StereoToneGenerator.generate(SpeakerChannel.LEFT, 100L))

        assertTrue(frames.any { it.first != 0.toShort() })
        assertTrue(frames.all { it.second == 0.toShort() })
        assertTrue(frames.maxOf { abs(it.first.toInt()) } <= (0.3 * Short.MAX_VALUE).toInt())
    }

    @Test
    fun rightToneIsBoundedAndOnlyRoutesToRightChannel() {
        val frames = frames(StereoToneGenerator.generate(SpeakerChannel.RIGHT, 100L))

        assertTrue(frames.all { it.first == 0.toShort() })
        assertTrue(frames.any { it.second != 0.toShort() })
        assertTrue(frames.maxOf { abs(it.second.toInt()) } <= (0.3 * Short.MAX_VALUE).toInt())
    }

    @Test
    fun toneIsApproximately440Hz() {
        val left = frames(StereoToneGenerator.generate(SpeakerChannel.LEFT, 1_000L))
            .map { it.first.toInt() }
        val risingZeroCrossings = left.zipWithNext().count { (a, b) -> a <= 0 && b > 0 }

        assertTrue("expected about 440 cycles, got $risingZeroCrossings", risingZeroCrossings in 439..441)
    }

    @Test
    fun channelToneIsCappedAtThreeSeconds() {
        val pcm = StereoToneGenerator.generate(SpeakerChannel.LEFT, 30_000L)

        assertEquals(44_100 * 3 * 4, pcm.size)
    }

    private fun frames(pcm: ByteArray): List<Pair<Short, Short>> {
        val buffer = ByteBuffer.wrap(pcm).order(ByteOrder.LITTLE_ENDIAN)
        return buildList(pcm.size / 4) {
            while (buffer.remaining() >= 4) {
                add(buffer.short to buffer.short)
            }
        }
    }
}
