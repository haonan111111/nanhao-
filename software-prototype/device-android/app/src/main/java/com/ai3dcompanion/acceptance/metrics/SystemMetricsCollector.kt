package com.ai3dcompanion.acceptance.metrics

import android.app.ActivityManager
import android.content.Context
import android.content.pm.PackageInfo
import android.hardware.display.DisplayManager
import android.os.Build
import android.os.PowerManager
import android.os.Process
import android.os.StatFs
import android.view.Display
import java.util.Collections

data class DisplayModeSnapshot(
    val modeId: Int,
    val width: Int,
    val height: Int,
    val refreshRateHz: Float,
)

class SystemMetricsSnapshot(
    val capturedAtEpochMillis: Long,
    val board: String?,
    val product: String?,
    val manufacturer: String?,
    val sdkInt: Int?,
    val release: String?,
    val fingerprint: String?,
    val totalMemoryBytes: Long?,
    val availableMemoryBytes: Long?,
    val appPssKb: Long?,
    val processCpuTimeMs: Long?,
    val storageTotalBytes: Long?,
    val storageFreeBytes: Long?,
    val displayMode: DisplayModeSnapshot?,
    val appVersionName: String?,
    val appVersionCode: Long?,
    val thermalStatus: Int?,
    unavailableFieldCodes: Collection<String>,
) {
    val unavailableFieldCodes: List<String> = Collections.unmodifiableList(
        unavailableFieldCodes.toSortedSet().toList(),
    )

    companion object {
        const val FIELD_BOARD = "board"
        const val FIELD_PRODUCT = "product"
        const val FIELD_MANUFACTURER = "manufacturer"
        const val FIELD_SDK_INT = "sdk_int"
        const val FIELD_RELEASE = "release"
        const val FIELD_FINGERPRINT = "fingerprint"
        const val FIELD_TOTAL_MEMORY_BYTES = "total_memory_bytes"
        const val FIELD_AVAILABLE_MEMORY_BYTES = "available_memory_bytes"
        const val FIELD_APP_PSS_KB = "app_pss_kb"
        const val FIELD_PROCESS_CPU_TIME_MS = "process_cpu_time_ms"
        const val FIELD_STORAGE_TOTAL_BYTES = "storage_total_bytes"
        const val FIELD_STORAGE_FREE_BYTES = "storage_free_bytes"
        const val FIELD_DISPLAY_MODE = "display_mode"
        const val FIELD_APP_VERSION_NAME = "app_version_name"
        const val FIELD_APP_VERSION_CODE = "app_version_code"
        const val FIELD_THERMAL_STATUS = "thermal_status"
    }
}

class SystemMetricsCollector(private val context: Context) {
    fun collect(): SystemMetricsSnapshot {
        val state = CollectionState()
        val board = state.nonBlank(SystemMetricsSnapshot.FIELD_BOARD) { Build.BOARD }
        val product = state.nonBlank(SystemMetricsSnapshot.FIELD_PRODUCT) { Build.PRODUCT }
        val manufacturer = state.nonBlank(SystemMetricsSnapshot.FIELD_MANUFACTURER) {
            Build.MANUFACTURER
        }
        val sdkInt = state.positiveInt(SystemMetricsSnapshot.FIELD_SDK_INT) {
            Build.VERSION.SDK_INT
        }
        val release = state.nonBlank(SystemMetricsSnapshot.FIELD_RELEASE) {
            Build.VERSION.RELEASE
        }
        val fingerprint = state.nonBlank(SystemMetricsSnapshot.FIELD_FINGERPRINT) {
            Build.FINGERPRINT
        }

        val activityManager = state.capture(
            fields = listOf(
                SystemMetricsSnapshot.FIELD_TOTAL_MEMORY_BYTES,
                SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES,
                SystemMetricsSnapshot.FIELD_APP_PSS_KB,
            ),
        ) {
            context.getSystemService(ActivityManager::class.java)
                ?: throw IllegalStateException()
        }
        val memoryInfo = activityManager?.let { manager ->
            state.capture(
                fields = listOf(
                    SystemMetricsSnapshot.FIELD_TOTAL_MEMORY_BYTES,
                    SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES,
                ),
            ) {
                ActivityManager.MemoryInfo().also(manager::getMemoryInfo)
            }
        }
        val totalMemoryBytes = memoryInfo?.let {
            state.positiveLong(SystemMetricsSnapshot.FIELD_TOTAL_MEMORY_BYTES) { it.totalMem }
        }
        var availableMemoryBytes = memoryInfo?.let {
            state.nonNegativeLong(SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES) {
                it.availMem
            }
        }
        if (totalMemoryBytes != null &&
            availableMemoryBytes != null &&
            availableMemoryBytes > totalMemoryBytes
        ) {
            state.unavailable(SystemMetricsSnapshot.FIELD_AVAILABLE_MEMORY_BYTES)
            availableMemoryBytes = null
        }
        val appPssKb = activityManager?.let { manager ->
            state.capture(listOf(SystemMetricsSnapshot.FIELD_APP_PSS_KB)) {
                manager.getProcessMemoryInfo(intArrayOf(Process.myPid())).singleOrNull()?.totalPss
                    ?: throw IllegalStateException()
            }?.let { pss ->
                state.positiveLong(SystemMetricsSnapshot.FIELD_APP_PSS_KB) { pss.toLong() }
            }
        }
        val processCpuTimeMs = state.nonNegativeLong(
            SystemMetricsSnapshot.FIELD_PROCESS_CPU_TIME_MS,
        ) {
            Process.getElapsedCpuTime()
        }

        val statFs = state.capture(
            fields = listOf(
                SystemMetricsSnapshot.FIELD_STORAGE_TOTAL_BYTES,
                SystemMetricsSnapshot.FIELD_STORAGE_FREE_BYTES,
            ),
        ) {
            StatFs(context.filesDir.absolutePath)
        }
        val storageTotalBytes = statFs?.let {
            state.positiveLong(SystemMetricsSnapshot.FIELD_STORAGE_TOTAL_BYTES) { it.totalBytes }
        }
        var storageFreeBytes = statFs?.let {
            state.nonNegativeLong(SystemMetricsSnapshot.FIELD_STORAGE_FREE_BYTES) {
                it.freeBytes
            }
        }
        if (storageTotalBytes != null && storageFreeBytes != null && storageFreeBytes > storageTotalBytes) {
            state.unavailable(SystemMetricsSnapshot.FIELD_STORAGE_FREE_BYTES)
            storageFreeBytes = null
        }

        val displayMode = state.capture(listOf(SystemMetricsSnapshot.FIELD_DISPLAY_MODE)) {
            val associatedDisplay = try {
                context.display
            } catch (_: Exception) {
                null
            }
            val display = associatedDisplay
                ?: context.getSystemService(DisplayManager::class.java)
                    ?.getDisplay(Display.DEFAULT_DISPLAY)
                ?: throw IllegalStateException()
            val mode = display.mode
            DisplayModeSnapshot(
                modeId = mode.modeId,
                width = mode.physicalWidth,
                height = mode.physicalHeight,
                refreshRateHz = mode.refreshRate,
            ).takeIf { snapshot ->
                snapshot.modeId > 0 &&
                    snapshot.width > 0 &&
                    snapshot.height > 0 &&
                    snapshot.refreshRateHz > 0.0f &&
                    snapshot.refreshRateHz.isFinite()
            } ?: throw IllegalStateException()
        }

        val packageInfo = state.capture(
            fields = listOf(
                SystemMetricsSnapshot.FIELD_APP_VERSION_NAME,
                SystemMetricsSnapshot.FIELD_APP_VERSION_CODE,
            ),
        ) {
            packageInfo()
        }
        val appVersionName = packageInfo?.let {
            state.nonBlank(SystemMetricsSnapshot.FIELD_APP_VERSION_NAME) { it.versionName }
        }
        val appVersionCode = packageInfo?.let {
            state.positiveLong(SystemMetricsSnapshot.FIELD_APP_VERSION_CODE) {
                it.longVersionCode
            }
        }
        val thermalStatus = state.nonNegativeInt(SystemMetricsSnapshot.FIELD_THERMAL_STATUS) {
            context.getSystemService(PowerManager::class.java)?.currentThermalStatus
                ?: throw IllegalStateException()
        }

        return SystemMetricsSnapshot(
            capturedAtEpochMillis = System.currentTimeMillis(),
            board = board,
            product = product,
            manufacturer = manufacturer,
            sdkInt = sdkInt,
            release = release,
            fingerprint = fingerprint,
            totalMemoryBytes = totalMemoryBytes,
            availableMemoryBytes = availableMemoryBytes,
            appPssKb = appPssKb,
            processCpuTimeMs = processCpuTimeMs,
            storageTotalBytes = storageTotalBytes,
            storageFreeBytes = storageFreeBytes,
            displayMode = displayMode,
            appVersionName = appVersionName,
            appVersionCode = appVersionCode,
            thermalStatus = thermalStatus,
            unavailableFieldCodes = state.unavailableFields,
        )
    }

    @Suppress("DEPRECATION")
    private fun packageInfo(): PackageInfo = context.packageManager.getPackageInfo(
        context.packageName,
        0,
    )

    private class CollectionState {
        private val mutableUnavailableFields = sortedSetOf<String>()
        val unavailableFields: Set<String>
            get() = mutableUnavailableFields

        fun unavailable(field: String) {
            mutableUnavailableFields += field
        }

        fun <T> capture(fields: Collection<String>, read: () -> T): T? = try {
            read()
        } catch (_: Exception) {
            mutableUnavailableFields += fields
            null
        }

        fun nonBlank(field: String, read: () -> String?): String? =
            capture(listOf(field), read)?.trim()?.takeIf(String::isNotEmpty)
                ?: unavailable(field).let { null }

        fun positiveInt(field: String, read: () -> Int): Int? =
            capture(listOf(field), read)?.takeIf { it > 0 }
                ?: unavailable(field).let { null }

        fun nonNegativeInt(field: String, read: () -> Int): Int? =
            capture(listOf(field), read)?.takeIf { it >= 0 }
                ?: unavailable(field).let { null }

        fun positiveLong(field: String, read: () -> Long): Long? =
            capture(listOf(field), read)?.takeIf { it > 0L }
                ?: unavailable(field).let { null }

        fun nonNegativeLong(field: String, read: () -> Long): Long? =
            capture(listOf(field), read)?.takeIf { it >= 0L }
                ?: unavailable(field).let { null }
    }
}
