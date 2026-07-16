package com.ai3dcompanion.acceptance.command

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CommandExecutorTest {
    @Test
    fun succeededCommandIsNotExecutedTwice() {
        val journal = FakeCommandJournal()
        var actionCount = 0
        val executor = CommandExecutor("device-1", journal) {
            actionCount += 1
            true
        }
        val command = avatarCommand()

        val first = executor.execute(command, NOW)
        val duplicate = executor.execute(command, NOW)

        assertEquals(1, actionCount)
        assertEquals(ExecutionOutcome(true, true, "executed"), first)
        assertEquals(ExecutionOutcome(true, true, "ack_only"), duplicate)
    }

    @Test
    fun expiredCommandIsRejectedBeforeItIsJournaled() {
        val journal = FakeCommandJournal()
        var actionCount = 0
        val executor = CommandExecutor("device-1", journal) {
            actionCount += 1
            true
        }

        val outcome = executor.execute(avatarCommand(expiresAtEpochMs = NOW), NOW)

        assertEquals(ExecutionOutcome(false, false, "expired"), outcome)
        assertEquals(0, actionCount)
        assertEquals(null, journal.state("command-1"))
    }

    @Test
    fun failedActionIsNotAcknowledged() {
        val journal = FakeCommandJournal()
        val executor = CommandExecutor("device-1", journal) { false }

        val outcome = executor.execute(avatarCommand(), NOW)

        assertEquals(ExecutionOutcome(false, false, "indeterminate"), outcome)
        assertEquals(JournalState.INDETERMINATE, journal.state("command-1"))
    }

    @Test
    fun thrownActionIsIndeterminateWithoutLeakingPayload() {
        val journal = FakeCommandJournal()
        val executor = CommandExecutor("device-1", journal) { throw IllegalStateException("secret tts text") }

        val outcome = executor.execute(audioCommand(), NOW)

        assertEquals(ExecutionOutcome(false, false, "indeterminate"), outcome)
        assertEquals(JournalState.INDETERMINATE, journal.state("command-1"))
        assertFalse(outcome.code.contains("secret"))
    }

    @Test
    fun existingExecutingCommandBecomesIndeterminateWithoutReplay() {
        val journal = FakeCommandJournal().apply {
            register(avatarCommand())
            transition("command-1", JournalState.RECEIVED, JournalState.EXECUTING)
        }
        var actionCount = 0
        val executor = CommandExecutor("device-1", journal) {
            actionCount += 1
            true
        }

        val outcome = executor.execute(avatarCommand(), NOW)

        assertEquals(ExecutionOutcome(false, false, "indeterminate"), outcome)
        assertEquals(JournalState.INDETERMINATE, journal.state("command-1"))
        assertEquals(0, actionCount)
    }

    @Test
    fun acknowledgedAndIndeterminateCommandsAreNotReplayedOrAcknowledged() {
        val acknowledged = FakeCommandJournal().apply {
            register(avatarCommand())
            transition("command-1", JournalState.RECEIVED, JournalState.EXECUTING)
            transition("command-1", JournalState.EXECUTING, JournalState.SUCCEEDED)
            transition("command-1", JournalState.SUCCEEDED, JournalState.ACKNOWLEDGED)
        }
        val indeterminate = FakeCommandJournal().apply {
            register(avatarCommand())
            transition("command-1", JournalState.RECEIVED, JournalState.INDETERMINATE)
        }
        var actionCount = 0

        val acknowledgedOutcome = CommandExecutor("device-1", acknowledged) { actionCount += 1; true }
            .execute(avatarCommand(), NOW)
        val indeterminateOutcome = CommandExecutor("device-1", indeterminate) { actionCount += 1; true }
            .execute(avatarCommand(), NOW)

        assertEquals(ExecutionOutcome(true, false, "already_acknowledged"), acknowledgedOutcome)
        assertEquals(ExecutionOutcome(false, false, "indeterminate"), indeterminateOutcome)
        assertEquals(0, actionCount)
    }

    @Test
    fun deviceMismatchAndUnsupportedCommandsAreRejectedBeforeJournalInsertion() {
        val journal = FakeCommandJournal()
        val executor = CommandExecutor("device-1", journal) { true }

        val mismatch = executor.execute(avatarCommand(deviceId = "other-device"), NOW)
        val unsupported = executor.execute(
            audioCommand(payload = AudioTtsPayload("hello", "default", "url", "mock_tts")),
            NOW,
        )

        assertEquals(ExecutionOutcome(false, false, "device_mismatch"), mismatch)
        assertEquals(ExecutionOutcome(false, false, "unsupported"), unsupported)
        assertEquals(null, journal.state("command-1"))
    }

    @Test
    fun conflictingCommandIdIsRejectedWithoutAction() {
        val journal = FakeCommandJournal().apply { register(avatarCommand()) }
        var actionCount = 0
        val executor = CommandExecutor("device-1", journal) { actionCount += 1; true }
        val conflicting = avatarCommand(payload = AvatarStatePayload("speaking", "friendly", "wave"))

        val outcome = executor.execute(conflicting, NOW)

        assertEquals(ExecutionOutcome(false, false, "conflict"), outcome)
        assertEquals(0, actionCount)
    }

    @Test
    fun storageCorruptionIsNotExecutedOrAcknowledged() {
        var actionCount = 0
        val executor = CommandExecutor("device-1", StorageCorruptJournal()) {
            actionCount += 1
            true
        }

        val outcome = executor.execute(audioCommand(), NOW)

        assertEquals(ExecutionOutcome(false, false, "storage_corrupt"), outcome)
        assertEquals(0, actionCount)
    }

    private fun avatarCommand(
        deviceId: String = "device-1",
        expiresAtEpochMs: Long = NOW + 1,
        payload: AvatarStatePayload = AvatarStatePayload("speaking", "happy", "wave"),
    ) = DeviceCommand(
        commandId = "command-1",
        requestId = "request-1",
        deviceId = deviceId,
        type = "avatar_state",
        expiresAtEpochMs = expiresAtEpochMs,
        payload = payload,
    )

    private fun audioCommand(
        payload: AudioTtsPayload = AudioTtsPayload("private text", "default", "mock", "mock_tts"),
    ) = DeviceCommand(
        commandId = "command-1",
        requestId = "request-1",
        deviceId = "device-1",
        type = "audio_tts",
        expiresAtEpochMs = NOW + 1,
        payload = payload,
    )

    private class FakeCommandJournal : CommandJournal {
        private val entries = mutableMapOf<String, Entry>()

        override fun state(commandId: String): JournalState? = entries[commandId]?.state

        override fun register(command: DeviceCommand): JournalRegistration {
            val digest = command.payloadDigest()
            val existing = entries[command.commandId]
            if (existing == null) {
                entries[command.commandId] = Entry(JournalState.RECEIVED, command.type, digest)
                return JournalRegistration.RECEIVED
            }
            return if (existing.type == command.type && existing.digest == digest) {
                JournalRegistration.EXISTING
            } else {
                JournalRegistration.CONFLICT
            }
        }

        override fun transition(commandId: String, expected: JournalState?, next: JournalState): Boolean {
            val entry = entries[commandId] ?: return false
            if (entry.state != expected) return false
            entries[commandId] = entry.copy(state = next)
            return true
        }

        override fun prune(maxEntries: Int) = Unit

        private data class Entry(val state: JournalState, val type: String, val digest: String)
    }

    private class StorageCorruptJournal : CommandJournal {
        override fun state(commandId: String): JournalState? = throw CommandJournalStorageException()

        override fun register(command: DeviceCommand): JournalRegistration = throw CommandJournalStorageException()

        override fun transition(commandId: String, expected: JournalState?, next: JournalState): Boolean =
            throw CommandJournalStorageException()

        override fun prune(maxEntries: Int) = throw CommandJournalStorageException()
    }

    private companion object {
        const val NOW = 1_700_000_000_000L
    }
}
