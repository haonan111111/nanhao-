package com.ai3dcompanion.acceptance.command

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

@RunWith(AndroidJUnit4::class)
class SharedPreferencesCommandJournalTest {
    @Test
    fun succeededStateSurvivesJournalReconstruction() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val preferencesName = "command-journal-rebuild"
        context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE).edit().clear().commit()
        val command = DeviceCommandJsonParser.parse(avatarJson())
        val first = SharedPreferencesCommandJournal(context, preferencesName)

        assertEquals(JournalRegistration.RECEIVED, first.register(command))
        assertTrue(first.transition(command.commandId, JournalState.RECEIVED, JournalState.EXECUTING))
        assertTrue(first.transition(command.commandId, JournalState.EXECUTING, JournalState.SUCCEEDED))

        assertEquals(JournalState.SUCCEEDED, SharedPreferencesCommandJournal(context, preferencesName).state(command.commandId))
    }

    @Test
    fun parserRejectsUnknownFieldsAndAvatarValuesOutsideProtocolAllowlists() {
        assertParseFails("""{"command_id":"command-1","request_id":"request-1","device_id":"device-1","expires_at":"2026-07-16T00:00:00Z","type":"avatar_state","payload":{"state":"speaking","emotion":"happy","action":"wave","extra":true}}""", "invalid")
        assertParseFails("""{"command_id":"command-1","request_id":"request-1","device_id":"device-1","expires_at":"2026-07-16T00:00:00Z","type":"avatar_state","payload":{"state":"dancing","emotion":"happy","action":"wave"}}""", "invalid")
        assertParseFails("""{"command_id":"command-1","request_id":"request-1","device_id":"device-1","expires_at":"2026-07-16T00:00:00Z","type":"avatar_state","payload":{"state":"speaking","emotion":"happy","action":"wave"},"unexpected":null}""", "invalid")
    }

    @Test
    fun parserRejectsNonMockAudioAndNonNullAudioSourcesAsUnsupported() {
        assertParseFails(audioJson(mode = "url"), "unsupported")
        assertParseFails(audioJson(audioUrl = "https://example.invalid/audio.mp3"), "unsupported")
    }

    @Test
    fun parserRejectsExplicitNullForNonNullableOptionalEnvelopeFields() {
        listOf("time", "ttl_ms", "attempt_count", "max_attempts").forEach { field ->
            val command = JSONObject(avatarJson()).put(field, JSONObject.NULL).toString()

            assertParseFails(command, "invalid")
        }
    }

    @Test
    fun parserAcceptsBackendNullableMetadataAndRejectsInvalidNullableMetadata() {
        val avatar = DeviceCommandJsonParser.parse(backendPendingAvatarJson())
        assertEquals("command-1", avatar.commandId)

        val audio = DeviceCommandJsonParser.parse(backendMockAudioJson())
        assertEquals(null, (audio.payload as AudioTtsPayload).durationMs)

        assertParseFails(
            JSONObject(backendPendingAvatarJson()).put("last_delivered_at", 7).toString(),
            "invalid",
        )
        listOf("not-a-duration", -1, 300_001).forEach { durationMs ->
            assertParseFails(
                JSONObject(backendMockAudioJson()).apply {
                    getJSONObject("payload").put("duration_ms", durationMs)
                }.toString(),
                "invalid",
            )
        }
    }

    @Test
    fun journalStoresDigestInsteadOfTtsText() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val preferencesName = "command-journal-privacy"
        context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE).edit().clear().commit()
        val secretText = "do not persist this tts text"
        val command = DeviceCommandJsonParser.parse(audioJson(text = secretText))
        val journal = SharedPreferencesCommandJournal(context, preferencesName)

        assertEquals(JournalRegistration.RECEIVED, journal.register(command))

        val stored = context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE).getString("command_entries", null)
        assertNotNull(stored)
        assertFalse(stored!!.contains(secretText))
        val entry = JSONObject(stored).getJSONObject(command.commandId)
        assertEquals("audio_tts", entry.getString("type"))
        assertTrue(entry.getString("payload_digest").matches(Regex("[0-9a-f]{64}")))
    }

    @Test
    fun pruneRetainsOneThousandNewestEntriesWithStableCommandIdTieBreak() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val preferencesName = "command-journal-prune"
        context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE).edit().clear().commit()
        val journal = SharedPreferencesCommandJournal(context, preferencesName, clock = { 100L })

        repeat(1001) { index ->
            val id = "command-" + index.toString().padStart(4, '0')
            assertEquals(JournalRegistration.RECEIVED, journal.register(DeviceCommand(
                commandId = id,
                requestId = "request-$id",
                deviceId = "device-1",
                type = "avatar_state",
                expiresAtEpochMs = 101L,
                payload = AvatarStatePayload("speaking", "happy", "wave"),
            )))
        }

        journal.prune()

        assertEquals(null, journal.state("command-1000"))
        assertEquals(JournalState.RECEIVED, journal.state("command-0000"))
    }

    @Test
    fun twoJournalInstancesExecuteOneCommandOnlyOnce() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val preferencesName = "command-journal-concurrency"
        context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE).edit().clear().commit()
        val command = DeviceCommandJsonParser.parse(avatarJson())
        val actionCount = AtomicInteger()
        val start = CountDownLatch(1)
        val completed = CountDownLatch(2)
        val outcomes = Array(2) { AtomicReference<ExecutionOutcome>() }
        val first = CommandExecutor("device-1", SharedPreferencesCommandJournal(context, preferencesName)) {
            actionCount.incrementAndGet()
            true
        }
        val second = CommandExecutor("device-1", SharedPreferencesCommandJournal(context, preferencesName)) {
            actionCount.incrementAndGet()
            true
        }

        listOf(first, second).forEachIndexed { index, executor ->
            Thread {
                start.await()
                outcomes[index].set(executor.execute(command, 0L))
                completed.countDown()
            }.start()
        }
        start.countDown()

        assertTrue(completed.await(5, TimeUnit.SECONDS))
        assertEquals(1, actionCount.get())
        assertTrue(outcomes.map { it.get().code }.containsAll(listOf("executed", "ack_only")))
    }

    @Test
    fun malformedRootAndEntryFailClosedWithoutExecutingOrAcknowledging() {
        val context = ApplicationProvider.getApplicationContext<Context>()
        listOf(
            "{",
            """{"command-1":{"command_id":"command-1","state":"SUCCEEDED"}}""",
        ).forEachIndexed { index, corruptedEntries ->
            val preferencesName = "command-journal-corrupt-$index"
            context.getSharedPreferences(preferencesName, Context.MODE_PRIVATE)
                .edit()
                .putString("command_entries", corruptedEntries)
                .commit()
            var actionCount = 0
            val executor = CommandExecutor("device-1", SharedPreferencesCommandJournal(context, preferencesName)) {
                actionCount += 1
                true
            }

            val outcome = executor.execute(DeviceCommand(
                commandId = "command-1",
                requestId = "request-1",
                deviceId = "device-1",
                type = "audio_tts",
                expiresAtEpochMs = 1L,
                payload = AudioTtsPayload("private tts text", "default", "mock", "mock_tts"),
            ), 0L)

            assertEquals(ExecutionOutcome(false, false, "storage_corrupt"), outcome)
            assertEquals(0, actionCount)
            assertFalse(outcome.code.contains("private"))
        }
    }

    private fun assertParseFails(json: String, expectedCode: String) {
        try {
            DeviceCommandJsonParser.parse(json)
            fail("Expected parser rejection")
        } catch (exception: DeviceCommandParseException) {
            assertEquals(expectedCode, exception.code)
        }
    }

    private fun avatarJson(): String = """{"command_id":"command-1","request_id":"request-1","device_id":"device-1","expires_at":"2026-07-16T00:00:00+00:00","type":"avatar_state","payload":{"state":"speaking","emotion":"happy","action":"wave"}}"""

    private fun backendPendingAvatarJson(): String = JSONObject(avatarJson()).apply {
        put("time", "2026-07-16T00:00:00+00:00")
        put("ttl_ms", 30_000)
        put("attempt_count", 0)
        put("max_attempts", 3)
        put("last_delivered_at", JSONObject.NULL)
    }.toString()

    private fun backendMockAudioJson(): String = JSONObject(audioJson()).apply {
        getJSONObject("payload").put("duration_ms", JSONObject.NULL)
    }.toString()

    private fun audioJson(
        text: String = "hello",
        mode: String = "mock",
        audioUrl: String? = null,
    ): String = JSONObject().apply {
        put("command_id", "command-1")
        put("request_id", "request-1")
        put("device_id", "device-1")
        put("expires_at", "2026-07-16T00:00:00+00:00")
        put("type", "audio_tts")
        put("payload", JSONObject().apply {
            put("text", text)
            put("voice", "default")
            put("mode", mode)
            put("provider", "mock_tts")
            put("audio_url", audioUrl)
            put("audio_base64", JSONObject.NULL)
            put("mime_type", JSONObject.NULL)
        })
    }.toString()
}
