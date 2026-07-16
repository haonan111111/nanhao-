package com.ai3dcompanion.acceptance.command

enum class JournalState { RECEIVED, EXECUTING, SUCCEEDED, ACKNOWLEDGED, INDETERMINATE }

enum class JournalRegistration { RECEIVED, EXISTING, CONFLICT }

class CommandJournalStorageException : IllegalStateException("command_journal_storage_corrupt")

interface CommandJournal {
    fun state(commandId: String): JournalState?
    fun register(command: DeviceCommand): JournalRegistration
    fun transition(commandId: String, expected: JournalState?, next: JournalState): Boolean
    fun prune(maxEntries: Int = 1000)
}

data class ExecutionOutcome(val success: Boolean, val shouldAck: Boolean, val code: String)
