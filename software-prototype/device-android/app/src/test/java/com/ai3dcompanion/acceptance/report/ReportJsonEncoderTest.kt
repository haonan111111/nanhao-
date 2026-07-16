package com.ai3dcompanion.acceptance.report

import com.ai3dcompanion.acceptance.model.AcceptanceCheck
import com.ai3dcompanion.acceptance.model.AcceptanceReport
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test

class ReportJsonEncoderTest {
    @Test
    fun reportUsesVersionedSchemaAndDoesNotLeakSecrets() {
        val report = AcceptanceReport(
            runId = "run-1",
            deviceId = "sample-1",
            supplier = "vendor",
            sampleId = "sample-1",
            boardModel = "RK3588",
            firmwareVersion = "fw-1",
            appVersion = "0.1.0",
            androidBuild = "12",
            startedAt = "2026-07-15T00:00:00Z",
            endedAt = null,
            checks = emptyList(),
            metrics = mapOf("fps_average" to 30.0),
            overallStatus = CheckStatus.NOT_RUN,
        )

        val json = ReportJsonEncoder.encode(report)

        assertTrue(json.contains("\"schema_version\":\"hardware.acceptance.v1\""))
        assertFalse(json.contains("token", ignoreCase = true))
        assertFalse(json.contains("raw_audio", ignoreCase = true))
    }

    @Test
    fun reportEscapesJsonStringsAndUsesSnakeCaseKeysInDeterministicOrder() {
        val report = AcceptanceReport(
            runId = "run-\\\"1\n",
            deviceId = "device\u0001",
            supplier = "supplier",
            sampleId = "sample",
            boardModel = "RK3588",
            firmwareVersion = "fw",
            appVersion = "0.1.0",
            androidBuild = "12",
            startedAt = "2026-07-15T00:00:00Z",
            endedAt = "2026-07-15T00:01:00Z",
            checks = listOf(
                AcceptanceCheck(
                    id = "display",
                    status = CheckStatus.PASS,
                    expected = "shows \\\"ready\\\"",
                    observed = "line one\nline two",
                    errorCode = null,
                    evidence = "C:\\evidence",
                ),
            ),
            metrics = linkedMapOf("z_metric" to 2.0, "a_metric" to 1.0),
            overallStatus = CheckStatus.PASS,
        )

        val json = ReportJsonEncoder.encode(report)

        val topLevelWireKeys = listOf(
            "\"schema_version\"",
            "\"run_id\"",
            "\"device_id\"",
            "\"supplier\"",
            "\"sample_id\"",
            "\"board_model\"",
            "\"firmware_version\"",
            "\"app_version\"",
            "\"android_build\"",
            "\"started_at\"",
            "\"ended_at\"",
            "\"checks\"",
            "\"metrics\"",
            "\"overall_status\"",
        )

        topLevelWireKeys.forEach { key -> assertTrue(json.contains(key)) }
        assertTrue(topLevelWireKeys.map(json::indexOf).zipWithNext().all { (first, second) -> first < second })
        assertFalse(json.contains("\"runId\""))
        assertTrue(json.startsWith("{\"schema_version\":\"hardware.acceptance.v1\",\"run_id\":\"run-\\\\\\\"1\\n\""))
        assertTrue(json.contains("\"device_id\":\"device\\u0001\""))
        assertTrue(json.contains("\"expected\":\"shows \\\\\\\"ready\\\\\\\"\""))
        assertTrue(json.contains("\"observed\":\"line one\\nline two\""))
        assertTrue(json.contains("\"evidence\":\"C:\\\\evidence\""))
        assertTrue(json.contains("\"overall_status\":\"pass\""))
        assertTrue(json.indexOf("\"a_metric\"") < json.indexOf("\"z_metric\""))
    }

    @Test
    fun reportPreservesValidSurrogatePairsAndRejectsLoneSurrogates() {
        val validJson = ReportJsonEncoder.encode(report(deviceId = "device-\uD83D\uDE80"))
        assertTrue(validJson.contains("\"device_id\":\"device-\uD83D\uDE80\""))

        listOf("\uD800", "\uDC00").forEach { invalidUtf16 ->
            try {
                ReportJsonEncoder.encode(report(deviceId = invalidUtf16))
                fail("Expected lone surrogate to be rejected")
            } catch (exception: IllegalArgumentException) {
                assertEquals("report_json_invalid_utf16", exception.message)
            }
        }
    }

    private fun report(deviceId: String): AcceptanceReport = AcceptanceReport(
        runId = "run-1",
        deviceId = deviceId,
        supplier = "vendor",
        sampleId = "sample-1",
        boardModel = "RK3588",
        firmwareVersion = "fw-1",
        appVersion = "0.1.0",
        androidBuild = "12",
        startedAt = "2026-07-15T00:00:00Z",
        endedAt = null,
        checks = emptyList(),
        metrics = emptyMap(),
        overallStatus = CheckStatus.NOT_RUN,
    )
}
