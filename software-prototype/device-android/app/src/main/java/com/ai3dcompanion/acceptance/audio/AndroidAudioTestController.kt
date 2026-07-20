package com.ai3dcompanion.acceptance.audio

import android.Manifest
import android.app.AppOpsManager
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AudioEffect
import android.media.audiofx.NoiseSuppressor
import android.os.SystemClock
import android.os.Process
import com.ai3dcompanion.acceptance.model.CheckStatus
import java.io.File
import java.util.concurrent.atomic.AtomicReference

/** Android-backed audio acceptance checks with bounded capture and playback. */
class AndroidAudioTestController(context: Context) : AudioTestController, CancellableAudioCapture {
    private val appContext = context.applicationContext
    private val activeCapture = AtomicReference<CaptureSession?>()
    private var tempFile: File? = null

    override fun captureFor(durationMs: Long): AudioTestResult {
        val session = CaptureSession()
        if (!activeCapture.compareAndSet(null, session)) {
            return AudioTestResult(CheckStatus.NOT_RUN, "capture_unavailable", message = "capture_busy")
        }

        val startedAt = SystemClock.elapsedRealtime()
        val cappedMs = durationMs.coerceIn(MIN_CAPTURE_MS, MAX_CAPTURE_MS)
        val deadline = startedAt + cappedMs
        var record: AudioRecord? = null
        var aec: EffectProbe? = null
        var ns: EffectProbe? = null
        try {
            if (!hasRecordAudioAccess()) {
                return AudioTestResult(CheckStatus.BLOCKED, "capture_permission_denied")
            }
            val minBuffer = AudioRecord.getMinBufferSize(
                SAMPLE_RATE,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
            )
            if (minBuffer <= 0) {
                return AudioTestResult(CheckStatus.NOT_RUN, "capture_unsupported")
            }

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

            aec = createEffectProbe(
                available = { AcousticEchoCanceler.isAvailable() },
                create = { AcousticEchoCanceler.create(record.audioSessionId) },
            )
            ns = createEffectProbe(
                available = { NoiseSuppressor.isAvailable() },
                create = { NoiseSuppressor.create(record.audioSessionId) },
            )

            record.startRecording()
            if (record.recordingState != AudioRecord.RECORDSTATE_RECORDING) {
                return captureResult(CheckStatus.NOT_RUN, "capture_unavailable", aec = aec, ns = ns)
            }

            val targetBytes = (cappedMs * SAMPLE_RATE * BYTES_PER_SAMPLE / 1_000L).toInt()
            val pcm = ByteArray(targetBytes)
            var offset = 0
            var readError: Int? = null
            while (
                offset < targetBytes &&
                !session.cancelled &&
                SystemClock.elapsedRealtime() < deadline
            ) {
                val read = try {
                    record.read(
                        pcm,
                        offset,
                        minOf(minBuffer, targetBytes - offset),
                        AudioRecord.READ_NON_BLOCKING,
                    )
                } catch (error: SecurityException) {
                    throw error
                } catch (_: Exception) {
                    readError = AudioRecord.ERROR_INVALID_OPERATION
                    break
                }
                when {
                    read > 0 -> offset += read
                    read < 0 -> {
                        readError = read
                        break
                    }
                    else -> {
                        val remainingMs = deadline - SystemClock.elapsedRealtime()
                        if (remainingMs > 0) {
                            SystemClock.sleep(minOf(READ_RETRY_DELAY_MS, remainingMs))
                        }
                    }
                }
            }

            val completeBytes = offset - (offset % BYTES_PER_SAMPLE)
            val analysis = AudioSignalAnalyzer.analyze(pcm.copyOf(completeBytes))
            val assessment = AudioCapturePolicy.assess(session.cancelled, readError, analysis)
            return captureResult(
                status = assessment.status,
                code = assessment.code,
                analysis = analysis,
                aec = aec,
                ns = ns,
            )
        } catch (_: SecurityException) {
            return captureResult(
                CheckStatus.BLOCKED,
                "capture_permission_denied",
                aec = aec,
                ns = ns,
            )
        } catch (_: Exception) {
            return captureResult(CheckStatus.NOT_RUN, "capture_unavailable", aec = aec, ns = ns)
        } finally {
            try {
                record?.stop()
            } catch (_: Exception) {
                // Best-effort stop before releasing session resources.
            }
            releaseEffect(aec)
            releaseEffect(ns)
            try {
                record?.release()
            } catch (_: Exception) {
                // The stable result code already captures the operation outcome.
            }
            activeCapture.compareAndSet(session, null)
        }
    }

    override fun cancelCapture() {
        activeCapture.get()?.cancelled = true
    }

    override fun playChannel(channel: SpeakerChannel, durationMs: Long): AudioTestResult {
        val cappedMs = durationMs.coerceIn(MIN_TONE_MS, MAX_TONE_MS)
        val pcm = StereoToneGenerator.generate(channel, cappedMs)
        val track = try {
            AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA)
                        .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC)
                        .build(),
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(TONE_RATE)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_STEREO)
                        .build(),
                )
                .setBufferSizeInBytes(pcm.size)
                .setTransferMode(AudioTrack.MODE_STATIC)
                .build()
        } catch (_: Exception) {
            return AudioTestResult(CheckStatus.NOT_RUN, "playback_unavailable", channel = channel)
        }

        val outcome = StaticPlaybackRunner(SystemClock::sleep).play(
            AndroidStaticPcmOutput(track),
            pcm,
            cappedMs,
        )
        return AudioTestResult(CheckStatus.NOT_RUN, outcome.code, channel = channel)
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

    private fun captureResult(
        status: CheckStatus,
        code: String,
        analysis: AudioAnalysis? = null,
        aec: EffectProbe?,
        ns: EffectProbe?,
    ) = AudioTestResult(
        status = status,
        code = code,
        analysis = analysis,
        temporaryAudioKept = false,
        aecAvailable = aec?.available,
        aecEnabled = aec?.enabled,
        nsAvailable = ns?.available,
        nsEnabled = ns?.enabled,
    )

    private fun createEffectProbe(
        available: () -> Boolean,
        create: () -> AudioEffect?,
    ): EffectProbe {
        val isAvailable = try {
            available()
        } catch (_: Exception) {
            false
        }
        if (!isAvailable) return EffectProbe(available = false, effect = null, enabled = null)

        return try {
            val effect = create()
            if (effect == null) {
                EffectProbe(available = true, effect = null, enabled = false)
            } else {
                val enabled = try {
                    effect.setEnabled(true) == AudioEffect.SUCCESS && effect.enabled
                } catch (_: Exception) {
                    false
                }
                EffectProbe(available = true, effect = effect, enabled = enabled)
            }
        } catch (_: Exception) {
            EffectProbe(available = true, effect = null, enabled = false)
        }
    }

    private fun releaseEffect(probe: EffectProbe?) {
        try {
            probe?.effect?.release()
        } catch (_: Exception) {
            // Effect release is best effort after its enabled state was recorded.
        }
    }

    private fun hasRecordAudioAccess(): Boolean {
        if (appContext.checkSelfPermission(Manifest.permission.RECORD_AUDIO) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            return false
        }
        val appOps = appContext.getSystemService(AppOpsManager::class.java) ?: return false
        return when (
            appOps.checkOpNoThrow(
                AppOpsManager.OPSTR_RECORD_AUDIO,
                Process.myUid(),
                appContext.packageName,
            )
        ) {
            AppOpsManager.MODE_ALLOWED, AppOpsManager.MODE_FOREGROUND -> true
            else -> false
        }
    }

    private class CaptureSession {
        @Volatile
        var cancelled: Boolean = false
    }

    private data class EffectProbe(
        val available: Boolean,
        val effect: AudioEffect?,
        val enabled: Boolean?,
    )

    private class AndroidStaticPcmOutput(
        private val track: AudioTrack,
    ) : StaticPcmOutput {
        override val state: StaticPcmState
            get() = when (track.state) {
                AudioTrack.STATE_NO_STATIC_DATA -> StaticPcmState.NO_STATIC_DATA
                AudioTrack.STATE_INITIALIZED -> StaticPcmState.INITIALIZED
                else -> StaticPcmState.UNAVAILABLE
            }

        override fun write(pcm: ByteArray): Int =
            track.write(pcm, 0, pcm.size, AudioTrack.WRITE_BLOCKING)

        override fun play() = track.play()

        override fun stop() = track.stop()

        override fun release() = track.release()
    }

    private companion object {
        const val SAMPLE_RATE = 16_000
        const val BYTES_PER_SAMPLE = 2
        const val MIN_CAPTURE_MS = 1L
        const val MAX_CAPTURE_MS = 10_000L
        const val READ_RETRY_DELAY_MS = 5L
        const val TONE_RATE = 44_100
        const val MIN_TONE_MS = 1L
        const val MAX_TONE_MS = 3_000L
    }
}
