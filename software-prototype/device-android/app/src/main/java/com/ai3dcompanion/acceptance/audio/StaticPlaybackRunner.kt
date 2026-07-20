package com.ai3dcompanion.acceptance.audio

internal enum class StaticPcmState {
    NO_STATIC_DATA,
    INITIALIZED,
    UNAVAILABLE,
}

internal interface StaticPcmOutput {
    val state: StaticPcmState

    fun write(pcm: ByteArray): Int

    fun play()

    fun stop()

    fun release()
}

internal data class StaticPlaybackOutcome(val code: String)

internal class StaticPlaybackRunner(
    private val sleep: (Long) -> Unit,
) {
    fun play(output: StaticPcmOutput, pcm: ByteArray, durationMs: Long): StaticPlaybackOutcome {
        var playbackStarted = false
        return try {
            if (output.state != StaticPcmState.NO_STATIC_DATA) {
                return StaticPlaybackOutcome("playback_unavailable")
            }
            if (output.write(pcm) != pcm.size || output.state != StaticPcmState.INITIALIZED) {
                return StaticPlaybackOutcome("playback_write_failed")
            }
            output.play()
            playbackStarted = true
            sleep(durationMs)
            StaticPlaybackOutcome("playback_requires_physical_verification")
        } catch (_: Exception) {
            StaticPlaybackOutcome("playback_unavailable")
        } finally {
            if (playbackStarted) {
                try {
                    output.stop()
                } catch (_: Exception) {
                    // Release remains mandatory even if stop fails.
                }
            }
            try {
                output.release()
            } catch (_: Exception) {
                // The result already reports the playback path outcome.
            }
        }
    }
}
