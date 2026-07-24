package com.ai3dcompanion.acceptance.action

import com.ai3dcompanion.acceptance.audio.AudioTestController
import com.ai3dcompanion.acceptance.audio.AudioTestResult
import com.ai3dcompanion.acceptance.audio.SpeakerChannel
import com.ai3dcompanion.acceptance.command.AudioTtsPayload
import com.ai3dcompanion.acceptance.command.AvatarStatePayload
import com.ai3dcompanion.acceptance.command.CommandActionRunner
import com.ai3dcompanion.acceptance.command.DeviceCommand
import com.ai3dcompanion.acceptance.model.AcceptanceCheck
import com.ai3dcompanion.acceptance.model.CheckStatus
import com.ai3dcompanion.acceptance.render.DisplayTestView
import com.ai3dcompanion.acceptance.render.FrameTimingSnapshot
import com.ai3dcompanion.acceptance.render.RenderSurfaceHolder
import com.ai3dcompanion.acceptance.report.RunReporter
import kotlin.math.log10

/**
 * Real command executor that wires the audio loopback test and the avatar
 * renderer into the acceptance report pipeline.
 *
 * Contract (never lie about execution):
 * - `audio_tts(mock)`: plays bounded tones on LEFT/RIGHT, captures microphone
 *   audio. Local success requires the playback to not error hard AND the capture
 *   to not be BLOCKED. The playback check is ALWAYS recorded as `not_run` with
 *   code `playback_requires_physical_verification` — physical speaker pass needs
 *   a human, so it is never auto-promoted to `pass`.
 * - `avatar_state`: drives [DisplayTestView.setAvatarState] and waits for render
 *   frames. PASS requires the shader to compile (renderEvidence == null) and at
 *   least one frame observed. With no render surface the check is BLOCKED and the
 *   method returns false.
 *
 * Every attempt records its checks via [RunReporter] and persists an in-progress
 * report through [RunReporter.writeActive].
 */
class LocalActionRunner(
    private val audio: AudioTestController,
    private val renderHolder: RenderSurfaceHolder,
    private val reporter: RunReporter,
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val captureMs: Long = DEFAULT_CAPTURE_MS,
    private val frameWaitMs: Long = DEFAULT_FRAME_WAIT_MS,
) : CommandActionRunner {

    override fun execute(command: DeviceCommand): Boolean = when (val payload = command.payload) {
        is AvatarStatePayload -> runAvatar(command.commandId, payload)
        is AudioTtsPayload -> runAudio(command.commandId, payload)
    }

    private fun runAudio(commandId: String, payload: AudioTtsPayload): Boolean {
        val durationMs = (payload.durationMs ?: DEFAULT_TONE_MS).coerceIn(1L, MAX_TONE_MS)
        val playLeft = audio.playChannel(SpeakerChannel.LEFT, durationMs)
        val playRight = audio.playChannel(SpeakerChannel.RIGHT, durationMs)
        val capture = audio.captureFor(captureMs)

        val playbackErrored = playLeft.code == PLAYBACK_UNAVAILABLE || playRight.code == PLAYBACK_UNAVAILABLE
        val captureBlocked = capture.status == CheckStatus.BLOCKED

        val checks = listOf(
            buildPlaybackCheck(commandId, "left", SpeakerChannel.LEFT),
            buildPlaybackCheck(commandId, "right", SpeakerChannel.RIGHT),
            buildCaptureCheck(commandId, capture),
        )
        reporter.recordCommandChecks(commandId, checks)

        return if (playbackErrored || captureBlocked) {
            false
        } else {
            reporter.writeActive()
            true
        }
    }

    private fun runAvatar(commandId: String, payload: AvatarStatePayload): Boolean {
        val view = renderHolder.view
        if (view == null) {
            reporter.recordCommandChecks(
                commandId,
                listOf(
                    AcceptanceCheck(
                        id = "avatar_render_$commandId",
                        status = CheckStatus.BLOCKED,
                        expected = "avatar_state '${payload.state}' rendered via GLES3 pipeline",
                        observed = "render surface unavailable; no DisplayTestView published",
                        errorCode = ERROR_RENDER_SURFACE_UNAVAILABLE,
                        evidence = "holder_view=null",
                    ),
                ),
            )
            reporter.writeActive()
            return false
        }

        return try {
            view.setAvatarState(payload.state)
            val snapshot = waitForFrames(view)
            val evidence = view.renderEvidence()
            val rendered = evidence == null && snapshot.sampleCount > 0L

            val check = AcceptanceCheck(
                id = "avatar_render_$commandId",
                status = if (rendered) CheckStatus.PASS else CheckStatus.NOT_RUN,
                expected = "avatar_state '${payload.state}' rendered via GLES3 pipeline",
                observed = "frames=${snapshot.sampleCount};fps=${snapshot.fps ?: 0.0};stalls=${snapshot.stallCount}",
                errorCode = if (rendered) null else (evidence ?: ERROR_NO_FRAMES),
                evidence = evidence ?: EVIDENCE_NONE,
            )
            reporter.recordCommandChecks(commandId, listOf(check))
            reporter.writeActive()
            rendered
        } catch (exception: Exception) {
            reporter.recordCommandChecks(
                commandId,
                listOf(
                    AcceptanceCheck(
                        id = "avatar_render_$commandId",
                        status = CheckStatus.FAILED,
                        expected = "avatar_state '${payload.state}' rendered via GLES3 pipeline",
                        observed = "render driver threw: ${exception.message ?: exception.javaClass.simpleName}",
                        errorCode = ERROR_RENDER_FAILED,
                        evidence = exception.message ?: exception.javaClass.simpleName,
                    ),
                ),
            )
            reporter.writeActive()
            false
        }
    }

    private fun waitForFrames(view: DisplayTestView): FrameTimingSnapshot {
        val deadline = clock() + frameWaitMs
        while (clock() < deadline) {
            val snapshot = view.frameTimingSnapshot()
            if (snapshot.sampleCount > 0L) return snapshot
            Thread.sleep(FRAME_POLL_INTERVAL_MS)
        }
        return view.frameTimingSnapshot()
    }

    private fun buildPlaybackCheck(commandId: String, side: String, channel: SpeakerChannel): AcceptanceCheck =
        AcceptanceCheck(
            id = "audio_playback_${side}_$commandId",
            status = CheckStatus.NOT_RUN,
            expected = "bounded test tone routed on ${side.uppercase()}",
            observed = "played bounded tone; physical pass requires human verification",
            errorCode = PLAYBACK_REQUIRES_PHYSICAL_VERIFICATION,
            evidence = "channel=${channel.name}",
        )

    private fun buildCaptureCheck(commandId: String, capture: AudioTestResult): AcceptanceCheck {
        val analysis = capture.analysis
        val evidence = if (analysis != null) {
            "energyPeakDb=${peakToDb(analysis.peak)};nonZeroSamples=${analysis.nonZeroSampleCount};" +
                "clipped=${"%.4f".format(analysis.clippedSampleRatio)}"
        } else {
            "analysis=unavailable"
        }
        val status = capture.status
        return AcceptanceCheck(
            id = "audio_capture_$commandId",
            status = status,
            expected = "microphone captured bounded audio sample within ${captureMs}ms",
            observed = "status=${status.wireValue};code=${capture.code}",
            errorCode = if (status == CheckStatus.PASS) null else capture.code,
            evidence = evidence,
        )
    }

    private fun peakToDb(peak: Int): String {
        if (peak <= 0) return "-inf"
        val db = 20.0 * log10(peak / 32767.0)
        return "%.2f".format(db)
    }

    private companion object {
        const val DEFAULT_TONE_MS = 500L
        const val MAX_TONE_MS = 3000L
        const val DEFAULT_CAPTURE_MS = 500L
        const val DEFAULT_FRAME_WAIT_MS = 1000L
        const val FRAME_POLL_INTERVAL_MS = 20L
        const val PLAYBACK_UNAVAILABLE = "playback_unavailable"
        const val PLAYBACK_REQUIRES_PHYSICAL_VERIFICATION = "playback_requires_physical_verification"
        const val ERROR_RENDER_SURFACE_UNAVAILABLE = "render_surface_unavailable"
        const val ERROR_NO_FRAMES = "no_frames_observed"
        const val ERROR_RENDER_FAILED = "render_failed"
        const val EVIDENCE_NONE = "none"
    }
}
