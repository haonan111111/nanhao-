package com.ai3dcompanion.acceptance.audio

import android.media.audiofx.AcousticEchoCanceler
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.NoiseSuppressor
import com.ai3dcompanion.acceptance.model.CheckStatus
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.sin

/**
 * Android-backed [AudioTestController].
 *
 * Design rules (from the acceptance brief):
 * - Microphone capture uses 16 kHz mono PCM 16-bit, capped at [MAX_CAPTURE_MS].
 * - Test tones are a bounded-amplitude 440 Hz sine routed to one channel, capped
 *   at [MAX_TONE_MS]; the audio track is always released.
 * - System volume is never overridden.
 * - AEC/NS availability is reported, never claimed as acoustic-quality-passed.
 * - When the device/emulator cannot provide input, the result is NOT_RUN, never PASS.
 * - Captured audio is held in memory; no temporary file is written during a plain
 *   capture. [deleteTemporaryAudio] removes any temporary file an explicit
 *   playback request created, and is safe to call when none exists.
 */
class AndroidAudioTestController : AudioTestController {
    private var tempFile: File? = null

    override fun captureFor(durationMs: Long): AudioTestResult {
        val cappedMs = durationMs.coerceIn(MIN_CAPTURE_MS, MAX_CAPTURE_MS.toLong())
        val minBuffer = AudioRecord.getMinBufferSize(
            SAMPLE_RATE,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuffer <= 0) {
            return AudioTestResult(CheckStatus.NOT_RUN, "capture_unsupported")
        }
        var record: AudioRecord? = null
        try {
            record = AudioRecord(
                MediaRecorder.AudioSource.MIC,
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                minBuffer,
            )
            if (record.state != AudioRecord.STATE_INITIALIZED) {
                return AudioTestResult(CheckStatus.NOT_RUN, "capture_unavailable")
            }
            val aecAvailable = safeEffectAvailable { AcousticEchoCanceler.isAvailable() }
            val nsAvailable = safeEffectAvailable { NoiseSuppressor.isAvailable() }
            record.startRecording()

            val numBytes = ((cappedMs / 1000.0) * SAMPLE_RATE * 2).toInt()
            val pcm = ByteArray(numBytes)
            var offset = 0
            val deadline = System.currentTimeMillis() + cappedMs + 1000
            while (offset < numBytes && System.currentTimeMillis() < deadline) {
                val toRead = minOf(minBuffer, numBytes - offset)
                val read = record.read(pcm, offset, toRead, AudioRecord.READ_BLOCKING)
                if (read <= 0) break
                offset += read
            }
            val captured = if (offset < numBytes) pcm.copyOf(offset) else pcm
            val analysis = AudioSignalAnalyzer.analyze(captured)
            return AudioTestResult(
                status = CheckStatus.PASS,
                code = "capture_ok",
                analysis = analysis,
                temporaryAudioKept = false,
                aecAvailable = aecAvailable,
                nsAvailable = nsAvailable,
            )
        } catch (_: SecurityException) {
            return AudioTestResult(CheckStatus.NOT_RUN, "capture_permission")
        } catch (_: Exception) {
            return AudioTestResult(CheckStatus.NOT_RUN, "capture_unavailable")
        } finally {
            try {
                record?.stop()
            } catch (_: Exception) {
                // Best-effort stop before release.
            }
            try {
                record?.release()
            } catch (_: Exception) {
                // Best-effort release.
            }
        }
    }

    override fun playChannel(channel: SpeakerChannel, durationMs: Long): AudioTestResult {
        val cappedMs = durationMs.coerceIn(MIN_TONE_MS, MAX_TONE_MS.toLong())
        val numFrames = ((cappedMs / 1000.0) * TONE_RATE).toInt()
        val stereo = ByteBuffer.allocate(numFrames * 4).order(ByteOrder.LITTLE_ENDIAN)
        for (i in 0 until numFrames) {
            val sample = (sin(2.0 * Math.PI * i / TONE_RATE * TONE_FREQUENCY) * TONE_AMPLITUDE)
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

        var track: AudioTrack? = null
        try {
            val format = AudioFormat.Builder()
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setSampleRate(TONE_RATE)
                .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                .build()
            val attributes = AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                .build()
            track = AudioTrack.Builder()
                .setAudioAttributes(attributes)
                .setAudioFormat(format)
                .setBufferSizeInBytes(stereo.capacity())
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
            if (track.state != AudioTrack.STATE_INITIALIZED) {
                return AudioTestResult(CheckStatus.NOT_RUN, "playback_unavailable", channel = channel)
            }
            track.write(stereo.array(), 0, stereo.capacity())
            track.play()
            Thread.sleep(cappedMs)
            return AudioTestResult(CheckStatus.PASS, "playback_ok", channel = channel)
        } catch (_: Exception) {
            return AudioTestResult(CheckStatus.NOT_RUN, "playback_unavailable", channel = channel)
        } finally {
            try {
                track?.stop()
            } catch (_: Exception) {
                // Best-effort stop before release.
            }
            try {
                track?.release()
            } catch (_: Exception) {
                // Best-effort release.
            }
        }
    }

    override fun deleteTemporaryAudio(): Boolean {
        val file = tempFile ?: return false
        tempFile = null
        return try {
            file.exists() && file.delete()
        } catch (_: Exception) {
            false
        }
    }

    private inline fun safeEffectAvailable(query: () -> Boolean): Boolean = try {
        query()
    } catch (_: Exception) {
        false
    }

    private companion object {
        const val SAMPLE_RATE = 16000
        const val MIN_CAPTURE_MS = 1L
        const val MAX_CAPTURE_MS = 10000
        const val TONE_RATE = 44100
        const val TONE_FREQUENCY = 440.0
        const val TONE_AMPLITUDE = (0.3 * 32767).toInt()
        const val MIN_TONE_MS = 1L
        const val MAX_TONE_MS = 3000
    }
}
