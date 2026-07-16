package com.ai3dcompanion.acceptance.network

import androidx.test.ext.junit.runners.AndroidJUnit4
import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.util.ArrayDeque
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class HttpBackendClientTest {
    @Test
    fun pendingUsesProtocolSchemaUtf8AndFiveSecondTimeouts() {
        val connection = FakeConnection(
            url = URL("https://unused.invalid"),
            responseBody = pendingResponse(),
        )
        val client = client(connection, authorizationToken = "top-secret-token")

        val commands = client.pending("device 1", limit = 20)

        assertEquals(1, commands.size)
        assertEquals("command-1", commands.single().commandId)
        assertEquals(
            "https://backend.example/api/device/commands/pending?device_id=device+1&limit=20",
            connection.actualUrl.toString(),
        )
        assertEquals(5_000, connection.connectTimeout)
        assertEquals(5_000, connection.readTimeout)
        assertFalse(connection.instanceFollowRedirects)
        assertEquals("GET", connection.requestMethod)
        assertEquals("application/json", connection.getRequestProperty("Accept"))
        assertEquals("Bearer top-secret-token", connection.getRequestProperty("Authorization"))
    }

    @Test
    fun postsUseExactStructuredPayloads() {
        val ack = FakeConnection(URL("https://unused.invalid"), ackResponse())
        val event = FakeConnection(URL("https://unused.invalid"), "{\"item\":{}}")
        val capabilities = FakeConnection(URL("https://unused.invalid"), "{\"item\":{}}")
        val client = client(ack, event, capabilities)

        assertTrue(client.acknowledge("device-1", listOf("command-1")))
        assertTrue(client.postEvent("device-1", "android_device.command_executed", "executed"))
        assertTrue(client.postCapabilities("device-1", listOf("avatar_state", "audio_tts")))

        assertJsonEquals(
            """{"device_id":"device-1","command_ids":["command-1"]}""",
            ack.requestBody.toString(Charsets.UTF_8.name()),
        )
        assertJsonEquals(
            """{"type":"android_device.command_executed","device_id":"device-1","detail":"executed"}""",
            event.requestBody.toString(Charsets.UTF_8.name()),
        )
        assertJsonEquals(
            """{"type":"device.capabilities","device_id":"device-1","capabilities":["avatar_state","audio_tts"]}""",
            capabilities.requestBody.toString(Charsets.UTF_8.name()),
        )
        listOf(ack, event, capabilities).forEach { posted ->
            assertEquals("POST", posted.requestMethod)
            assertEquals("application/json; charset=utf-8", posted.getRequestProperty("Content-Type"))
        }
    }

    @Test
    fun rejectedAckReturnsFalse() {
        val response = """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"command-1","reason":"device_mismatch","device_id":"other-device"}]}"""

        assertFalse(client(FakeConnection(URL("https://unused.invalid"), response)).acknowledge("device-1", listOf("command-1")))
    }

    @Test
    fun exactAckSetReturnsTrueRegardlessOfResponseOrder() {
        val response = """{"schema_version":"device.commands.ack.v1","acked":[{"command_id":"command-2","type":"audio_tts"},{"command_id":"command-1","type":"avatar_state"}],"missing":[],"rejected":[]}"""

        assertTrue(
            client(FakeConnection(URL("https://unused.invalid"), response))
                .acknowledge("device-1", listOf("command-1", "command-2")),
        )
    }

    @Test
    fun missingAckReturnsFalse() {
        val response = """{"schema_version":"device.commands.ack.v1","acked":[],"missing":["command-1"],"rejected":[]}"""

        assertFalse(client(FakeConnection(URL("https://unused.invalid"), response)).acknowledge("device-1", listOf("command-1")))
    }

    @Test
    fun duplicateAndUnexpectedAckIdsReturnFalse() {
        val duplicate = """{"schema_version":"device.commands.ack.v1","acked":[{"command_id":"command-1"},{"command_id":"command-1"}],"missing":[],"rejected":[]}"""
        val unexpected = """{"schema_version":"device.commands.ack.v1","acked":[{"command_id":"command-2"}],"missing":[],"rejected":[]}"""

        assertFalse(client(FakeConnection(URL("https://unused.invalid"), duplicate)).acknowledge("device-1", listOf("command-1")))
        assertFalse(client(FakeConnection(URL("https://unused.invalid"), unexpected)).acknowledge("device-1", listOf("command-1")))
    }

    @Test
    fun malformedAckEntriesUseFixedProtocolError() {
        val malformedResponses = listOf(
            """{"schema_version":"device.commands.ack.v1","acked":["command-1"],"missing":[],"rejected":[]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[{}],"missing":[],"rejected":[]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[{"command_id":1}],"missing":[],"rejected":[]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[{"command_id":""}],"missing":[],"rejected":[]}""",
        )

        malformedResponses.forEach(::assertAckProtocolInvalid)
    }

    @Test
    fun malformedMissingAckEntriesUseFixedProtocolError() {
        val malformedResponses = listOf(
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[1],"rejected":[]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[""],"rejected":[]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[{}],"rejected":[]}""",
        )

        malformedResponses.forEach(::assertAckProtocolInvalid)
    }

    @Test
    fun malformedRejectedAckEntriesUseFixedProtocolError() {
        val malformedResponses = listOf(
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":["command-1"]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":1,"reason":"device_mismatch"}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"","reason":"device_mismatch"}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"command-1"}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"command-1","reason":1}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"command-1","reason":""}]}""",
            """{"schema_version":"device.commands.ack.v1","acked":[],"missing":[],"rejected":[{"command_id":"command-1","reason":"expired"}]}""",
        )

        malformedResponses.forEach(::assertAckProtocolInvalid)
    }

    @Test
    fun duplicateRequestedAckIdsAreRejectedBeforeTransport() {
        try {
            client().acknowledge("device-1", listOf("command-1", "command-1"))
            fail("Expected IllegalArgumentException")
        } catch (exception: IllegalArgumentException) {
            assertEquals("backend_input_invalid", exception.message)
        }
    }

    @Test
    fun malformedNonObjectAndOversizedResponsesUseFixedSanitizedErrors() {
        assertBackendError("backend_response_not_object", responseBody = "[]")
        assertBackendError("backend_response_malformed", responseBody = "{")
        assertBackendError("backend_response_malformed", responseBody = "{} trailing")
        assertBackendError(
            "backend_response_too_large",
            responseBody = "{" + "x".repeat(HttpBackendClient.MAX_RESPONSE_BYTES) + "}",
        )
        assertBackendError(
            "backend_response_too_large",
            responseCode = 500,
            responseBody = "top-secret-token".repeat(HttpBackendClient.MAX_RESPONSE_BYTES / 8),
        )
    }

    private fun assertBackendError(expected: String, responseCode: Int = 200, responseBody: String) {
        val client = client(
            FakeConnection(URL("https://unused.invalid"), responseBody, responseCode),
            authorizationToken = "top-secret-token",
        )
        try {
            client.postEvent("device-1", "event", "detail")
            fail("Expected BackendClientException")
        } catch (exception: BackendClientException) {
            assertEquals(expected, exception.message)
            assertFalse(exception.message.orEmpty().contains("secret"))
            assertFalse(exception.message.orEmpty().contains(responseBody.take(16)))
        }
    }

    private fun assertAckProtocolInvalid(responseBody: String) {
        try {
            client(FakeConnection(URL("https://unused.invalid"), responseBody))
                .acknowledge("device-1", listOf("command-1"))
            fail("Expected BackendClientException")
        } catch (exception: BackendClientException) {
            assertEquals("backend_response_protocol_invalid", exception.message)
        }
    }

    private fun client(
        vararg connections: FakeConnection,
        authorizationToken: String? = null,
    ): HttpBackendClient {
        val queue = ArrayDeque(connections.toList())
        return HttpBackendClient(
            baseUrl = "https://backend.example/api",
            authorizationToken = authorizationToken,
            connectionFactory = ConnectionFactory { url ->
                queue.removeFirst().also { it.actualUrl = url }
            },
        )
    }

    private fun assertJsonEquals(expected: String, actual: String) {
        assertEquals(JSONObject(expected).toString(), JSONObject(actual).toString())
    }

    private fun pendingResponse(): String = """
        {
          "schema_version":"device.commands.pending.v1",
          "items":[{
            "time":"2026-07-16T00:00:00Z",
            "request_id":"request-1",
            "command_id":"command-1",
            "device_id":"device 1",
            "ttl_ms":60000,
            "expires_at":"2026-07-16T00:01:00Z",
            "attempt_count":1,
            "max_attempts":3,
            "last_delivered_at":"2026-07-16T00:00:00Z",
            "type":"avatar_state",
            "payload":{"state":"speaking","emotion":"happy","action":"wave"}
          }]
        }
    """.trimIndent()

    private fun ackResponse(): String = """
        {
          "schema_version":"device.commands.ack.v1",
          "acked":[{
            "command_id":"command-1",
            "type":"avatar_state",
            "payload":{"state":"speaking"}
          }],
          "missing":[],
          "rejected":[]
        }
    """.trimIndent()

    private class FakeConnection(
        url: URL,
        private val responseBody: String,
        private val responseCodeValue: Int = 200,
    ) : HttpURLConnection(url) {
        val requestBody = ByteArrayOutputStream()
        var actualUrl: URL = url

        override fun connect() = Unit
        override fun disconnect() = Unit
        override fun usingProxy(): Boolean = false
        override fun getResponseCode(): Int = responseCodeValue
        override fun getOutputStream(): ByteArrayOutputStream = requestBody
        override fun getInputStream(): InputStream {
            if (responseCodeValue !in 200..299) throw IllegalStateException("error response")
            return ByteArrayInputStream(responseBody.toByteArray(Charsets.UTF_8))
        }

        override fun getErrorStream(): InputStream? = if (responseCodeValue in 200..299) {
            null
        } else {
            ByteArrayInputStream(responseBody.toByteArray(Charsets.UTF_8))
        }
    }
}
