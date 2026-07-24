package com.ai3dcompanion.acceptance.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.ServiceInfo
import android.os.IBinder
import com.ai3dcompanion.acceptance.R
import com.ai3dcompanion.acceptance.MainActivity
import com.ai3dcompanion.acceptance.action.LocalActionRunner
import com.ai3dcompanion.acceptance.audio.AndroidAudioTestController
import com.ai3dcompanion.acceptance.command.CommandExecutor
import com.ai3dcompanion.acceptance.command.CommandJournal
import com.ai3dcompanion.acceptance.command.ExecutionOutcome
import com.ai3dcompanion.acceptance.command.JournalState
import com.ai3dcompanion.acceptance.command.SharedPreferencesCommandJournal
import com.ai3dcompanion.acceptance.config.AcceptanceConfig
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.DeviceAgentStatus
import com.ai3dcompanion.acceptance.identity.DeviceIdentityCollector
import com.ai3dcompanion.acceptance.render.RenderSurfaceHolder
import com.ai3dcompanion.acceptance.report.AcceptanceReportStore
import com.ai3dcompanion.acceptance.report.RunReporter
import com.ai3dcompanion.acceptance.network.BackendClient
import com.ai3dcompanion.acceptance.network.HttpBackendClient
import com.ai3dcompanion.acceptance.network.RetryPolicy
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.random.Random

internal sealed interface DeviceAgentStartDecision {
    data class Configured(val config: AcceptanceConfig) : DeviceAgentStartDecision

    data object NotConfigured : DeviceAgentStartDecision

    data object Failed : DeviceAgentStartDecision
}

internal fun decideDeviceAgentStart(loader: () -> AcceptanceConfig?): DeviceAgentStartDecision = try {
    loader()?.let(DeviceAgentStartDecision::Configured) ?: DeviceAgentStartDecision.NotConfigured
} catch (_: Exception) {
    DeviceAgentStartDecision.Failed
}

internal class DeviceAgentLifecycle(
    private val recordStatus: (DeviceAgentStatus) -> Unit,
    private val resetLoopStarted: () -> Unit,
    private val stopForeground: () -> Unit,
    private val stopService: () -> Unit,
) {
    fun finish(status: DeviceAgentStatus) {
        try {
            recordStatus(status)
        } finally {
            try {
                resetLoopStarted()
            } finally {
                try {
                    stopForeground()
                } finally {
                    stopService()
                }
            }
        }
    }
}

internal class DeviceAgentWorker(
    private val runLoop: () -> Unit,
    private val finish: (DeviceAgentStatus) -> Unit,
) {
    fun run() {
        var finalStatus = DeviceAgentStatus.FAILED
        try {
            runLoop()
            finalStatus = DeviceAgentStatus.STOPPED
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            finalStatus = DeviceAgentStatus.STOPPED
        } catch (_: Exception) {
            finalStatus = DeviceAgentStatus.FAILED
        } finally {
            finish(finalStatus)
        }
    }
}

internal class DeviceAgentLoop(
    private val backendClient: BackendClient,
    private val commandExecutor: CommandExecutor,
    private val commandJournal: CommandJournal,
    private val deviceId: String,
    private val pollIntervalMs: Long,
    private val retryPolicy: RetryPolicy = RetryPolicy(),
    private val clock: () -> Long = System::currentTimeMillis,
    private val sleeper: (Long) -> Unit = Thread::sleep,
    private val jitterUnit: () -> Double = { Random.nextDouble() },
    private val stopRequested: () -> Boolean,
) {
    init {
        require(deviceId.isNotBlank()) { "device_agent_device_id_invalid" }
        require(pollIntervalMs > 0L) { "device_agent_poll_interval_invalid" }
    }

    fun run() {
        var capabilitiesPosted = false
        var retryAttempt = 0
        while (!stopRequested()) {
            val successful = try {
                if (!capabilitiesPosted) {
                    capabilitiesPosted = backendClient.postCapabilities(deviceId, SUPPORTED_CAPABILITIES)
                    if (!capabilitiesPosted) false else runCycle()
                } else {
                    runCycle()
                }
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                return
            } catch (_: Exception) {
                false
            }

            if (stopRequested()) return
            val delayMs = if (successful) {
                retryAttempt = 0
                pollIntervalMs
            } else {
                retryPolicy.delayMs(retryAttempt, jitterUnit()).also {
                    retryAttempt = (retryAttempt + 1).coerceAtMost(MAX_RETRY_ATTEMPT)
                }
            }
            try {
                sleeper(delayMs)
            } catch (_: InterruptedException) {
                Thread.currentThread().interrupt()
                return
            }
        }
    }

    private fun runCycle(): Boolean {
        val commands = backendClient.pending(deviceId)
        var cycleSucceeded = true
        commands.forEach { command ->
            val outcome = try {
                commandExecutor.execute(command, clock())
            } catch (_: Exception) {
                ExecutionOutcome(success = false, shouldAck = false, code = "execution_error")
            }
            val eventPosted = try {
                backendClient.postEvent(
                    deviceId = deviceId,
                    type = if (outcome.success) EXECUTED_EVENT else FAILED_EVENT,
                    detail = outcome.code,
                )
            } catch (_: Exception) {
                false
            }
            if (!outcome.success || !eventPosted) cycleSucceeded = false

            if (outcome.shouldAck && eventPosted) {
                val acknowledged = try {
                    backendClient.acknowledge(deviceId, listOf(command.commandId))
                } catch (_: Exception) {
                    false
                }
                if (!acknowledged) {
                    cycleSucceeded = false
                } else {
                    val transitioned = try {
                        commandJournal.transition(command.commandId, JournalState.SUCCEEDED, JournalState.ACKNOWLEDGED)
                    } catch (_: Exception) {
                        false
                    }
                    if (!transitioned) cycleSucceeded = false
                }
            }
        }
        return cycleSucceeded
    }

    private companion object {
        const val MAX_RETRY_ATTEMPT = 30
        const val EXECUTED_EVENT = "android_device.command_executed"
        const val FAILED_EVENT = "android_device.command_failed"
        val SUPPORTED_CAPABILITIES = listOf("avatar_state", "audio_tts")
    }
}

class DeviceAgentService : Service() {
    private val worker = Executors.newSingleThreadExecutor()
    private val stopRequested = AtomicBoolean(true)
    private val loopStarted = AtomicBoolean(false)

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return when (intent?.action) {
            ACTION_START -> {
                startInForeground()
                startLoopIfConfigured()
                START_NOT_STICKY
            }
            ACTION_STOP -> {
                stopRequested.set(true)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                START_NOT_STICKY
            }
            else -> START_NOT_STICKY
        }
    }

    override fun onDestroy() {
        stopRequested.set(true)
        worker.shutdownNow()
        super.onDestroy()
    }

    private fun startLoopIfConfigured() {
        if (!loopStarted.compareAndSet(false, true)) return
        val isDebugBuild = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        val store = AcceptanceConfigStore(this, isDebugBuild)
        val lifecycle = createLifecycle(store)
        val config = when (val decision = decideDeviceAgentStart(store::load)) {
            is DeviceAgentStartDecision.Configured -> decision.config
            DeviceAgentStartDecision.NotConfigured -> {
                lifecycle.finish(DeviceAgentStatus.NOT_CONFIGURED)
                return
            }
            DeviceAgentStartDecision.Failed -> {
                lifecycle.finish(DeviceAgentStatus.FAILED)
                return
            }
        }

        // Ensure the rendering surface exists: MainActivity hosts the
        // DisplayTestView, so bring it to the foreground. If the firmware forbids
        // a background Activity start, avatar_state degrades to BLOCKED instead of
        // being claimed as rendered.
        ensureDisplayVisible()

        stopRequested.set(false)
        worker.execute {
            DeviceAgentWorker(
                runLoop = {
                    store.recordDeviceAgentStatus(DeviceAgentStatus.RUNNING)
                    val reporter = createReporter(config)
                    val audio = AndroidAudioTestController(applicationContext)
                    val journal = SharedPreferencesCommandJournal(this)
                    val commandExecutor = CommandExecutor(
                        expectedDeviceId = config.deviceId,
                        journal = journal,
                        actionRunner = LocalActionRunner(audio, RenderSurfaceHolder, reporter),
                    )
                    try {
                        DeviceAgentLoop(
                            backendClient = HttpBackendClient(config.baseUrl),
                            commandExecutor = commandExecutor,
                            commandJournal = journal,
                            deviceId = config.deviceId,
                            pollIntervalMs = config.pollIntervalMs,
                            stopRequested = stopRequested::get,
                        ).run()
                    } finally {
                        // Persist the completed report (endedAt set) before the
                        // lifecycle records the terminal status and stops.
                        reporter.finalize()
                    }
                },
                finish = lifecycle::finish,
            ).run()
        }
    }

    private fun createReporter(config: AcceptanceConfig): RunReporter {
        val identity = DeviceIdentityCollector.collect(config.deviceId, this)
        val store = AcceptanceReportStore(this)
        val runId = RUN_ID_PREFIX +
            config.deviceId.replace(Regex("[^A-Za-z0-9_-]"), "_") +
            RUN_ID_SEPARATOR +
            System.currentTimeMillis().toString(36)
        return RunReporter(runId, identity, store)
    }

    private fun ensureDisplayVisible() {
        try {
            startActivity(
                Intent(this, MainActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            )
        } catch (_: Exception) {
            // Headless firmware may forbid background Activity starts. The runner
            // degrades avatar_state to BLOCKED rather than claiming a render.
        }
    }

    private fun createLifecycle(store: AcceptanceConfigStore) = DeviceAgentLifecycle(
        recordStatus = store::recordDeviceAgentStatus,
        resetLoopStarted = { loopStarted.set(false) },
        stopForeground = { stopForeground(STOP_FOREGROUND_REMOVE) },
        stopService = ::stopSelf,
    )

    private fun startInForeground() {
        val manager = getSystemService(NotificationManager::class.java)
        manager.createNotificationChannel(
            NotificationChannel(
                NOTIFICATION_CHANNEL_ID,
                getString(R.string.device_agent_channel_name),
                NotificationManager.IMPORTANCE_LOW,
            ),
        )
        val stopIntent = Intent(this, DeviceAgentService::class.java).setAction(ACTION_STOP)
        val stopPendingIntent = PendingIntent.getService(
            this,
            0,
            stopIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
        )
        val notification = Notification.Builder(this, NOTIFICATION_CHANNEL_ID)
            .setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle(getString(R.string.device_agent_notification_title))
            .setContentText(getString(R.string.device_agent_notification_text))
            .setOngoing(true)
            .addAction(
                Notification.Action.Builder(
                    null,
                    getString(R.string.device_agent_stop_action),
                    stopPendingIntent,
                ).build(),
            )
            .build()
        startForeground(
            NOTIFICATION_ID,
            notification,
            ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC,
        )
    }

    companion object {
        const val ACTION_START = "com.ai3dcompanion.acceptance.action.START_DEVICE_AGENT"
        const val ACTION_STOP = "com.ai3dcompanion.acceptance.action.STOP_DEVICE_AGENT"
        private const val NOTIFICATION_CHANNEL_ID = "device_agent"
        private const val NOTIFICATION_ID = 1001
        private const val RUN_ID_PREFIX = "acceptance-"
        private const val RUN_ID_SEPARATOR = "-"
    }
}
