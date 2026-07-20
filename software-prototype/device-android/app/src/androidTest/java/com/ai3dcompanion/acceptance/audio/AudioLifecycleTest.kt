package com.ai3dcompanion.acceptance.audio

import android.Manifest
import android.app.AppOpsManager
import android.content.Context
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import java.io.FileInputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

@RunWith(AndroidJUnit4::class)
class AudioLifecycleTest {
    @Before
    fun grantRecordAudioForAudioLifecycleTests() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.grantRuntimePermission(
            instrumentation.targetContext.packageName,
            Manifest.permission.RECORD_AUDIO,
        )
        setRecordAudioAppOp(
            instrumentation.targetContext.packageName,
            AppOpsManager.MODE_ALLOWED,
        )
    }

    @Test
    fun asynchronousCaptureCanBeCancelledAndControllerReusedWithoutFiles() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val before = temporaryAudioSnapshot(context)
        val controller: AudioTestController = AndroidAudioTestController(context)
        val executor = Executors.newSingleThreadExecutor()
        try {
            val started = CountDownLatch(1)
            val future = executor.submit<AudioTestResult> {
                started.countDown()
                controller.captureFor(10_000L)
            }
            assertTrue("capture task did not start", started.await(1, TimeUnit.SECONDS))
            SystemClock.sleep(200L)

            val cancelStartedAt = SystemClock.elapsedRealtime()
            controller.cancelCapture()
            val cancelled = future.get(2, TimeUnit.SECONDS)

            assertEquals(CheckStatus.NOT_RUN, cancelled.status)
            assertEquals("capture_cancelled", cancelled.code)
            assertTrue(SystemClock.elapsedRealtime() - cancelStartedAt < 2_000L)
            assertFalse(cancelled.temporaryAudioKept)
            assertEquals(before, temporaryAudioSnapshot(context))

            val reused = controller.captureFor(150L)
            assertTrue("cancel must not poison later capture", reused.code != "capture_cancelled")
            if (reused.analysis?.nonZeroSampleCount == 0) {
                assertTrue("absent emulator input must not pass", reused.status != CheckStatus.PASS)
            }
            assertEffectReportingIsConsistent(reused)
            assertEquals(before, temporaryAudioSnapshot(context))
        } finally {
            controller.cancelCapture()
            executor.shutdownNow()
        }
    }

    @Test
    fun missingRecordAudioPermissionIsBlockedAndPermissionIsRestored() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        withRecordAudioAppOp(context, AppOpsManager.MODE_IGNORED) {
            val result = AndroidAudioTestController(context).captureFor(100L)

            assertEquals(CheckStatus.BLOCKED, result.status)
            assertEquals("capture_permission_denied", result.code)
        }
    }

    @Test
    fun stereoPlaybackCompletesSupportedStaticPathWithoutClaimingPhysicalPass() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val controller = AndroidAudioTestController(context)
        val left = controller.playChannel(SpeakerChannel.LEFT, 200L)
        val right = controller.playChannel(SpeakerChannel.RIGHT, 200L)

        for (result in listOf(left, right)) {
            assertNotNull(result)
            assertFalse(result.temporaryAudioKept)
            assertEquals(CheckStatus.NOT_RUN, result.status)
            assertEquals("playback_requires_physical_verification", result.code)
        }
        assertEquals(false, controller.deleteTemporaryAudio())
        println("task7_play_left=${left.code};play_right=${right.code}")
    }

    private fun assertEffectReportingIsConsistent(result: AudioTestResult) {
        assertEquals(result.aecAvailable == true, result.aecEnabled != null)
        assertEquals(result.nsAvailable == true, result.nsEnabled != null)
    }

    private fun temporaryAudioSnapshot(context: Context): Set<String> =
        context.cacheDir.listFiles()
            .orEmpty()
            .filter { it.name.startsWith(TEMP_AUDIO_PREFIX) }
            .mapTo(mutableSetOf()) { it.absolutePath }

    private fun withRecordAudioAppOp(context: Context, mode: Int, block: () -> Unit) {
        val appOps = context.getSystemService(AppOpsManager::class.java)
        val originalMode = appOps.checkOpNoThrow(
            AppOpsManager.OPSTR_RECORD_AUDIO,
            context.applicationInfo.uid,
            context.packageName,
        )
        try {
            setRecordAudioAppOp(context.packageName, mode)
            assertEquals(
                "RECORD_AUDIO AppOp did not enter the requested test mode",
                mode,
                appOps.checkOpNoThrow(
                    AppOpsManager.OPSTR_RECORD_AUDIO,
                    context.applicationInfo.uid,
                    context.packageName,
                ),
            )
            block()
        } finally {
            setRecordAudioAppOp(context.packageName, originalMode)
        }
    }

    private fun setRecordAudioAppOp(packageName: String, mode: Int) {
        val modeName = when (mode) {
            AppOpsManager.MODE_ALLOWED -> "allow"
            AppOpsManager.MODE_IGNORED -> "ignore"
            AppOpsManager.MODE_ERRORED -> "deny"
            AppOpsManager.MODE_FOREGROUND -> "foreground"
            else -> "default"
        }
        val descriptor = InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("appops set --uid $packageName RECORD_AUDIO $modeName")
        FileInputStream(descriptor.fileDescriptor).use { it.readBytes() }
        descriptor.close()
        SystemClock.sleep(100L)
    }

    private companion object {
        const val TEMP_AUDIO_PREFIX = "audio_capture_"
    }
}
