package com.ai3dcompanion.acceptance.model

enum class CheckStatus(val wireValue: String) {
    PASS("pass"),
    FAILED("failed"),
    BLOCKED("blocked"),
    NOT_RUN("not_run"),
}

data class AcceptanceCheck(
    val id: String,
    val status: CheckStatus,
    val expected: String,
    val observed: String,
    val errorCode: String? = null,
    val evidence: String = "",
)

data class SampleMetadata(
    val deviceId: String,
    val supplier: String,
    val sampleId: String,
    val boardModel: String,
    val firmwareVersion: String,
)

data class AcceptanceReport(
    val runId: String,
    val deviceId: String,
    val supplier: String,
    val sampleId: String,
    val boardModel: String,
    val firmwareVersion: String,
    val appVersion: String,
    val androidBuild: String,
    val startedAt: String,
    val endedAt: String?,
    val checks: List<AcceptanceCheck>,
    val metrics: Map<String, Double>,
    val overallStatus: CheckStatus,
)
