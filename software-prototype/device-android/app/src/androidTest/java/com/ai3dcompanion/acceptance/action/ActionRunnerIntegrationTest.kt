package com.ai3dcompanion.acceptance.action

import android.Manifest
import android.content.Context
import android.content.ContextWrapper
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ai3dcompanion.acceptance.MainActivity
import com.ai3dcompanion.acceptance.audio.AndroidAudioTestController
import com.ai3dcompanion.acceptance.command.AudioTtsPayload
import com.ai3dcompanion.acceptance.command.AvatarStatePayload
import com.ai3dcompanion.acceptance.command.CommandActionRunner
import com.ai3dcompanion.acceptance.command.CommandExecutor
import com.ai3dcompanion.acceptance.command.DeviceCommand
import com.ai3dcompanion.acceptance.command.SharedPreferencesCommandJournal
import com.ai3dcompanion.acceptance.identity.DeviceIdentityCollector
import com.ai3dcompanion.acceptance.render.DisplayTestView
import com.ai3dcompanion.acceptance.render.RenderSurfaceHolder
import com.ai3dcompanion.acceptance.report.AcceptanceReportStore
import com.ai3dcompanion.acceptance.report.RunReporter
import org.json.JSONArray
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

/**
 * Exercises the real [LocalActionRunner] end-to-end: a bounded audio loopback and
 * an avatar render are driven through [CommandExecutor], and the resulting
 * `hardware.acceptance.v1` report is asserted on disk.
 *
 * The report store is pointed at an isolated files directory so it never touches
 * the production storage. A counting spy proves that a repeated commandId is not
 * replayed locally.
 */
@RunWith(AndroidJUnit4::class)
class ActionRunnerIntegrationTest {
    private lateinit var scenario: ActivityScenario<MainActivity>
    private lateinit var appContext: Context
    private lateinit var isolatedRoot: File
    private val deviceId = "integration-device"

    @Before
    fun setUp() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.grantRuntimePermission(
            instrumentation.targetContext.packageName,
            Manifest.permission.RECORD_AUDIO,
        )
        scenario = ActivityScenario.launch(MainActivity::class.java)
        appContext = ApplicationProvider.getApplicationContext()
        isolatedRoot = File(appContext.filesDir, "action-runner-integration-test")
        isolatedRoot.deleteRecursively()
    }

    @After
    fun tearDown() {
        scenario.close()
        isolatedRoot.deleteRecursively()
    }

    @Test
    fun audioTtsMockReportsLoopbackAndNeverClaimsPlaybackPass() {
        val isolatedContext = isolatedContext()
        val reporter = newReporter(isolatedContext)
        val runner = LocalActionRunner(AndroidAudioTestController(appContext), RenderSurfaceHolder, reporter)
        val executor = CommandExecutor(deviceId, SharedPreferencesCommandJournal(isolatedContext), runner)
        publishRenderView()

        val outcome = executor.execute(audioCommand("audio-1"), System.currentTimeMillis())
        assertTrue(outcome.success)
        assertTrue(outcome.shouldAck)
        assertEquals("executed", outcome.code)

        val report = readReport(reporter.runId)
        assertNotNull(report)
        val checks = report!!.getJSONArray("checks")

        assertPlaybackNotRun(checks, "left")
        assertPlaybackNotRun(checks, "right")
        assertCapturePresent(checks)

        // A playback check must never be promoted to a pass.
        for (i in 0 until checks.length()) {
            val check = checks.getJSONObject(i)
            if (check.getString("id").startsWith("audio_playback_")) {
                assertEquals("not_run", check.getString("status"))
            }
        }
    }

    @Test
    fun avatarStateRendersAndRecordsFrameTimingEvidence() {
        val isolatedContext = isolatedContext()
        val reporter = newReporter(isolatedContext)
        val runner = LocalActionRunner(AndroidAudioTestController(appContext), RenderSurfaceHolder, reporter)
        val executor = CommandExecutor(deviceId, SharedPreferencesCommandJournal(isolatedContext), runner)
        publishRenderView()

        val outcome = executor.execute(avatarCommand("avatar-1"), System.currentTimeMillis())
        assertTrue(outcome.success)

        val report = readReport(reporter.runId)
        assertNotNull(report)
        val checks = report!!.getJSONArray("checks")
        var avatarCheck: JSONObject? = null
        for (i in 0 until checks.length()) {
            val check = checks.getJSONObject(i)
            if (check.getString("id").startsWith("avatar_render_")) avatarCheck = check
        }
        assertNotNull("avatar_render check must be present", avatarCheck)
        assertEquals("pass", avatarCheck!!.getString("status"))
        val observed = avatarCheck.getString("observed")
        assertTrue("observed should report frame count", observed.contains("frames="))
        assertTrue("observed should report fps", observed.contains("fps="))
    }

    @Test
    fun repeatedCommandIdDoesNotReplayLocalAction() {
        val isolatedContext = isolatedContext()
        val reporter = newReporter(isolatedContext)
        val realRunner = LocalActionRunner(AndroidAudioTestController(appContext), RenderSurfaceHolder, reporter)
        val spy = object : CommandActionRunner {
            var invocations = 0
            override fun execute(command: DeviceCommand): Boolean {
                invocations++
                return realRunner.execute(command)
            }
        }
        val executor = CommandExecutor(deviceId, SharedPreferencesCommandJournal(isolatedContext), spy)
        publishRenderView()

        val command = avatarCommand("avatar-idem")
        assertTrue(executor.execute(command, System.currentTimeMillis()).success)
        val second = executor.execute(command, System.currentTimeMillis() + 1)
        assertTrue(second.success)
        assertTrue(
            "duplicate commandId must not replay the local action",
            second.code == "ack_only" || second.code == "already_acknowledged",
        )
        assertEquals(1, spy.invocations)
    }

    private fun publishRenderView() {
        var view: DisplayTestView? = null
        scenario.onActivity { activity -> view = activity.displayTestView() }
        RenderSurfaceHolder.view = view
    }

    private fun isolatedContext(): Context = object : ContextWrapper(appContext) {
        override fun getFilesDir(): File = isolatedRoot
    }

    private fun newReporter(context: Context): RunReporter {
        val identity = DeviceIdentityCollector.collect(deviceId, appContext)
        val runId = "acceptance-${deviceId}-${System.currentTimeMillis().toString(36)}"
        return RunReporter(runId, identity, AcceptanceReportStore(context))
    }

    private fun readReport(runId: String): JSONObject? {
        val file = File(File(isolatedRoot, "reports"), "$runId.json")
        if (!file.exists()) return null
        return try {
            JSONObject(file.readText(Charsets.UTF_8))
        } catch (_: Exception) {
            null
        }
    }

    private fun assertPlaybackNotRun(checks: JSONArray, side: String) {
        for (i in 0 until checks.length()) {
            val check = checks.getJSONObject(i)
            if (check.getString("id") == "audio_playback_${side}_audio-1") {
                assertEquals("not_run", check.getString("status"))
                assertEquals("playback_requires_physical_verification", check.optString("error_code"))
                return
            }
        }
        throw AssertionError("audio_playback_${side} check not found")
    }

    private fun assertCapturePresent(checks: JSONArray) {
        for (i in 0 until checks.length()) {
            if (checks.getJSONObject(i).getString("id") == "audio_capture_audio-1") return
        }
        throw AssertionError("audio_capture check not found")
    }

    private fun audioCommand(id: String): DeviceCommand = DeviceCommand(
        commandId = id,
        requestId = "req-$id",
        deviceId = deviceId,
        type = "audio_tts",
        expiresAtEpochMs = System.currentTimeMillis() + 60_000L,
        payload = AudioTtsPayload(
            text = "hello",
            voice = "default",
            mode = "mock",
            provider = "local",
            durationMs = 200L,
        ),
    )

    private fun avatarCommand(id: String): DeviceCommand = DeviceCommand(
        commandId = id,
        requestId = "req-$id",
        deviceId = deviceId,
        type = "avatar_state",
        expiresAtEpochMs = System.currentTimeMillis() + 60_000L,
        payload = AvatarStatePayload(
            state = "listening",
            emotion = "neutral",
            action = "listen",
            asset = null,
        ),
    )
}
