package com.ai3dcompanion.acceptance.report

import android.content.Context
import com.ai3dcompanion.acceptance.model.AcceptanceReport
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream

class AcceptanceReportStore(context: Context) {
    private val root = context.filesDir

    fun write(report: AcceptanceReport): File {
        require(RUN_ID_PATTERN.matches(report.runId)) { "report_run_id_invalid" }

        val reports = File(root, REPORTS_DIRECTORY)
        check(reports.isDirectory || reports.mkdirs()) { "report_directory_create_failed" }

        val target = File(reports, report.runId + ".json")
        val temporary = File(reports, report.runId + ".json.tmp")
        var renamed = false
        try {
            val encodedReport = ReportJsonEncoder.encode(report).toByteArray(Charsets.UTF_8)
            FileOutputStream(temporary).use { output ->
                output.write(encodedReport)
                output.flush()
                output.fd.sync()
            }
            check(temporary.renameTo(target)) { "report_atomic_rename_failed" }
            renamed = true

            retainCompletedReports(reports, target)
            return target
        } finally {
            if (!renamed) {
                temporary.delete()
            }
        }
    }

    private fun retainCompletedReports(reports: File, protectedTarget: File) {
        val protectedTargetIsCompleted = isCompletedReport(protectedTarget)
        val completedReportsToRetain = if (protectedTargetIsCompleted) {
            COMPLETED_REPORT_LIMIT - 1
        } else {
            COMPLETED_REPORT_LIMIT
        }

        reports.listFiles()
            .orEmpty()
            .asSequence()
            .filter { file -> file.isFile && file.name.endsWith(".json") }
            .filter(::isCompletedReport)
            .filter { file -> file != protectedTarget }
            .sortedWith(
                compareByDescending<File> { file -> file.lastModified() }
                    .thenBy { file -> file.name },
            )
            .drop(completedReportsToRetain)
            .forEach { file ->
                check(file.delete()) { "report_retention_delete_failed" }
            }
    }

    private fun isCompletedReport(file: File): Boolean = try {
        val json = JSONObject(file.readText(Charsets.UTF_8))
        json.has("ended_at") && !json.isNull("ended_at")
    } catch (_: Exception) {
        false
    }

    private companion object {
        const val REPORTS_DIRECTORY = "reports"
        const val COMPLETED_REPORT_LIMIT = 50
        val RUN_ID_PATTERN = Regex("[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
    }
}
