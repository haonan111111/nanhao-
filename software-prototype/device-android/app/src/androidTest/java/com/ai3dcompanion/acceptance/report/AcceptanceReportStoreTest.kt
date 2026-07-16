package com.ai3dcompanion.acceptance.report

import android.content.Context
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
        withTestRoot { root ->
            val context = ApplicationProvider.getApplicationContext<Context>()
            val target = AcceptanceReportStore(root).write(report("run-1"))

            assertTrue(target.exists())
            assertTrue(target.canonicalPath.startsWith(root.canonicalPath + File.separator))
            assertTrue(target.canonicalPath.startsWith(context.filesDir.canonicalPath + File.separator))
            assertFalse(File(target.parentFile, "run-1.json.tmp").exists())
            assertEquals("hardware.acceptance.v1", JSONObject(target.readText()).getString("schema_version"))
        }
    }

    @Test
    fun writeRejectsRunIdsThatCouldEscapeReportsDirectory() {
        withTestRoot { root ->
            val store = AcceptanceReportStore(root)

            listOf("", "..", "../escape", "run/1", "run\\1", "run id").forEach { runId ->
                try {
                    store.write(report(runId))
                    fail("Expected invalid run ID to be rejected: $runId")
                } catch (exception: IllegalArgumentException) {
                    assertEquals("report_run_id_invalid", exception.message)
                }
            }
        }
    }

    @Test
    fun writeRetainsNewestFiftyCompletedReportsWithoutDeletingActiveOrTemporaryFiles() {
        withTestRoot { root ->
            val reports = File(root, "reports").apply { mkdirs() }
            val store = AcceptanceReportStore(root)
            val baseTime = 1_700_000_000_000L

            repeat(51) { index ->
                val file = File(reports, "completed-$index.json")
                file.writeText(ReportJsonEncoder.encode(report("completed-$index", endedAt = "2026-07-15T00:01:00Z")))
                assertTrue(file.setLastModified(baseTime + index * 1_000L))
            }
            val active = File(reports, "active-old.json")
            active.writeText(ReportJsonEncoder.encode(report("active-old")))
            assertTrue(active.setLastModified(baseTime - 1_000))
            val temporary = File(reports, "ignored.json.tmp")
            temporary.writeText("temporary")

            store.write(report("active-trigger"))

            val completed = reports.listFiles()
                .orEmpty()
                .filter { it.name.endsWith(".json") }
                .filter { JSONObject(it.readText()).has("ended_at") && !JSONObject(it.readText()).isNull("ended_at") }

            assertEquals(50, completed.size)
            assertFalse(File(reports, "completed-0.json").exists())
            assertTrue(File(reports, "completed-50.json").exists())
            assertTrue(active.exists())
            assertTrue(temporary.exists())
        }
    }

    private fun withTestRoot(block: (File) -> Unit) {
        val context = ApplicationProvider.getApplicationContext<Context>()
        val root = File(context.filesDir, "acceptance-report-store-test")
        root.deleteRecursively()
        try {
            block(root)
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
