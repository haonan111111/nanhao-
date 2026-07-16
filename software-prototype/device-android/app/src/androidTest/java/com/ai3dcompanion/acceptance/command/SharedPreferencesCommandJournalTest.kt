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

    private fun assertParseFails(json: String, expectedCode: String) {
        try {
            DeviceCommandJsonParser.parse(json)
            fail("Expected parser rejection")
        } catch (exception: DeviceCommandParseException) {
            assertEquals(expectedCode, exception.code)
        }
    }

    private fun avatarJson(): String = """{"command_id":"command-1","request_id":"request-1","device_id":"device-1","expires_at":"2026-07-16T00:00:00+00:00","type":"avatar_state","payload":{"state":"speaking","emotion":"happy","action":"wave"}}"""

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
