package com.ai3dcompanion.acceptance.audio

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AudioTestControllerContractTest {
    @Test
    fun compatibilityExtensionCancelsControllersThatSupportCancellation() {
        val concrete = CancellableFakeController()
        val controller: AudioTestController = concrete

        controller.cancelCapture()

        assertTrue(concrete.cancelled)
    }

    @Test
    fun compatibilityExtensionIsSafeForExistingImplementations() {
        val controller = NonCancellableFakeController()

        controller.cancelCapture()

        assertFalse(controller.deleted)
    }

    @Test
    fun effectEnabledFieldsCanRepresentNotAttempted() {
        val result = AudioTestResult(
            status = CheckStatus.NOT_RUN,
            code = "capture_unavailable",
            aecAvailable = false,
            aecEnabled = null,
            nsAvailable = false,
            nsEnabled = null,
        )

        assertNull(result.aecEnabled)
        assertNull(result.nsEnabled)
    }

    private class CancellableFakeController : NonCancellableFakeController(), CancellableAudioCapture {
        var cancelled = false

        override fun cancelCapture() {
            cancelled = true
        }
    }

    private open class NonCancellableFakeController : AudioTestController {
        var deleted = false

        override fun captureFor(durationMs: Long) = AudioTestResult(CheckStatus.NOT_RUN, "unused")

        override fun playChannel(channel: SpeakerChannel, durationMs: Long) =
            AudioTestResult(CheckStatus.NOT_RUN, "unused", channel)

        override fun deleteTemporaryAudio(): Boolean {
            deleted = true
            return false
        }
    }
}
