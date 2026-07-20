package com.ai3dcompanion.acceptance.connectivity

import android.Manifest
import android.bluetooth.BluetoothManager
import android.content.Context
import android.os.Build
import android.os.SystemClock
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class ConnectivityCheckerTest {
    @Before
    fun grantRequiredBlePermissions() {
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val permissions = if (Build.VERSION.SDK_INT >= 31) {
            listOf(
                Manifest.permission.BLUETOOTH_SCAN,
                Manifest.permission.BLUETOOTH_CONNECT,
            )
        } else {
            listOf(Manifest.permission.ACCESS_FINE_LOCATION)
        }
        permissions.forEach { permission ->
            instrumentation.uiAutomation.grantRuntimePermission(
                instrumentation.targetContext.packageName,
                permission,
            )
        }
    }

    @Test
    fun api31AvdCannotPhysicallyPassEvenWithOperatorConfirmation() {
        assumeTrue(Build.VERSION.SDK_INT >= 31)
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue(AndroidRuntimeEnvironmentDetector.isEmulatorLike())

        val snapshot = ConnectivityChecker(context).check(
            localBackendReachable = null,
            physicalSampleConfirmed = true,
        )

        assertEquals(CheckStatus.NOT_RUN, snapshot.bleOperation.status)
        assertEquals("physical_verification_required", snapshot.bleOperation.code)
    }

    @Test
    fun api31SnapshotReportsActualPermissionAndAdapterStateWithoutPhysicalPass() {
        assumeTrue(Build.VERSION.SDK_INT >= 31)
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val bluetoothManager = context.getSystemService(BluetoothManager::class.java)
        val expectedCapability = when {
            bluetoothManager.adapter == null -> BleCapability.ADAPTER_ABSENT
            !bluetoothManager.adapter.isEnabled -> BleCapability.ADAPTER_DISABLED
            bluetoothManager.adapter.bluetoothLeScanner == null -> BleCapability.OPERATION_UNSUPPORTED
            else -> BleCapability.AVAILABLE
        }

        val startedAt = SystemClock.elapsedRealtime()
        val snapshot = ConnectivityChecker(context).check(localBackendReachable = null)
        val elapsedMs = SystemClock.elapsedRealtime() - startedAt

        assertEquals(BlePermissionState.GRANTED, snapshot.blePermission.value)
        assertEquals(CheckStatus.PASS, snapshot.blePermission.status)
        assertEquals(expectedCapability, snapshot.bleCapability.value)
        assertTrue("BLE absence should not wait for the operation timeout", elapsedMs < 1_000L)
        assertFalse("an emulator-like default must not physically pass", snapshot.bleOperation.status == CheckStatus.PASS)
        assertNull(snapshot.localBackendReachability.value)
        assertEquals(CheckStatus.NOT_RUN, snapshot.localBackendReachability.status)
        assertEquals(CheckStatus.NOT_RUN, snapshot.reconnectStatus)
        assertNull(snapshot.interruptionStartedAtEpochMs)
        assertNull(snapshot.networkAvailableAtEpochMs)
        assertNull(snapshot.backendConnectedAtEpochMs)
    }

    @Test
    fun snapshotRetainsOnlyApprovedConnectivityFields() {
        val expectedFields = setOf(
            "capturedAtEpochMs",
            "activeTransport",
            "validatedInternet",
            "localBackendReachability",
            "interruptionStartedAtEpochMs",
            "networkAvailableAtEpochMs",
            "backendConnectedAtEpochMs",
            "reconnectStatus",
            "reconnectCode",
            "bleCapability",
            "blePermission",
            "bleOperation",
        )

        assertEquals(
            expectedFields,
            ConnectivitySnapshot::class.java.declaredFields.mapTo(mutableSetOf()) { it.name },
        )
    }

    @Test
    fun boundedOperationStopsAtTheInstrumentationBoundary() {
        var stopCount = 0
        val operation = object : BleOperation {
            override fun start(callback: BleOperationCallback) = Unit

            override fun stop() {
                stopCount += 1
            }
        }

        val outcome = BoundedBleOperationRunner().run(operation)

        assertEquals(BleOperationOutcome.STARTED_AND_STOPPED, outcome)
        assertEquals(1, stopCount)
    }
}
