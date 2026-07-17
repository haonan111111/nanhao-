package com.ai3dcompanion.acceptance.audio

import android.Manifest
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ai3dcompanion.acceptance.MainActivity
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class AudioLifecycleTest {
    @Test
    fun captureStartsAndCleansUpWithoutLeavingTemporaryAudio() {
        grantRecordAudio()
        var result: AudioTestResult? = null
        var deleted: Boolean? = null
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val controller = AndroidAudioTestController()
                result = controller.captureFor(200L)
                // Cleanup path the operator would call after a cancelled capture.
                deleted = controller.deleteTemporaryAudio()
            }
        }

        // Present emulator input PASSES; absent input would be NOT_RUN. Never FAILED.
        assertNotNull(result)
        assertTrue(
            "capture must not hard-fail; PASS (real input) or NOT_RUN (absent input)",
            result!!.status != CheckStatus.FAILED,
        )
        assertFalse("no temporary audio file should remain", result!!.temporaryAudioKept)
        assertEquals(false, deleted)
        println("task7_capture_status=${result!!.status};code=${result!!.code};aec=${result!!.aecAvailable};ns=${result!!.nsAvailable}")
    }

    @Test
    fun stereoPlaybackReleasesWithoutLeavingTemporaryAudio() {
        grantRecordAudio()
        val left = AndroidAudioTestController().playChannel(SpeakerChannel.LEFT, 200L)
        val right = AndroidAudioTestController().playChannel(SpeakerChannel.RIGHT, 200L)

        for (result in listOf(left, right)) {
            // Emulator may have no speaker path; never treat as a hard pass/fail leak.
            assertNotNull(result)
            assertFalse(result.temporaryAudioKept)
            assertEquals(false, AndroidAudioTestController().deleteTemporaryAudio())
        }
        println("task7_play_left=${left.status};play_right=${right.status}")
    }

    private fun grantRecordAudio() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        instrumentation.uiAutomation.grantRuntimePermission(
            instrumentation.targetContext.packageName,
            Manifest.permission.RECORD_AUDIO,
        )
    }
}
