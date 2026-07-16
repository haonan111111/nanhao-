package com.ai3dcompanion.acceptance.command

fun interface CommandActionRunner {
    fun execute(command: DeviceCommand): Boolean
}

class CommandExecutor(
    private val expectedDeviceId: String,
    private val journal: CommandJournal,
    private val actionRunner: CommandActionRunner,
) {
    fun execute(command: DeviceCommand, nowEpochMs: Long): ExecutionOutcome = synchronized(executionLock(command.commandId)) {
        if (!isValid(command)) return outcome(false, false, "invalid")
        if (!isSupported(command)) return outcome(false, false, "unsupported")
        if (command.expiresAtEpochMs <= nowEpochMs) return outcome(false, false, "expired")
        if (command.deviceId != expectedDeviceId) return outcome(false, false, "device_mismatch")

        try {
            when (journal.register(command)) {
                JournalRegistration.CONFLICT -> return outcome(false, false, "conflict")
                JournalRegistration.RECEIVED -> journal.prune()
                JournalRegistration.EXISTING -> Unit
            }

            when (journal.state(command.commandId)) {
                JournalState.SUCCEEDED -> outcome(true, true, "ack_only")
                JournalState.ACKNOWLEDGED -> outcome(true, false, "already_acknowledged")
                JournalState.INDETERMINATE -> outcome(false, false, "indeterminate")
                JournalState.EXECUTING -> {
                    journal.transition(command.commandId, JournalState.EXECUTING, JournalState.INDETERMINATE)
                    outcome(false, false, "indeterminate")
                }
                JournalState.RECEIVED -> executeReceived(command)
                null -> outcome(false, false, "indeterminate")
            }
        } catch (_: CommandJournalStorageException) {
            outcome(false, false, "storage_corrupt")
        }
    }

    private fun executeReceived(command: DeviceCommand): ExecutionOutcome {
        if (!journal.transition(command.commandId, JournalState.RECEIVED, JournalState.EXECUTING)) {
            return outcome(false, false, "indeterminate")
        }
        val succeeded = try {
            actionRunner.execute(command)
        } catch (_: Exception) {
            false
        }
        if (!succeeded) {
            journal.transition(command.commandId, JournalState.EXECUTING, JournalState.INDETERMINATE)
            return outcome(false, false, "indeterminate")
        }
        return if (journal.transition(command.commandId, JournalState.EXECUTING, JournalState.SUCCEEDED)) {
            outcome(true, true, "executed")
        } else {
            journal.transition(command.commandId, JournalState.EXECUTING, JournalState.INDETERMINATE)
            outcome(false, false, "indeterminate")
        }
    }

    private fun isValid(command: DeviceCommand): Boolean {
        if (command.commandId.isBlank() || command.requestId.isBlank() || command.deviceId.isBlank()) return false
        return when (val payload = command.payload) {
            is AvatarStatePayload -> command.type == "avatar_state" &&
                payload.state in AVATAR_STATES &&
                payload.emotion in AVATAR_EMOTIONS &&
                payload.action in AVATAR_ACTIONS
            is AudioTtsPayload -> command.type == "audio_tts" &&
                payload.text.isNotBlank() && payload.text.length <= 500 &&
                payload.voice.isNotBlank() && payload.mode.isNotBlank() && payload.provider.isNotBlank() &&
                (payload.durationMs == null || payload.durationMs in 0..300_000)
        }
    }

    private fun isSupported(command: DeviceCommand): Boolean = when (val payload = command.payload) {
        is AvatarStatePayload -> command.type == "avatar_state"
        is AudioTtsPayload -> command.type == "audio_tts" && payload.mode == "mock"
    }

    private fun outcome(success: Boolean, shouldAck: Boolean, code: String) = ExecutionOutcome(success, shouldAck, code)

    private companion object {
        val EXECUTION_LOCKS = Array(64) { Any() }
        val AVATAR_STATES = setOf("idle", "listening", "thinking", "speaking", "sleeping", "offline", "error")
        val AVATAR_EMOTIONS = setOf("neutral", "friendly", "surprised", "calm", "focused", "happy")
        val AVATAR_ACTIONS = setOf("idle", "idle_talk", "wake_and_wave", "listen", "confirm", "explain", "wave")

        fun executionLock(commandId: String): Any = EXECUTION_LOCKS[(commandId.hashCode() and Int.MAX_VALUE) % EXECUTION_LOCKS.size]
    }
}
