package com.ai3dcompanion.acceptance.network

import com.ai3dcompanion.acceptance.command.DeviceCommand
import com.ai3dcompanion.acceptance.command.DeviceCommandJsonParser
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.nio.ByteBuffer
import java.nio.charset.CodingErrorAction
import java.nio.charset.StandardCharsets
import org.json.JSONArray
import org.json.JSONObject
import org.json.JSONTokener

class BackendClientException(code: String) : IOException(code)

internal fun interface ConnectionFactory {
    fun open(url: URL): HttpURLConnection
}

class HttpBackendClient internal constructor(
    baseUrl: String,
    private val authorizationToken: String? = null,
    private val connectionFactory: ConnectionFactory = ConnectionFactory { url ->
        url.openConnection() as HttpURLConnection
    },
) : BackendClient {
    private val baseUrl = baseUrl.trimEnd('/')

    override fun pending(deviceId: String, limit: Int): List<DeviceCommand> {
        requireDeviceId(deviceId)
        require(limit in 1..100) { "backend_pending_limit_invalid" }
        val encodedDeviceId = URLEncoder.encode(deviceId, StandardCharsets.UTF_8.name())
        val response = requestObject(
            path = "/device/commands/pending?device_id=$encodedDeviceId&limit=$limit",
            method = "GET",
        )
        if (response.optString("schema_version") != PENDING_SCHEMA) protocolInvalid()
        val items = response.opt("items") as? JSONArray ?: protocolInvalid()
        return List(items.length()) { index ->
            val item = items.opt(index) as? JSONObject ?: protocolInvalid()
            try {
                DeviceCommandJsonParser.parse(item.toString())
            } catch (_: Exception) {
                protocolInvalid()
            }
        }
    }

    override fun acknowledge(deviceId: String, commandIds: List<String>): Boolean {
        requireDeviceId(deviceId)
        if (
            commandIds.isEmpty() ||
            commandIds.any { it.isBlank() } ||
            commandIds.toSet().size != commandIds.size
        ) {
            inputInvalid()
        }
        val response = requestObject(
            path = "/device/commands/ack",
            method = "POST",
            body = JSONObject().apply {
                put("device_id", deviceId)
                put("command_ids", JSONArray(commandIds))
            },
        )
        if (response.optString("schema_version") != ACK_SCHEMA) protocolInvalid()
        val acked = response.opt("acked") as? JSONArray ?: protocolInvalid()
        val missing = response.opt("missing") as? JSONArray ?: protocolInvalid()
        val rejected = response.opt("rejected") as? JSONArray ?: protocolInvalid()
        val ackedIds = List(acked.length()) { index ->
            val entry = acked.opt(index) as? JSONObject ?: protocolInvalid()
            requireProtocolString(entry.opt("command_id"))
        }
        repeat(missing.length()) { index ->
            requireProtocolString(missing.opt(index))
        }
        repeat(rejected.length()) { index ->
            val entry = rejected.opt(index) as? JSONObject ?: protocolInvalid()
            requireProtocolString(entry.opt("command_id"))
            if (requireProtocolString(entry.opt("reason")) != REJECTED_REASON_DEVICE_MISMATCH) {
                protocolInvalid()
            }
        }
        if (missing.length() != 0 || rejected.length() != 0) return false
        if (ackedIds.size != commandIds.size || ackedIds.toSet().size != ackedIds.size) return false
        return ackedIds.toSet() == commandIds.toSet()
    }

    override fun postEvent(deviceId: String, type: String, detail: String): Boolean {
        requireDeviceId(deviceId)
        if (type.isBlank() || detail.isBlank()) inputInvalid()
        requestObject(
            path = "/device/events",
            method = "POST",
            body = JSONObject().apply {
                put("type", type)
                put("device_id", deviceId)
                put("detail", detail)
            },
        )
        return true
    }

    override fun postCapabilities(deviceId: String, capabilities: List<String>): Boolean {
        requireDeviceId(deviceId)
        if (capabilities.isEmpty() || capabilities.any { it.isBlank() }) inputInvalid()
        requestObject(
            path = "/device/events",
            method = "POST",
            body = JSONObject().apply {
                put("type", "device.capabilities")
                put("device_id", deviceId)
                put("capabilities", JSONArray(capabilities))
            },
        )
        return true
    }

    private fun requestObject(path: String, method: String, body: JSONObject? = null): JSONObject {
        val connection = try {
            connectionFactory.open(URL(baseUrl + path))
        } catch (_: Exception) {
            throw BackendClientException("backend_request_failed")
        }
        try {
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.instanceFollowRedirects = false
            connection.requestMethod = method
            connection.setRequestProperty("Accept", "application/json")
            authorizationToken?.takeIf { it.isNotBlank() }?.let { token ->
                connection.setRequestProperty("Authorization", "Bearer $token")
            }
            if (body != null) {
                val encoded = body.toString().toByteArray(StandardCharsets.UTF_8)
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.setFixedLengthStreamingMode(encoded.size)
                connection.outputStream.use { it.write(encoded) }
            }

            val status = connection.responseCode
            val stream = if (status in 200..299) connection.inputStream else connection.errorStream
                ?: throw BackendClientException("backend_http_error")
            val response = parseResponseObject(readCapped(stream))
            if (status !in 200..299) throw BackendClientException("backend_http_error")
            return response
        } catch (exception: BackendClientException) {
            throw exception
        } catch (_: Exception) {
            throw BackendClientException("backend_request_failed")
        } finally {
            connection.disconnect()
        }
    }

    private fun readCapped(stream: InputStream): ByteArray = stream.use { input ->
        val output = ByteArrayOutputStream()
        val buffer = ByteArray(8 * 1024)
        var total = 0
        while (true) {
            val read = input.read(buffer)
            if (read < 0) break
            total += read
            if (total > MAX_RESPONSE_BYTES) throw BackendClientException("backend_response_too_large")
            output.write(buffer, 0, read)
        }
        output.toByteArray()
    }

    private fun parseResponseObject(bytes: ByteArray): JSONObject {
        val text = try {
            StandardCharsets.UTF_8.newDecoder()
                .onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT)
                .decode(ByteBuffer.wrap(bytes))
                .toString()
        } catch (_: Exception) {
            throw BackendClientException("backend_response_malformed")
        }
        return try {
            val tokener = JSONTokener(text)
            val value = tokener.nextValue()
            if (value !is JSONObject) throw BackendClientException("backend_response_not_object")
            if (tokener.nextClean() != '\u0000') throw BackendClientException("backend_response_malformed")
            value
        } catch (exception: BackendClientException) {
            throw exception
        } catch (_: Exception) {
            throw BackendClientException("backend_response_malformed")
        }
    }

    private fun requireDeviceId(deviceId: String) {
        if (deviceId.isBlank()) inputInvalid()
    }

    private fun requireProtocolString(value: Any?): String =
        (value as? String)?.takeIf { it.isNotBlank() } ?: protocolInvalid()

    private fun inputInvalid(): Nothing = throw IllegalArgumentException("backend_input_invalid")

    private fun protocolInvalid(): Nothing = throw BackendClientException("backend_response_protocol_invalid")

    companion object {
        const val MAX_RESPONSE_BYTES = 1_048_576
        private const val TIMEOUT_MS = 5_000
        private const val PENDING_SCHEMA = "device.commands.pending.v1"
        private const val ACK_SCHEMA = "device.commands.ack.v1"
        private const val REJECTED_REASON_DEVICE_MISMATCH = "device_mismatch"
    }
}
