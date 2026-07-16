package com.ai3dcompanion.acceptance.service

import com.ai3dcompanion.acceptance.command.AudioTtsPayload
import com.ai3dcompanion.acceptance.command.AvatarStatePayload
import com.ai3dcompanion.acceptance.command.CommandExecutor
import com.ai3dcompanion.acceptance.command.CommandJournal
import com.ai3dcompanion.acceptance.command.DeviceCommand
import com.ai3dcompanion.acceptance.command.JournalRegistration
import com.ai3dcompanion.acceptance.command.JournalState
import com.ai3dcompanion.acceptance.command.payloadDigest
import com.ai3dcompanion.acceptance.network.BackendClient
import com.ai3dcompanion.acceptance.network.RetryPolicy
import java.util.ArrayDeque
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DeviceAgentLoopTest {
    @Test
    fun startupPostsExactCapabilitiesAndSuccessfulExecutionIsAcknowledged() {
        val stop = AtomicBoolean(false)
        val journal = FakeCommandJournal()
        val backend = FakeBackendClient(pendingResults = dequeOf({ listOf(avatarCommand()) }))
        var actionCount = 0
        val executor = CommandExecutor(DEVICE_ID, journal) { actionCount += 1; true }

        createLoop(backend, executor, journal, stop) { _: Long -> stop.set(true) }.run()

        assertEquals(listOf(listOf("avatar_state", "audio_tts")), backend.capabilities)
        assertEquals(1, actionCount)
        assertEquals(listOf(listOf("command-1")), backend.acknowledgements)
        assertEquals(JournalState.ACKNOWLEDGED, journal.state("command-1"))
        assertEquals(listOf(Event("android_device.command_executed", "executed")), backend.events)
    }

    @Test
    fun journalMovesToAcknowledgedOnlyAfterBackendConfirmsAck() {
        val stop = AtomicBoolean(false)
        val journal = FakeCommandJournal()
        val backend = FakeBackendClient(
            pendingResults = dequeOf({ listOf(avatarCommand()) }),
            acknowledgeResults = dequeOf(false),
        )
        backend.beforeAcknowledge = {
            assertEquals(JournalState.SUCCEEDED, journal.state("command-1"))
        }
        val executor = CommandExecutor(DEVICE_ID, journal) { true }

        createLoop(backend, executor, journal, stop) { _: Long -> stop.set(true) }.run()

        assertEquals(JournalState.SUCCEEDED, journal.state("command-1"))
        assertEquals(listOf(listOf("command-1")), backend.acknowledgements)
    }

    @Test
    fun succeededDuplicateIsAcknowledgedWithoutReplayingLocalAction() {
        val stop = AtomicBoolean(false)
        val journal = FakeCommandJournal().apply {
            register(avatarCommand())
            transition("command-1", JournalState.RECEIVED, JournalState.EXECUTING)
            transition("command-1", JournalState.EXECUTING, JournalState.SUCCEEDED)
        }
        val backend = FakeBackendClient(pendingResults = dequeOf({ listOf(avatarCommand()) }))
        var actionCount = 0
        val executor = CommandExecutor(DEVICE_ID, journal) { actionCount += 1; true }

        createLoop(backend, executor, journal, stop) { _: Long -> stop.set(true) }.run()

        assertEquals(0, actionCount)
        assertEquals(JournalState.ACKNOWLEDGED, journal.state("command-1"))
        assertEquals(listOf(Event("android_device.command_executed", "ack_only")), backend.events)
    }

    @Test
    fun failedExecutionPostsPayloadFreeEventAndIsNeverAcknowledged() {
        val stop = AtomicBoolean(false)
        val journal = FakeCommandJournal()
        val backend = FakeBackendClient(pendingResults = dequeOf({ listOf(audioCommand()) }))
        val executor = CommandExecutor(DEVICE_ID, journal) { false }

        createLoop(backend, executor, journal, stop) { _: Long -> stop.set(true) }.run()

        assertTrue(backend.acknowledgements.isEmpty())
        assertEquals(listOf(Event("android_device.command_failed", "indeterminate")), backend.events)
        assertFalse(backend.events.single().detail.contains("private tts text"))
    }

    @Test
    fun successfulCycleResetsRetryAttemptAndEveryIterationSleeps() {
        val stop = AtomicBoolean(false)
        val journal = FakeCommandJournal()
        val backend = FakeBackendClient(
            pendingResults = dequeOf(
                { throw IllegalStateException("offline") },
                { emptyList() },
                { throw IllegalStateException("offline again") },
            ),
        )
        val executor = CommandExecutor(DEVICE_ID, journal) { true }
        val delays = mutableListOf<Long>()
        val loop = createLoop(backend, executor, journal, stop) { delay ->
            delays += delay
            if (delays.size == 3) stop.set(true)
        }

        loop.run()

        assertEquals(listOf(1_000L, POLL_INTERVAL_MS, 1_000L), delays)
        assertEquals(3, backend.pendingCalls)
    }

    private fun createLoop(
        backend: BackendClient,
        executor: CommandExecutor,
        journal: CommandJournal,
        stop: AtomicBoolean,
        sleeper: (Long) -> Unit,
    ) = DeviceAgentLoop(
        backendClient = backend,
        commandExecutor = executor,
        commandJournal = journal,
        deviceId = DEVICE_ID,
        pollIntervalMs = POLL_INTERVAL_MS,
        retryPolicy = RetryPolicy(),
        clock = { NOW },
        sleeper = sleeper,
        jitterUnit = { 0.5 },
        stopRequested = stop::get,
    )

    private fun avatarCommand() = DeviceCommand(
        commandId = "command-1",
        requestId = "request-1",
        deviceId = DEVICE_ID,
        type = "avatar_state",
        expiresAtEpochMs = NOW + 10_000,
        payload = AvatarStatePayload("speaking", "happy", "wave"),
    )

    private fun audioCommand() = DeviceCommand(
        commandId = "command-1",
        requestId = "request-1",
        deviceId = DEVICE_ID,
        type = "audio_tts",
        expiresAtEpochMs = NOW + 10_000,
        payload = AudioTtsPayload("private tts text", "default", "mock", "mock_tts"),
    )

    private class FakeBackendClient(
        private val pendingResults: ArrayDeque<() -> List<DeviceCommand>> = ArrayDeque(),
        private val acknowledgeResults: ArrayDeque<Boolean> = ArrayDeque(),
    ) : BackendClient {
        val capabilities = mutableListOf<List<String>>()
        val events = mutableListOf<Event>()
        val acknowledgements = mutableListOf<List<String>>()
        var beforeAcknowledge: () -> Unit = {}
        var pendingCalls = 0

        override fun pending(deviceId: String, limit: Int): List<DeviceCommand> {
            pendingCalls += 1
            return if (pendingResults.isEmpty()) emptyList() else pendingResults.removeFirst().invoke()
        }

        override fun acknowledge(deviceId: String, commandIds: List<String>): Boolean {
            beforeAcknowledge()
            acknowledgements += commandIds.toList()
            return if (acknowledgeResults.isEmpty()) true else acknowledgeResults.removeFirst()
        }

        override fun postEvent(deviceId: String, type: String, detail: String): Boolean {
            events += Event(type, detail)
            return true
        }

        override fun postCapabilities(deviceId: String, capabilities: List<String>): Boolean {
            this.capabilities += capabilities.toList()
            return true
        }
    }

    private class FakeCommandJournal : CommandJournal {
        private val entries = mutableMapOf<String, Entry>()

        override fun state(commandId: String): JournalState? = entries[commandId]?.state

        override fun register(command: DeviceCommand): JournalRegistration {
            val existing = entries[command.commandId]
            val digest = command.payloadDigest()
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

    private data class Event(val type: String, val detail: String)

    private fun <T> dequeOf(vararg values: T): ArrayDeque<T> = ArrayDeque(values.toList())

    private companion object {
        const val DEVICE_ID = "device-1"
        const val NOW = 1_700_000_000_000L
        const val POLL_INTERVAL_MS = 2_500L
    }
}
