package com.ai3dcompanion.acceptance.command

import org.json.JSONObject
import java.nio.charset.StandardCharsets
import java.security.MessageDigest
import java.time.OffsetDateTime

sealed interface DevicePayload

data class AvatarStatePayload(
    val state: String,
    val emotion: String,
    val action: String,
    val asset: String? = null,
) : DevicePayload

data class AudioTtsPayload(
    val text: String,
    val voice: String,
    val mode: String,
    val provider: String,
    val durationMs: Long? = null,
) : DevicePayload

data class DeviceCommand(
    val commandId: String,
    val requestId: String,
    val deviceId: String,
    val type: String,
    val expiresAtEpochMs: Long,
    val payload: DevicePayload,
)

class DeviceCommandParseException(val code: String) : IllegalArgumentException(code)

object DeviceCommandJsonParser {
    private val commandFields = setOf(
        "time",
        "request_id",
        "command_id",
        "device_id",
        "ttl_ms",
        "expires_at",
        "attempt_count",
        "max_attempts",
        "last_delivered_at",
        "type",
        "payload",
    )
    private val avatarStates = setOf("idle", "listening", "thinking", "speaking", "sleeping", "offline", "error")
    private val avatarEmotions = setOf("neutral", "friendly", "surprised", "calm", "focused", "happy")
    private val avatarActions = setOf("idle", "idle_talk", "wake_and_wave", "listen", "confirm", "explain", "wave")

    fun parse(rawJson: String): DeviceCommand = try {
        parseObject(JSONObject(rawJson))
    } catch (exception: DeviceCommandParseException) {
        throw exception
    } catch (_: Exception) {
        invalid()
    }

    private fun parseObject(command: JSONObject): DeviceCommand {
        rejectUnknownFields(command, commandFields)
        validateIgnoredPendingFields(command)

        val type = requiredString(command, "type")
        val payload = requiredObject(command, "payload")
        return DeviceCommand(
            commandId = requiredString(command, "command_id"),
            requestId = requiredString(command, "request_id"),
            deviceId = requiredString(command, "device_id"),
            type = type,
            expiresAtEpochMs = parseExpiresAt(requiredString(command, "expires_at")),
            payload = when (type) {
                "avatar_state" -> parseAvatarPayload(payload)
                "audio_tts" -> parseAudioPayload(payload)
                "reminder_sync" -> unsupported()
                else -> invalid()
            },
        )
    }

    private fun validateIgnoredPendingFields(command: JSONObject) {
        optionalString(command, "time")
        optionalPositiveInteger(command, "ttl_ms", 1, 300_000)
        optionalPositiveInteger(command, "attempt_count", 0, Int.MAX_VALUE)
        optionalPositiveInteger(command, "max_attempts", 1, 10)
        optionalNullableString(command, "last_delivered_at")
    }

    private fun parseAvatarPayload(payload: JSONObject): AvatarStatePayload {
        rejectUnknownFields(payload, setOf("state", "emotion", "action", "asset"))
        val state = requiredString(payload, "state").also { requireAllowed(it, avatarStates) }
        val emotion = requiredString(payload, "emotion").also { requireAllowed(it, avatarEmotions) }
        val action = requiredString(payload, "action").also { requireAllowed(it, avatarActions) }
        val asset = if (payload.has("asset") && !payload.isNull("asset")) {
            (payload.opt("asset") as? String)?.trim()?.ifEmpty { null } ?: invalid()
        } else {
            null
        }
        return AvatarStatePayload(state, emotion, action, asset)
    }

    private fun parseAudioPayload(payload: JSONObject): AudioTtsPayload {
        rejectUnknownFields(payload, setOf("text", "voice", "mode", "provider", "audio_url", "audio_base64", "mime_type", "duration_ms"))
        val text = requiredString(payload, "text")
        if (text.length > 500) invalid()
        val voice = requiredString(payload, "voice")
        val mode = requiredString(payload, "mode")
        val provider = requiredString(payload, "provider")
        if (mode != "mock") unsupported()
        listOf("audio_url", "audio_base64", "mime_type").forEach { field ->
            if (payload.has(field) && !payload.isNull(field)) unsupported()
        }
        val durationMs = optionalNullableInteger(payload, "duration_ms", 0, 300_000)?.toLong()
        return AudioTtsPayload(text, voice, mode, provider, durationMs)
    }

    private fun parseExpiresAt(value: String): Long = try {
        OffsetDateTime.parse(value).toInstant().toEpochMilli()
    } catch (_: Exception) {
        invalid()
    }

    private fun rejectUnknownFields(json: JSONObject, allowed: Set<String>) {
        val keys = json.keys()
        while (keys.hasNext()) {
            if (keys.next() !in allowed) invalid()
        }
    }

    private fun requiredObject(json: JSONObject, field: String): JSONObject = json.opt(field) as? JSONObject ?: invalid()

    private fun requiredString(json: JSONObject, field: String): String = (json.opt(field) as? String)
        ?.trim()
        ?.takeIf { it.isNotEmpty() }
        ?: invalid()

    private fun optionalString(json: JSONObject, field: String) {
        if (!json.has(field)) return
        if (json.isNull(field)) invalid()
        requiredString(json, field)
    }

    private fun optionalNullableString(json: JSONObject, field: String) {
        if (!json.has(field) || json.isNull(field)) return
        requiredString(json, field)
    }

    private fun optionalPositiveInteger(json: JSONObject, field: String, minimum: Int, maximum: Int): Int? {
        if (!json.has(field)) return null
        if (json.isNull(field)) invalid()
        return requiredInteger(json, field, minimum, maximum)
    }

    private fun optionalNullableInteger(json: JSONObject, field: String, minimum: Int, maximum: Int): Int? {
        if (!json.has(field) || json.isNull(field)) return null
        return requiredInteger(json, field, minimum, maximum)
    }

    private fun requiredInteger(json: JSONObject, field: String, minimum: Int, maximum: Int): Int {
        val value = json.opt(field)
        if (value !is Int && value !is Long) invalid()
        val longValue = (value as Number).toLong()
        if (longValue !in minimum.toLong()..maximum.toLong()) invalid()
        return longValue.toInt()
    }

    private fun requireAllowed(value: String, allowed: Set<String>) {
        if (value !in allowed) invalid()
    }

    private fun invalid(): Nothing = throw DeviceCommandParseException("invalid")

    private fun unsupported(): Nothing = throw DeviceCommandParseException("unsupported")
}

fun DeviceCommand.payloadDigest(): String {
    val values = when (val typedPayload = payload) {
        is AvatarStatePayload -> listOf(type, typedPayload.state, typedPayload.emotion, typedPayload.action, typedPayload.asset ?: "<null>")
        is AudioTtsPayload -> listOf(
            type,
            typedPayload.text,
            typedPayload.voice,
            typedPayload.mode,
            typedPayload.provider,
            typedPayload.durationMs?.toString() ?: "<null>",
        )
    }
    val canonical = values.joinToString(separator = "") { value -> value.length.toString() + ":" + value + ";" }
    return MessageDigest.getInstance("SHA-256")
        .digest(canonical.toByteArray(StandardCharsets.UTF_8))
        .joinToString(separator = "") { byte -> "%02x".format(byte.toInt() and 0xff) }
}
