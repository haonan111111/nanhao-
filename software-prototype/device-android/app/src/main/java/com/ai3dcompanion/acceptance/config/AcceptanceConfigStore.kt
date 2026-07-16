package com.ai3dcompanion.acceptance.config

import android.content.Context
import java.net.URI

data class AcceptanceConfig(
    val baseUrl: String,
    val deviceId: String,
    val pollIntervalMs: Long,
)

enum class NotificationPermissionStatus(val storedValue: String) {
    NOT_REQUESTED("not_requested"),
    NOT_REQUIRED("not_required"),
    GRANTED("granted"),
    DENIED("denied"),
}

enum class DeviceAgentStatus(val storedValue: String) {
    NOT_CONFIGURED("not_configured"),
    RUNNING("running"),
    STOPPED("stopped"),
    FAILED("failed"),
}

class AcceptanceConfigStore(
    context: Context,
    private val isDebugBuild: Boolean,
) {
    private val preferences = context.getSharedPreferences(PREFERENCES_NAME, Context.MODE_PRIVATE)

    fun save(baseUrl: String, deviceId: String, pollIntervalMs: Long): AcceptanceConfig {
        val config = AcceptanceConfig(
            baseUrl = normalizeBaseUrl(baseUrl, isDebugBuild),
            deviceId = deviceId.trim().also {
                require(it.isNotEmpty() && it.length <= MAX_DEVICE_ID_LENGTH) { "acceptance_device_id_invalid" }
            },
            pollIntervalMs = pollIntervalMs.also {
                require(it in MIN_POLL_INTERVAL_MS..MAX_POLL_INTERVAL_MS) { "acceptance_poll_interval_invalid" }
            },
        )
        check(
            preferences.edit()
                .putString(BASE_URL_KEY, config.baseUrl)
                .putString(DEVICE_ID_KEY, config.deviceId)
                .putLong(POLL_INTERVAL_KEY, config.pollIntervalMs)
                .commit(),
        ) { "acceptance_config_commit_failed" }
        return config
    }

    fun load(): AcceptanceConfig? {
        val baseUrl = preferences.getString(BASE_URL_KEY, null) ?: return null
        val deviceId = preferences.getString(DEVICE_ID_KEY, null) ?: return null
        if (!preferences.contains(POLL_INTERVAL_KEY)) return null
        return try {
            AcceptanceConfig(
                baseUrl = normalizeBaseUrl(baseUrl, isDebugBuild),
                deviceId = deviceId.trim().also {
                    require(it.isNotEmpty() && it.length <= MAX_DEVICE_ID_LENGTH)
                },
                pollIntervalMs = preferences.getLong(POLL_INTERVAL_KEY, DEFAULT_POLL_INTERVAL_MS).also {
                    require(it in MIN_POLL_INTERVAL_MS..MAX_POLL_INTERVAL_MS)
                },
            )
        } catch (_: IllegalArgumentException) {
            null
        }
    }

    fun recordNotificationPermission(status: NotificationPermissionStatus) {
        check(
            preferences.edit().putString(NOTIFICATION_PERMISSION_KEY, status.storedValue).commit(),
        ) { "acceptance_config_commit_failed" }
    }

    fun notificationPermissionStatus(): NotificationPermissionStatus {
        val stored = preferences.getString(NOTIFICATION_PERMISSION_KEY, null)
        return NotificationPermissionStatus.entries.firstOrNull { it.storedValue == stored }
            ?: NotificationPermissionStatus.NOT_REQUESTED
    }

    fun recordDeviceAgentStatus(status: DeviceAgentStatus) {
        check(
            preferences.edit().putString(DEVICE_AGENT_STATUS_KEY, status.storedValue).commit(),
        ) { "acceptance_config_commit_failed" }
    }

    fun deviceAgentStatus(): DeviceAgentStatus? {
        val stored = preferences.getString(DEVICE_AGENT_STATUS_KEY, null)
        return DeviceAgentStatus.entries.firstOrNull { it.storedValue == stored }
    }

    companion object {
        const val DEFAULT_POLL_INTERVAL_MS = 1_000L
        const val MIN_POLL_INTERVAL_MS = 250L
        const val MAX_POLL_INTERVAL_MS = 300_000L
        private const val MAX_DEVICE_ID_LENGTH = 128
        private const val PREFERENCES_NAME = "acceptance_config"
        private const val BASE_URL_KEY = "backend_base_url"
        private const val DEVICE_ID_KEY = "device_id"
        private const val POLL_INTERVAL_KEY = "poll_interval_ms"
        private const val NOTIFICATION_PERMISSION_KEY = "notification_permission_status"
        private const val DEVICE_AGENT_STATUS_KEY = "device_agent_status"

        fun normalizeBaseUrl(value: String, isDebugBuild: Boolean): String {
            val candidate = value.trim().trimEnd('/')
            val uri = try {
                URI(candidate)
            } catch (_: Exception) {
                invalidBaseUrl()
            }
            val scheme = uri.scheme?.lowercase() ?: invalidBaseUrl()
            val host = uri.host?.removePrefix("[")?.removeSuffix("]")?.lowercase() ?: invalidBaseUrl()
            if (uri.isOpaque || uri.userInfo != null || uri.fragment != null || uri.query != null) invalidBaseUrl()
            if (uri.port !in -1..65_535) invalidBaseUrl()
            if (isAmbiguousNumericHost(host)) invalidBaseUrl()

            val allowed = when (scheme) {
                "https" -> true
                "http" -> isDebugBuild && isAllowedDebugCleartextHost(host)
                else -> false
            }
            if (!allowed) invalidBaseUrl()
            return candidate
        }

        private fun isAllowedDebugCleartextHost(host: String): Boolean {
            if (host == "localhost" || host == "::1") return true
            val octets = parseUnambiguousIpv4(host) ?: return false
            return octets[0] == 127 ||
                octets[0] == 10 ||
                (octets[0] == 172 && octets[1] in 16..31) ||
                (octets[0] == 192 && octets[1] == 168)
        }

        private fun isAmbiguousNumericHost(host: String): Boolean =
            host.all { it.isDigit() || it == '.' } && parseUnambiguousIpv4(host) == null

        private fun parseUnambiguousIpv4(host: String): List<Int>? {
            val parts = host.split('.')
            if (parts.size != 4) return null
            return parts.map { part ->
                if (part.isEmpty() || part.any { !it.isDigit() } || (part.length > 1 && part.startsWith('0'))) return null
                part.toIntOrNull()?.takeIf { it in 0..255 } ?: return null
            }
        }

        private fun invalidBaseUrl(): Nothing = throw IllegalArgumentException("acceptance_base_url_invalid")
    }
}
