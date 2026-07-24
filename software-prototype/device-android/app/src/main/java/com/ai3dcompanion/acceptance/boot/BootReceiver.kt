package com.ai3dcompanion.acceptance.boot

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import com.ai3dcompanion.acceptance.ConfigActivity
import com.ai3dcompanion.acceptance.config.AcceptanceConfig
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.DeviceAgentStatus
import com.ai3dcompanion.acceptance.service.DeviceAgentService

/**
 * How the boot path should behave once the persisted configuration is known.
 * Kept as a sealed interface so the decision can be unit tested without a
 * [Context] or a live [BroadcastReceiver].
 */
sealed interface BootAction {
    data object StartService : BootAction

    data object OpenConfig : BootAction

    data object RecordBlocked : BootAction
}

/**
 * Listens for [Intent.ACTION_BOOT_COMPLETED] and either starts the device agent
 * service (when already configured) or guides the operator to configuration.
 *
 * Autostart failure is reported rather than hidden: if a configured start cannot
 * be issued, or a background Activity start is forbidden, the agent status is
 * recorded so operators see the real state instead of a silent false success.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action != Intent.ACTION_BOOT_COMPLETED) return
        handleBoot(context)
    }

    private fun handleBoot(context: Context) {
        val isDebugBuild = isDebug(context)
        when (decideBootAction { AcceptanceConfigStore(context, isDebugBuild).load() }) {
            BootAction.StartService -> {
                try {
                    context.startForegroundService(
                        Intent(context, DeviceAgentService::class.java)
                            .setAction(DeviceAgentService.ACTION_START),
                    )
                } catch (_: Exception) {
                    // Cannot start the foreground service (e.g. background
                    // restriction). Record the blocked state instead of lying.
                    AcceptanceConfigStore(context, isDebugBuild)
                        .recordDeviceAgentStatus(DeviceAgentStatus.NOT_CONFIGURED)
                }
            }
            BootAction.OpenConfig -> {
                try {
                    context.startActivity(
                        Intent(context, ConfigActivity::class.java)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                    )
                } catch (_: Exception) {
                    // Firmware forbids a background Activity start: fall back to
                    // recording the blocked state rather than hiding it.
                    AcceptanceConfigStore(context, isDebugBuild)
                        .recordDeviceAgentStatus(DeviceAgentStatus.NOT_CONFIGURED)
                }
            }
            BootAction.RecordBlocked -> {
                AcceptanceConfigStore(context, isDebugBuild)
                    .recordDeviceAgentStatus(DeviceAgentStatus.NOT_CONFIGURED)
            }
        }
    }

    companion object {
        /**
         * Pure decision used by [BootReceiver]. Returns [BootAction.StartService]
         * when a configuration is present, otherwise [BootAction.OpenConfig] to
         * guide the operator (the agreed default strategy). Callers that detect a
         * firmware restriction may treat the OpenConfig branch as [BootAction.RecordBlocked].
         */
        fun decideBootAction(loader: () -> AcceptanceConfig?): BootAction =
            if (loader() != null) BootAction.StartService else BootAction.OpenConfig

        fun isDebug(context: Context): Boolean = try {
            context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        } catch (_: Exception) {
            false
        }
    }
}
