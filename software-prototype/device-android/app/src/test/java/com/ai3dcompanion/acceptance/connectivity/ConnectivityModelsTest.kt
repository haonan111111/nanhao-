package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

class ConnectivityModelsTest {
    @Test
    fun snapshotTypeContainsNoNetworkOrNearbyDeviceIdentifierFields() {
        val forbiddenFragments = listOf(
            "ssid",
            "bssid",
            "deviceName",
            "deviceAddress",
            "scanResult",
            "advertisingPayload",
        ).map(String::lowercase)
        val fieldNames = ConnectivitySnapshot::class.java.declaredFields
            .map { it.name.lowercase() }

        forbiddenFragments.forEach { forbidden ->
            assertFalse("forbidden field fragment: $forbidden", fieldNames.any { forbidden in it })
        }
    }

    @Test
    fun localBackendReachabilityUsesOnlyExplicitNullableInput() {
        val notCheckedDespiteInternet = ConnectivityClassifier.localBackendReachability(
            localBackendReachable = null,
        )
        val reachable = ConnectivityClassifier.localBackendReachability(true)
        val unreachable = ConnectivityClassifier.localBackendReachability(false)

        assertNull(notCheckedDespiteInternet.value)
        assertEquals(CheckStatus.NOT_RUN, notCheckedDespiteInternet.status)
        assertEquals("local_backend_not_checked", notCheckedDespiteInternet.code)
        assertEquals(CapabilityState(true, CheckStatus.PASS, "local_backend_reachable"), reachable)
        assertEquals(
            CapabilityState(false, CheckStatus.FAILED, "local_backend_unreachable"),
            unreachable,
        )
    }
}
