package com.ai3dcompanion.acceptance.audio

import org.junit.Assert.assertEquals
import org.junit.Test

class StaticPlaybackRunnerTest {
    @Test
    fun noStaticDataStateWritesBeforePlayingAndAlwaysStopsAndReleases() {
        for (channel in SpeakerChannel.entries) {
            val output = FakeStaticPcmOutput()
            val pcm = StereoToneGenerator.generate(channel, 20L)
            val runner = StaticPlaybackRunner { output.events += "sleep:$it" }

            val outcome = runner.play(output, pcm, 20L)

            assertEquals("playback_requires_physical_verification", outcome.code)
            assertEquals(
                listOf("write:${pcm.size}", "play", "sleep:20", "stop", "release"),
                output.events,
            )
        }
    }

    @Test
    fun incompleteStaticWriteDoesNotPlay() {
        val pcm = ByteArray(64)
        val output = FakeStaticPcmOutput(bytesToWrite = 63)

        val outcome = StaticPlaybackRunner {}.play(output, pcm, 20L)

        assertEquals("playback_write_failed", outcome.code)
        assertEquals(listOf("write:64", "release"), output.events)
    }

    @Test
    fun stateMustBecomeInitializedAfterStaticWrite() {
        val pcm = ByteArray(64)
        val output = FakeStaticPcmOutput(transitionAfterWrite = false)

        val outcome = StaticPlaybackRunner {}.play(output, pcm, 20L)

        assertEquals("playback_write_failed", outcome.code)
        assertEquals(listOf("write:64", "release"), output.events)
    }

    private class FakeStaticPcmOutput(
        private val bytesToWrite: Int? = null,
        private val transitionAfterWrite: Boolean = true,
    ) : StaticPcmOutput {
        override var state: StaticPcmState = StaticPcmState.NO_STATIC_DATA
            private set
        val events = mutableListOf<String>()

        override fun write(pcm: ByteArray): Int {
            events += "write:${pcm.size}"
            val written = bytesToWrite ?: pcm.size
            if (written == pcm.size && transitionAfterWrite) {
                state = StaticPcmState.INITIALIZED
            }
            return written
        }

        override fun play() {
            events += "play"
        }

        override fun stop() {
            events += "stop"
        }

        override fun release() {
            events += "release"
        }
    }
}
