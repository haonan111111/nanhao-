package com.ai3dcompanion.acceptance.audio

import com.ai3dcompanion.acceptance.model.CheckStatus

/**
 * Which physical speaker channel a test tone is routed to.
 */
enum class SpeakerChannel { LEFT, RIGHT }

/**
 * Result of a single audio acceptance check.
 *
 * @param status PASS when the local check succeeded, NOT_RUN when the device or
 *   emulator could not provide the needed input (never silently treated as a
 *   pass), FAILED when a hard configuration error occurred.
 * @param code stable machine-readable code for reporting.
 * @param channel the channel this result applies to, or null for capture.
 * @param analysis PCM statistics when the controller produced or observed audio.
 * @param temporaryAudioKept true if a temporary audio file is currently on disk.
 * @param aecAvailable whether AcousticEchoCanceler.isAvailable() reported true.
 * @param aecEnabled null when unavailable or not attempted; otherwise whether an
 *   instance for the active audio session was enabled successfully.
 * @param nsAvailable whether NoiseSuppressor.isAvailable() reported true.
 * @param nsEnabled null when unavailable or not attempted; otherwise whether an
 *   instance for the active audio session was enabled successfully.
 * @param message optional human-readable detail.
 */
data class AudioTestResult(
    val status: CheckStatus,
    val code: String,
    val channel: SpeakerChannel? = null,
    val analysis: AudioAnalysis? = null,
    val temporaryAudioKept: Boolean = false,
    val aecAvailable: Boolean? = null,
    val aecEnabled: Boolean? = null,
    val nsAvailable: Boolean? = null,
    val nsEnabled: Boolean? = null,
    val message: String? = null,
)

/** Optional capability implemented by controllers that can cancel active capture. */
interface CancellableAudioCapture {
    fun cancelCapture()
}

/**
 * Compatibility extension: existing [AudioTestController] implementations do
 * not need to add a method, while cancellable implementations can opt in.
 */
fun AudioTestController.cancelCapture() {
    (this as? CancellableAudioCapture)?.cancelCapture()
}

/**
 * Hardware-agnostic audio acceptance contract. The Android implementation lives
 * in [AndroidAudioTestController]; a mock can stand in for unit tests.
 */
interface AudioTestController {
    /**
     * Capture microphone audio for up to [durationMs] milliseconds.
     * The implementation caps the duration and never overrides system volume.
     * Returns NOT_RUN when the device/emulator cannot provide microphone input.
     */
    fun captureFor(durationMs: Long): AudioTestResult

    /**
     * Play a bounded 440 Hz test tone on a single [channel] for up to
     * [durationMs] milliseconds. Always releases the audio track afterwards.
     */
    fun playChannel(channel: SpeakerChannel, durationMs: Long): AudioTestResult

    /**
     * Remove any temporary audio file produced by an explicit playback request.
     * Returns true when a file was removed.
     */
    fun deleteTemporaryAudio(): Boolean
}
