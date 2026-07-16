package com.ai3dcompanion.acceptance.report

import com.ai3dcompanion.acceptance.model.AcceptanceReport
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream

class AcceptanceReportStore(private val root: File) {
    fun write(report: AcceptanceReport): File {
        require(RUN_ID_PATTERN.matches(report.runId)) { "report_run_id_invalid" }

        val reports = File(root, REPORTS_DIRECTORY)
        check(reports.isDirectory || reports.mkdirs()) { "report_directory_create_failed" }

        val target = File(reports, report.runId + ".json")
        val temporary = File(reports, report.runId + ".json.tmp")
        val encodedReport = ReportJsonEncoder.encode(report).toByteArray(Charsets.UTF_8)

        FileOutputStream(temporary).use { output ->
            output.write(encodedReport)
            output.flush()
            output.fd.sync()
        }
        check(temporary.renameTo(target)) { "report_atomic_rename_failed" }

        retainCompletedReports(reports)
        return target
    }

    private fun retainCompletedReports(reports: File) {
        reports.listFiles()
            .orEmpty()
            .asSequence()
            .filter { file -> file.isFile && file.name.endsWith(".json") }
            .filter(::isCompletedReport)
            .sortedWith(
                compareByDescending<File> { file -> file.lastModified() }
                    .thenBy { file -> file.name },
            )
            .drop(COMPLETED_REPORT_LIMIT)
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
