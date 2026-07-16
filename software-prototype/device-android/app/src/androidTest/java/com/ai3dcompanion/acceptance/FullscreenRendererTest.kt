package com.ai3dcompanion.acceptance

import android.graphics.Bitmap
import android.os.SystemClock
import android.os.Handler
import android.os.Looper
import android.view.PixelCopy
import android.view.WindowInsets
import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ai3dcompanion.acceptance.render.DisplayTestView
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class FullscreenRendererTest {
    @Test
    fun mainActivityUsesFullscreenRendererAndProducesFrameEvidence() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val renderView = activity.displayTestView()
                assertTrue(activity.isDecorFitsSystemWindowsDisabled())
                assertNotNull(renderView)
                assertSame(renderView, activity.findViewById(DisplayTestView.DISPLAY_TEST_VIEW_ID))
            }

            waitUntil(scenario) { activity ->
                val renderView = activity.displayTestView()
                renderView.width == activity.window.decorView.width &&
                    renderView.height == activity.window.decorView.height &&
                    renderView.frameTimingSnapshot().sampleCount > 0L
            }

            scenario.onActivity { activity ->
                val renderView = activity.displayTestView()
                assertEquals(activity.window.decorView.width, renderView.width)
                assertEquals(activity.window.decorView.height, renderView.height)
                assertTrue(renderView.frameTimingSnapshot().sampleCount > 0L)
                assertEquals(null, renderView.renderEvidence())
                val insets = activity.window.decorView.rootWindowInsets
                assertFalse(insets.isVisible(WindowInsets.Type.statusBars()))
                assertFalse(insets.isVisible(WindowInsets.Type.navigationBars()))
            }
            assertRenderSurfaceIsNotBlank(scenario)
        }
    }

    @Test
    fun avatarStatesUseExactAllowlistAndPayloadFreeRejection() {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val renderView = activity.displayTestView()
                listOf("idle", "listening", "thinking", "speaking", "sleeping", "offline", "error")
                    .forEach(renderView::setAvatarState)

                val rejectedState = "speaking-private-payload"
                try {
                    renderView.setAvatarState(rejectedState)
                    fail("Expected unsupported state rejection")
                } catch (exception: IllegalArgumentException) {
                    assertEquals("display_avatar_state_invalid", exception.message)
                    assertFalse(exception.message.orEmpty().contains(rejectedState))
                }
            }
        }
    }

    private fun waitUntil(
        scenario: ActivityScenario<MainActivity>,
        condition: (MainActivity) -> Boolean,
    ) {
        val deadline = SystemClock.uptimeMillis() + 5_000L
        while (SystemClock.uptimeMillis() < deadline) {
            val matched = AtomicBoolean(false)
            scenario.onActivity { activity -> matched.set(condition(activity)) }
            if (matched.get()) return
            SystemClock.sleep(50L)
        }
        fail("Timed out waiting for full-screen renderer")
    }

    private fun assertRenderSurfaceIsNotBlank(scenario: ActivityScenario<MainActivity>) {
        var bitmap: Bitmap? = null
        val deadline = SystemClock.uptimeMillis() + 5_000L
        while (bitmap == null && SystemClock.uptimeMillis() < deadline) {
            lateinit var candidate: Bitmap
            val copied = CountDownLatch(1)
            val copyResult = intArrayOf(PixelCopy.ERROR_UNKNOWN)
            scenario.onActivity { activity ->
                val renderView = activity.displayTestView()
                candidate = Bitmap.createBitmap(renderView.width, renderView.height, Bitmap.Config.ARGB_8888)
                PixelCopy.request(renderView, candidate, { result ->
                    copyResult[0] = result
                    copied.countDown()
                }, Handler(Looper.getMainLooper()))
            }
            assertTrue(copied.await(1L, TimeUnit.SECONDS))
            if (copyResult[0] == PixelCopy.SUCCESS) {
                bitmap = candidate
            } else {
                candidate.recycle()
                SystemClock.sleep(50L)
            }
        }

        assertNotNull("Timed out copying render surface", bitmap)
        val capturedBitmap = bitmap!!
        var blackSamples = 0
        var nonBlackSamples = 0
        for (y in 0 until capturedBitmap.height step 8) {
            for (x in 0 until capturedBitmap.width step 8) {
                val pixel = capturedBitmap.getPixel(x, y)
                val red = pixel shr 16 and 0xff
                val green = pixel shr 8 and 0xff
                val blue = pixel and 0xff
                if (red <= 10 && green <= 10 && blue <= 10) {
                    blackSamples += 1
                } else {
                    nonBlackSamples += 1
                }
            }
        }
        capturedBitmap.recycle()

        assertTrue("Expected black background samples", blackSamples > 100)
        assertTrue("Expected non-black subject samples", nonBlackSamples > 100)
    }
}
