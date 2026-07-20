package com.ai3dcompanion.acceptance.connectivity

import com.ai3dcompanion.acceptance.model.CheckStatus

enum class ActiveTransport {
    WIFI,
    ETHERNET,
    CELLULAR,
    VPN,
    BLUETOOTH,
    LOWPAN,
    OTHER,
    NONE,
}

data class CapabilityState<T>(
    val value: T?,
    val status: CheckStatus,
    val code: String,
)

data class ConnectivitySnapshot(
    val capturedAtEpochMs: Long,
    val activeTransport: CapabilityState<ActiveTransport>,
    val validatedInternet: CapabilityState<Boolean>,
    val localBackendReachability: CapabilityState<Boolean>,
    val interruptionStartedAtEpochMs: Long?,
    val networkAvailableAtEpochMs: Long?,
    val backendConnectedAtEpochMs: Long?,
    val reconnectStatus: CheckStatus,
    val reconnectCode: String,
    val bleCapability: CapabilityState<BleCapability>,
    val blePermission: CapabilityState<BlePermissionState>,
    val bleOperation: CapabilityState<BleOperationOutcome>,
)

object ConnectivityClassifier {
    fun localBackendReachability(localBackendReachable: Boolean?): CapabilityState<Boolean> =
        when (localBackendReachable) {
            true -> CapabilityState(true, CheckStatus.PASS, "local_backend_reachable")
            false -> CapabilityState(false, CheckStatus.FAILED, "local_backend_unreachable")
            null -> CapabilityState(null, CheckStatus.NOT_RUN, "local_backend_not_checked")
        }
}
