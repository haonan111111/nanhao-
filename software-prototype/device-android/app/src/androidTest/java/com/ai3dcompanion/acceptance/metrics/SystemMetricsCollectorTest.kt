package com.ai3dcompanion.acceptance.metrics

import android.content.Context
import android.hardware.display.DisplayManager
import android.os.PowerManager
import android.os.StatFs
import android.view.Display
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import com.ai3dcompanion.acceptance.MainActivity
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
@SdkSuppress(minSdkVersion = 31, maxSdkVersion = 31)
class SystemMetricsCollectorTest {
    @Test
    fun api31CollectorReturnsRealPortableMetricsAndExplicitUnavailableFields() {
        lateinit var snapshot: SystemMetricsSnapshot
        var storageFreeBefore = 0L
        var storageFreeAfter = 0L
        var storageBlockSize = 0L
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            scenario.onActivity { activity ->
                val statFs = StatFs(activity.filesDir.absolutePath)
                storageFreeBefore = statFs.freeBytes
                storageBlockSize = statFs.blockSizeLong
                snapshot = SystemMetricsCollector(activity).collect()
                storageFreeAfter = StatFs(activity.filesDir.absolutePath).freeBytes
            }
        }

        assertTrue(snapshot.capturedAtEpochMillis > 0L)
        assertNonBlank(snapshot.board)
        assertNonBlank(snapshot.product)
        assertNonBlank(snapshot.manufacturer)
        assertEquals(31, snapshot.sdkInt)
        assertNonBlank(snapshot.release)
        assertNonBlank(snapshot.fingerprint)
        assertPositive(snapshot.totalMemoryBytes)
        assertPositive(snapshot.availableMemoryBytes)
        assertPositive(snapshot.appPssKb)
        assertNotNull(snapshot.processCpuTimeMs)
        assertTrue(snapshot.processCpuTimeMs!! >= 0L)
        assertPositive(snapshot.storageTotalBytes)
        assertPositive(snapshot.storageFreeBytes)
        val storageTolerance = storageBlockSize * 256L
        val storageFreeLowerBound = minOf(storageFreeBefore, storageFreeAfter) - storageTolerance
        val storageFreeUpperBound = maxOf(storageFreeBefore, storageFreeAfter) + storageTolerance
        assertTrue(snapshot.storageFreeBytes!! in storageFreeLowerBound..storageFreeUpperBound)
        assertNonBlank(snapshot.appVersionName)
        assertPositive(snapshot.appVersionCode)

        val display = snapshot.displayMode
        assertNotNull(display)
        assertTrue(display!!.modeId > 0)
        assertTrue(display.width > 0)
        assertTrue(display.height > 0)
        assertTrue(display.refreshRateHz > 0.0f)
        assertTrue(display.refreshRateHz.isFinite())

        snapshot.thermalStatus?.let { status ->
            assertTrue(status >= PowerManager.THERMAL_STATUS_NONE)
        }
        assertEquals(snapshot.unavailableFieldCodes.sorted(), snapshot.unavailableFieldCodes)
        assertEquals(snapshot.unavailableFieldCodes.distinct(), snapshot.unavailableFieldCodes)
        assertTrue(snapshot.unavailableFieldCodes.all(knownUnavailableFieldCodes::contains))

        val fields: Map<String, Any?> = mapOf(
            SystemMetricsSnapshot.FIELD_BOARD to snapshot.board,
            SystemMetricsSnapshot.FIELD_PRODUCT to snapshot.product,
            SystemMetricsSnapshot.FIELD_MANUFACTURER to snapshot.manufacturer,
            SystemMetricsSnapshot.FIELD_SDK_INT to snapshot.sdkInt,
            SystemMetricsSnapshot.FIELD_RELEASE to snapshot.release,
            SystemMetricsSnapshot.FIELD_FINGERPRINT to snapshot.fingerprint,
            SystemMetricsSnapshot.FIELD_TOTAL_MEMORY_BYTES to snapshot.totalMemoryBytes,
            SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES to snapshot.availableMemoryBytes,
            SystemMetricsSnapshot.FIELD_APP_PSS_KB to snapshot.appPssKb,
            SystemMetricsSnapshot.FIELD_PROCESS_CPU_TIME_MS to snapshot.processCpuTimeMs,
            SystemMetricsSnapshot.FIELD_STORAGE_TOTAL_BYTES to snapshot.storageTotalBytes,
            SystemMetricsSnapshot.FIELD_STORAGE_FREE_BYTES to snapshot.storageFreeBytes,
            SystemMetricsSnapshot.FIELD_DISPLAY_MODE to snapshot.displayMode,
            SystemMetricsSnapshot.FIELD_APP_VERSION_NAME to snapshot.appVersionName,
            SystemMetricsSnapshot.FIELD_APP_VERSION_CODE to snapshot.appVersionCode,
            SystemMetricsSnapshot.FIELD_THERMAL_STATUS to snapshot.thermalStatus,
        )
        fields.forEach { (fieldCode, value) ->
            assertEquals(value == null, fieldCode in snapshot.unavailableFieldCodes)
        }
        println(
            "task6_metrics_presence=" +
                fields.filterValues { it != null }.keys.sorted().joinToString(",") +
                ";unavailable=" + snapshot.unavailableFieldCodes.joinToString(","),
        )
    }

    @Test
    fun api31ApplicationContextUsesDefaultDisplayWhenAvailable() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val defaultDisplay = context.getSystemService(DisplayManager::class.java)
            ?.getDisplay(Display.DEFAULT_DISPLAY)

        val snapshot = SystemMetricsCollector(context).collect()

        if (defaultDisplay == null) {
            assertEquals(null, snapshot.displayMode)
            assertTrue(
                SystemMetricsSnapshot.FIELD_DISPLAY_MODE in snapshot.unavailableFieldCodes,
            )
        } else {
            val displayMode = snapshot.displayMode
            assertNotNull(displayMode)
            assertTrue(displayMode!!.modeId > 0)
            assertTrue(displayMode.width > 0)
            assertTrue(displayMode.height > 0)
            assertTrue(displayMode.refreshRateHz > 0.0f)
            assertTrue(displayMode.refreshRateHz.isFinite())
            assertTrue(
                SystemMetricsSnapshot.FIELD_DISPLAY_MODE !in snapshot.unavailableFieldCodes,
            )
        }
    }

    private fun assertNonBlank(value: String?) {
        assertNotNull(value)
        assertTrue(value!!.isNotBlank())
    }

    private fun assertPositive(value: Long?) {
        assertNotNull(value)
        assertTrue(value!! > 0L)
    }

    private companion object {
        val knownUnavailableFieldCodes = setOf(
            "board",
            "product",
            "manufacturer",
            "sdk_int",
            "release",
            "fingerprint",
            "total_memory_bytes",
            "available_memory_bytes",
            "app_pss_kb",
            "process_cpu_time_ms",
            "storage_total_bytes",
            "storage_free_bytes",
            "display_mode",
            "app_version_name",
            "app_version_code",
            "thermal_status",
        )
    }
}
