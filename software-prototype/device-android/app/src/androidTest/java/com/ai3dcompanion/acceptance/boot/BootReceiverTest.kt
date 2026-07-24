package com.ai3dcompanion.acceptance.boot

import android.content.Context
import android.content.Intent
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ai3dcompanion.acceptance.config.AcceptanceConfig
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.DeviceAgentStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

/**
 * Covers the boot-time autostart decision and wiring:
 * - the pure [BootReceiver.decideBootAction] routing (configured -> StartService,
 *   missing -> OpenConfig);
 * - integration: a configured device triggers the agent (status RUNNING) while an
 *   unconfigured one never starts it.
 */
@RunWith(AndroidJUnit4::class)
class BootReceiverTest {
    private val context = ApplicationProvider.getApplicationContext<Context>()
    private val store = AcceptanceConfigStore(context, isDebug())

    @Before
    fun clearPersistedState() {
        context.getSharedPreferences("acceptance_config", Context.MODE_PRIVATE)
            .edit()
            .clear()
            .commit()
    }

    @Test
    fun decideBootActionStartsServiceWhenConfigured() {
        assertEquals(BootAction.StartService, BootReceiver.decideBootAction { SAMPLE_CONFIG })
    }

    @Test
    fun decideBootActionOpensConfigWhenNotConfigured() {
        assertEquals(BootAction.OpenConfig, BootReceiver.decideBootAction { null })
    }

    @Test
    fun bootCompletedWithConfiguredStartsAgentAndRecordsRunning() {
        store.save("https://backend.example.test", "boot-device-configured", 1000L)
        BootReceiver().onReceive(context, Intent(Intent.ACTION_BOOT_COMPLETED))

        val running = waitFor { store.deviceAgentStatus() == DeviceAgentStatus.RUNNING }
        assertTrue("agent should record RUNNING after boot with valid config", running)
    }

    @Test
    fun bootCompletedWithoutConfigDoesNotStartAgent() {
        // No configuration persisted (cleared in @Before).
        BootReceiver().onReceive(context, Intent(Intent.ACTION_BOOT_COMPLETED))
        assertNotEquals(DeviceAgentStatus.RUNNING, store.deviceAgentStatus())
    }

    @Test
    fun bootCompletedIgnoresNonBootActions() {
        store.save("https://backend.example.test", "boot-device-ignore", 1000L)
        BootReceiver().onReceive(context, Intent("some.other.action"))
        assertNotEquals(DeviceAgentStatus.RUNNING, store.deviceAgentStatus())
    }

    private fun waitFor(timeoutMs: Long = 3000L, condition: () -> Boolean): Boolean {
        val deadline = System.currentTimeMillis() + timeoutMs
        while (System.currentTimeMillis() < deadline) {
            if (condition()) return true
            Thread.sleep(50L)
        }
        return false
    }

    private fun isDebug(): Boolean = try {
        context.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0
    } catch (_: Exception) {
        false
    }

    private companion object {
        val SAMPLE_CONFIG = AcceptanceConfig("https://backend.example.test", "boot-device", 1000L)
    }
}
