package com.ai3dcompanion.acceptance.identity

import android.content.Context
import android.os.Build

/**
 * Stable, human-reconcilable identity of the physical sample under test.
 *
 * Values are best-effort placeholders read from [Build] and package metadata.
 * They are intentionally NOT obfuscated: acceptance reports must be reproducible
 * and auditable. Sensitive identifiers such as the hardware serial are read only
 * through the non-permission [Build.SERIAL] field, which modern Android returns
 * as "unknown" when the caller lacks entitlement, so no PII is ever collected.
 */
data class DeviceIdentity(
    val deviceId: String,
    val supplier: String,
    val sampleId: String,
    val boardModel: String,
    val firmwareVersion: String,
    val appVersion: String,
    val androidBuild: String,
)

object DeviceIdentityCollector {
    fun collect(deviceId: String, context: Context): DeviceIdentity {
        val appVersion = readAppVersion(context)
        return DeviceIdentity(
            deviceId = sanitize(deviceId, "unknown"),
            supplier = sanitize(Build.MANUFACTURER, "unknown"),
            sampleId = sanitize(Build.SERIAL, "unknown"),
            boardModel = sanitize(Build.BOARD, "unknown"),
            firmwareVersion = sanitize(Build.ID ?: Build.DISPLAY, "unknown"),
            appVersion = appVersion,
            androidBuild = sanitize(Build.VERSION.RELEASE, "unknown"),
        )
    }

    private fun readAppVersion(context: Context): String {
        return try {
            val packageInfo = context.packageManager.getPackageInfo(context.packageName, 0)
            sanitize(packageInfo.versionName, "unknown")
        } catch (_: Exception) {
            "unknown"
        }
    }

    private fun sanitize(value: String?, default: String): String {
        val trimmed = value?.trim().orEmpty()
        return if (trimmed.isEmpty()) default else trimmed.take(MAX_FIELD_LENGTH)
    }

    private const val MAX_FIELD_LENGTH = 128
}
