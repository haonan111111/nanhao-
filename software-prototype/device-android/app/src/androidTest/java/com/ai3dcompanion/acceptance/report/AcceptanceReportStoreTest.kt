package com.ai3dcompanion.acceptance.report

import android.content.Context
import android.content.ContextWrapper
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.ai3dcompanion.acceptance.model.AcceptanceReport
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File

@RunWith(AndroidJUnit4::class)
class AcceptanceReportStoreTest {
    @Test
    fun writeStoresReportAtomicallyBelowAppPrivateFilesDirectory() {
        withTestContext { context, root ->
            val target = AcceptanceReportStore(context).write(report("run-1"))

            assertTrue(target.exists())
            assertTrue(target.canonicalPath.startsWith(root.canonicalPath + File.separator))
            assertFalse(File(target.parentFile, "run-1.json.tmp").exists())
            assertEquals("hardware.acceptance.v1", JSONObject(target.readText()).getString("schema_version"))
        }
    }

    @Test
    fun writeRejectsRunIdsThatCouldEscapeReportsDirectory() {
        withTestContext { context, _ ->
            val store = AcceptanceReportStore(context)

            listOf("", "..", "../escape", "run/1", "run\\1", "run id").forEach { runId ->
                try {
                    store.write(report(runId))
                    fail("Expected invalid run ID to be rejected: " + runId)
                } catch (exception: IllegalArgumentException) {
                    assertEquals("report_run_id_invalid", exception.message)
                }
            }
        }
    }

    @Test
    fun writeCleansTemporaryFileWhenRenameFails() {
        withTestContext { context, root ->
            val reports = File(root, "reports").apply { mkdirs() }
            val targetDirectory = File(reports, "rename-failure.json").apply { mkdir() }

            try {
                AcceptanceReportStore(context).write(report("rename-failure"))
                fail("Expected rename failure")
            } catch (exception: IllegalStateException) {
                assertEquals("report_atomic_rename_failed", exception.message)
            }

            assertTrue(targetDirectory.isDirectory)
            assertFalse(File(reports, "rename-failure.json.tmp").exists())
        }
    }

    @Test
    fun retentionKeepsNewestCompletedReportsAndPreservesActiveTemporaryAndMalformedFiles() {
        withTestContext { context, root ->
            val reports = File(root, "reports").apply { mkdirs() }
            val baseTime = 1_700_000_000_000L

            repeat(51) { index ->
                val file = File(reports, "completed-" + index + ".json")
                file.writeText(ReportJsonEncoder.encode(report("completed-" + index, endedAt = "2026-07-15T00:01:00Z")))
                assertTrue(file.setLastModified(baseTime + index * 1_000L))
            }
            val active = File(reports, "active-old.json")
            active.writeText(ReportJsonEncoder.encode(report("active-old")))
            assertTrue(active.setLastModified(baseTime - 1_000))
            val temporary = File(reports, "ignored.json.tmp")
            temporary.writeText("temporary")
            val malformed = File(reports, "malformed.json")
            malformed.writeText("{not-json")

            AcceptanceReportStore(context).write(report("active-trigger"))

            assertEquals(50, completedFiles(reports).size)
            assertFalse(File(reports, "completed-0.json").exists())
            assertTrue(File(reports, "completed-50.json").exists())
            assertTrue(active.exists())
            assertTrue(temporary.exists())
            assertTrue(malformed.exists())
        }
    }

    @Test
    fun retentionUsesFilenameTieBreakForEqualTimestamps() {
        withTestContext { context, root ->
            val reports = File(root, "reports").apply { mkdirs() }
            val timestamp = 1_700_000_000_000L

            repeat(51) { index ->
                val runId = "same-" + index.toString().padStart(2, '0')
                val file = File(reports, runId + ".json")
                file.writeText(ReportJsonEncoder.encode(report(runId, endedAt = "2026-07-15T00:01:00Z")))
                assertTrue(file.setLastModified(timestamp))
            }

            AcceptanceReportStore(context).write(report("active-trigger"))

            assertEquals(50, completedFiles(reports).size)
            assertTrue(File(reports, "same-00.json").exists())
            assertFalse(File(reports, "same-50.json").exists())
        }
    }

    @Test
    fun retentionProtectsCurrentCompletedTargetWhenOlderThanFutureReports() {
        withTestContext { context, root ->
            val reports = File(root, "reports").apply { mkdirs() }
            val futureTime = System.currentTimeMillis() + 1_000_000L

            repeat(50) { index ->
                val runId = "future-" + index
                val file = File(reports, runId + ".json")
                file.writeText(ReportJsonEncoder.encode(report(runId, endedAt = "2026-07-15T00:01:00Z")))
                assertTrue(file.setLastModified(futureTime + index * 1_000L))
            }

            val currentTarget = AcceptanceReportStore(context).write(
                report("current-target", endedAt = "2026-07-15T00:01:00Z"),
            )

            assertTrue(currentTarget.exists())
            assertEquals(50, completedFiles(reports).size)
            assertFalse(File(reports, "future-0.json").exists())
        }
    }

    private fun completedFiles(reports: File): List<File> = reports.listFiles()
        .orEmpty()
        .filter { it.name.endsWith(".json") }
        .filter { file ->
            try {
                val json = JSONObject(file.readText())
                json.has("ended_at") && !json.isNull("ended_at")
            } catch (_: Exception) {
                false
            }
        }

    private fun withTestContext(block: (Context, File) -> Unit) {
        val applicationContext = ApplicationProvider.getApplicationContext<Context>()
        val root = File(applicationContext.filesDir, "acceptance-report-store-test")
        root.deleteRecursively()
        val isolatedContext = object : ContextWrapper(applicationContext) {
            override fun getFilesDir(): File = root
        }
        try {
            block(isolatedContext, root)
        } finally {
            root.deleteRecursively()
        }
    }

    private fun report(runId: String, endedAt: String? = null): AcceptanceReport = AcceptanceReport(
        runId = runId,
        deviceId = "device-1",
        supplier = "vendor",
        sampleId = "sample-1",
        boardModel = "RK3588",
        firmwareVersion = "fw-1",
        appVersion = "0.1.0",
        androidBuild = "31",
        startedAt = "2026-07-15T00:00:00Z",
        endedAt = endedAt,
        checks = emptyList(),
        metrics = emptyMap(),
        overallStatus = CheckStatus.NOT_RUN,
    )
}
