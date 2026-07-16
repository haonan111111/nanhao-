package com.ai3dcompanion.acceptance.report

import com.ai3dcompanion.acceptance.model.AcceptanceCheck
import com.ai3dcompanion.acceptance.model.AcceptanceReport

object ReportJsonEncoder {
    private const val SCHEMA_VERSION = "hardware.acceptance.v1"

    fun encode(report: AcceptanceReport): String = buildString {
        append('{')
        appendStringField("schema_version", SCHEMA_VERSION)
        append(',')
        appendStringField("run_id", report.runId)
        append(',')
        appendStringField("device_id", report.deviceId)
        append(',')
        appendStringField("supplier", report.supplier)
        append(',')
        appendStringField("sample_id", report.sampleId)
        append(',')
        appendStringField("board_model", report.boardModel)
        append(',')
        appendStringField("firmware_version", report.firmwareVersion)
        append(',')
        appendStringField("app_version", report.appVersion)
        append(',')
        appendStringField("android_build", report.androidBuild)
        append(',')
        appendStringField("started_at", report.startedAt)
        append(',')
        appendNullableStringField("ended_at", report.endedAt)
        append(',')
        appendChecks(report.checks)
        append(',')
        appendMetrics(report.metrics)
        append(',')
        appendStringField("overall_status", report.overallStatus.wireValue)
        append('}')
    }

    private fun StringBuilder.appendChecks(checks: List<AcceptanceCheck>) {
        append("\"checks\":[")
        checks.forEachIndexed { index, check ->
            if (index > 0) {
                append(',')
            }
            append('{')
            appendStringField("id", check.id)
            append(',')
            appendStringField("status", check.status.wireValue)
            append(',')
            appendStringField("expected", check.expected)
            append(',')
            appendStringField("observed", check.observed)
            append(',')
            appendNullableStringField("error_code", check.errorCode)
            append(',')
            appendStringField("evidence", check.evidence)
            append('}')
        }
        append(']')
    }

    private fun StringBuilder.appendMetrics(metrics: Map<String, Double>) {
        append("\"metrics\":{")
        metrics.toSortedMap().entries.forEachIndexed { index, (name, value) ->
            require(value.isFinite()) { "metric_value_must_be_finite" }
            if (index > 0) {
                append(',')
            }
            appendQuoted(name)
            append(':')
            append(value)
        }
        append('}')
    }

    private fun StringBuilder.appendStringField(name: String, value: String) {
        appendQuoted(name)
        append(':')
        appendQuoted(value)
    }

    private fun StringBuilder.appendNullableStringField(name: String, value: String?) {
        appendQuoted(name)
        append(':')
        if (value == null) {
            append("null")
        } else {
            appendQuoted(value)
        }
    }

    private fun StringBuilder.appendQuoted(value: String) {
        append('"')
        var index = 0
        while (index < value.length) {
            val character = value[index]
            if (Character.isHighSurrogate(character)) {
                require(index + 1 < value.length && Character.isLowSurrogate(value[index + 1])) {
                    "report_json_invalid_utf16"
                }
                append(character)
                append(value[index + 1])
                index += 2
                continue
            }
            require(!Character.isLowSurrogate(character)) { "report_json_invalid_utf16" }
            when (character) {
                '"' -> append("\\\"")
                '\\' -> append("\\\\")
                '\b' -> append("\\b")
                '\u000C' -> append("\\f")
                '\n' -> append("\\n")
                '\r' -> append("\\r")
                '\t' -> append("\\t")
                else -> {
                    if (character.code < 0x20) {
                        append("\\u")
                        append(character.code.toString(16).padStart(4, '0'))
                    } else {
                        append(character)
                    }
                }
            }
            index += 1
        }
        append('"')
    }
}
