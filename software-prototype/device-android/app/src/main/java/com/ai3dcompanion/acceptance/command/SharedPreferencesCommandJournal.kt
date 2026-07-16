package com.ai3dcompanion.acceptance.command

import android.content.Context
import org.json.JSONObject

class SharedPreferencesCommandJournal(
    context: Context,
    preferencesName: String = DEFAULT_PREFERENCES_NAME,
    private val clock: () -> Long = System::currentTimeMillis,
) : CommandJournal {
    private val preferences = context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE)

    override fun state(commandId: String): JournalState? = synchronized(STORE_LOCK) {
        readEntries()[commandId]?.state
    }

    override fun register(command: DeviceCommand): JournalRegistration = synchronized(STORE_LOCK) {
        val entries = readEntries()
        val digest = command.payloadDigest()
        val existing = entries[command.commandId]
        if (existing != null) {
            return if (existing.type == command.type && existing.payloadDigest == digest) {
                JournalRegistration.EXISTING
            } else {
                JournalRegistration.CONFLICT
            }
        }

        entries[command.commandId] = JournalEntry(
            state = JournalState.RECEIVED,
            updatedEpochMs = clock(),
            type = command.type,
            payloadDigest = digest,
        )
        writeEntries(entries)
        return JournalRegistration.RECEIVED
    }

    override fun transition(commandId: String, expected: JournalState?, next: JournalState): Boolean = synchronized(STORE_LOCK) {
        val entries = readEntries()
        val existing = entries[commandId] ?: return false
        if (existing.state != expected) return false

        entries[commandId] = existing.copy(state = next, updatedEpochMs = clock())
        writeEntries(entries)
        return true
    }

    override fun prune(maxEntries: Int) = synchronized(STORE_LOCK) {
        require(maxEntries >= 0) { "command_journal_prune_limit_invalid" }
        val entries = readEntries()
        if (entries.size <= maxEntries) return

        val retainedIds = entries.entries
            .sortedWith(compareByDescending<Map.Entry<String, JournalEntry>> { it.value.updatedEpochMs }.thenBy { it.key })
            .take(maxEntries)
            .mapTo(mutableSetOf()) { it.key }
        entries.keys.retainAll(retainedIds)
        writeEntries(entries)
    }

    private fun readEntries(): MutableMap<String, JournalEntry> {
        val rawEntries = preferences.getString(ENTRIES_KEY, null) ?: return linkedMapOf()
        val json = try {
            JSONObject(rawEntries)
        } catch (_: Exception) {
            corrupt()
        }
        val entries = linkedMapOf<String, JournalEntry>()
        val keys = json.keys()
        while (keys.hasNext()) {
            val commandId = keys.next()
            val entry = json.opt(commandId) as? JSONObject ?: corrupt()
            val storedCommandId = entry.opt("command_id") as? String ?: corrupt()
            val state = (entry.opt("state") as? String)?.let { value ->
                try {
                    JournalState.valueOf(value)
                } catch (_: IllegalArgumentException) {
                    null
                }
            } ?: corrupt()
            val updatedEpochMs = when (val value = entry.opt("updated_epoch_ms")) {
                is Int -> value.toLong()
                is Long -> value
                else -> corrupt()
            }
            val type = entry.opt("type") as? String ?: corrupt()
            val payloadDigest = entry.opt("payload_digest") as? String ?: corrupt()
            if (commandId.isBlank() || storedCommandId != commandId || type.isBlank() || !DIGEST_PATTERN.matches(payloadDigest)) corrupt()
            entries[commandId] = JournalEntry(state, updatedEpochMs, type, payloadDigest)
        }
        return entries
    }

    private fun writeEntries(entries: Map<String, JournalEntry>) {
        val encoded = JSONObject()
        entries.toSortedMap().forEach { (commandId, entry) ->
            encoded.put(commandId, JSONObject().apply {
                put("command_id", commandId)
                put("state", entry.state.name)
                put("updated_epoch_ms", entry.updatedEpochMs)
                put("type", entry.type)
                put("payload_digest", entry.payloadDigest)
            })
        }
        check(preferences.edit().putString(ENTRIES_KEY, encoded.toString()).commit()) { "command_journal_commit_failed" }
    }

    private data class JournalEntry(
        val state: JournalState,
        val updatedEpochMs: Long,
        val type: String,
        val payloadDigest: String,
    )

    private companion object {
        val STORE_LOCK = Any()
        const val DEFAULT_PREFERENCES_NAME = "device_command_journal"
        const val ENTRIES_KEY = "command_entries"
        val DIGEST_PATTERN = Regex("[0-9a-f]{64}")
    }

    private fun corrupt(): Nothing = throw CommandJournalStorageException()
}
