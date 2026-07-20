package com.ai3dcompanion.acceptance.connectivity

import android.Manifest
import android.annotation.SuppressLint
import android.app.ActivityManager
import android.bluetooth.BluetoothManager
import android.bluetooth.le.BluetoothLeScanner
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import com.ai3dcompanion.acceptance.model.CheckStatus
import java.util.Locale
import java.util.concurrent.atomic.AtomicReference

class ConnectivityChecker(
    context: Context,
    private val runtimeEnvironmentDetector: RuntimeEnvironmentDetector =
        AndroidRuntimeEnvironmentDetector,
) {
    private val applicationContext = context.applicationContext

    fun check(
        localBackendReachable: Boolean?,
        reconnectAssessment: ReconnectAssessment? = null,
        physicalSampleConfirmed: Boolean = false,
        capturedAtEpochMs: Long = System.currentTimeMillis(),
    ): ConnectivitySnapshot {
        val transport = readActiveTransport()
        val validatedInternet = readValidatedInternet()
        val localBackend = ConnectivityClassifier.localBackendReachability(localBackendReachable)
        val reconnect = reconnectAssessment ?: notStartedReconnectAssessment()
        val permission = readBlePermission()
        val availability = readBleAvailability()
        val operationOutcome = if (
            permission.value == BlePermissionState.GRANTED &&
            availability.capability.value == BleCapability.AVAILABLE &&
            availability.scanner != null
        ) {
            BoundedBleOperationRunner().run(AndroidBleScanOperation(availability.scanner))
        } else {
            BleOperationOutcome.NOT_ATTEMPTED
        }
        val operationAssessment = BleCheckPolicy.assess(
            capability = availability.capability.value ?: BleCapability.CHECK_FAILED,
            permission = permission.value ?: BlePermissionState.CHECK_FAILED,
            operation = operationOutcome,
            physicalSampleConfirmed = physicalSampleConfirmed,
            runtimeEmulatorLike = try {
                runtimeEnvironmentDetector.isEmulatorLike()
            } catch (_: Exception) {
                true
            },
        )

        return ConnectivitySnapshot(
            capturedAtEpochMs = capturedAtEpochMs,
            activeTransport = transport,
            validatedInternet = validatedInternet,
            localBackendReachability = localBackend,
            interruptionStartedAtEpochMs = reconnect.interruptionStartedAtEpochMs,
            networkAvailableAtEpochMs = reconnect.networkAvailableAtEpochMs,
            backendConnectedAtEpochMs = reconnect.backendConnectedAtEpochMs,
            reconnectStatus = reconnect.status,
            reconnectCode = reconnect.code,
            bleCapability = availability.capability,
            blePermission = permission,
            bleOperation = CapabilityState(
                value = operationOutcome,
                status = operationAssessment.status,
                code = operationAssessment.code,
            ),
        )
    }

    private fun readActiveTransport(): CapabilityState<ActiveTransport> {
        return try {
            val connectivityManager = applicationContext.getSystemService(ConnectivityManager::class.java)
            val network = connectivityManager.activeNetwork
                ?: return CapabilityState(
                    ActiveTransport.NONE,
                    CheckStatus.FAILED,
                    "active_transport_absent",
                )
            val capabilities = connectivityManager.getNetworkCapabilities(network)
                ?: return CapabilityState(null, CheckStatus.NOT_RUN, "active_transport_unavailable")
            CapabilityState(
                value = capabilities.toActiveTransport(),
                status = CheckStatus.PASS,
                code = "active_transport_observed",
            )
        } catch (_: Exception) {
            CapabilityState(null, CheckStatus.NOT_RUN, "active_transport_check_failed")
        }
    }

    private fun readValidatedInternet(): CapabilityState<Boolean> = try {
        val connectivityManager = applicationContext.getSystemService(ConnectivityManager::class.java)
        val network = connectivityManager.activeNetwork
        val validated = network != null && connectivityManager.getNetworkCapabilities(network)
            ?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
        CapabilityState(
            value = validated,
            status = if (validated) CheckStatus.PASS else CheckStatus.FAILED,
            code = if (validated) "validated_internet_available" else "validated_internet_absent",
        )
    } catch (_: Exception) {
        CapabilityState(null, CheckStatus.NOT_RUN, "validated_internet_check_failed")
    }

    private fun readBlePermission(): CapabilityState<BlePermissionState> = try {
        val missingPermission = BlePermissionPolicy.requiredPermissionsFor(Build.VERSION.SDK_INT)
            .any { permissionKind ->
                applicationContext.checkSelfPermission(permissionKind.androidPermission()) !=
                    PackageManager.PERMISSION_GRANTED
            }
        if (missingPermission) {
            CapabilityState(
                BlePermissionState.MISSING_REQUIRED,
                CheckStatus.BLOCKED,
                "ble_permission_missing",
            )
        } else {
            CapabilityState(
                BlePermissionState.GRANTED,
                CheckStatus.PASS,
                "ble_permission_granted",
            )
        }
    } catch (_: Exception) {
        CapabilityState(
            BlePermissionState.CHECK_FAILED,
            CheckStatus.BLOCKED,
            "ble_permission_check_failed",
        )
    }

    @SuppressLint("MissingPermission")
    private fun readBleAvailability(): BleAvailability {
        return try {
            val bluetoothManager = applicationContext.getSystemService(BluetoothManager::class.java)
            val adapter = bluetoothManager.adapter
                ?: return BleAvailability(
                    CapabilityState(
                        BleCapability.ADAPTER_ABSENT,
                        CheckStatus.NOT_RUN,
                        "ble_adapter_absent",
                    ),
                )
            if (!adapter.isEnabled) {
                return BleAvailability(
                    CapabilityState(
                        BleCapability.ADAPTER_DISABLED,
                        CheckStatus.NOT_RUN,
                        "ble_adapter_disabled",
                    ),
                )
            }
            val scanner = adapter.bluetoothLeScanner
                ?: return BleAvailability(
                    CapabilityState(
                        BleCapability.OPERATION_UNSUPPORTED,
                        CheckStatus.NOT_RUN,
                        "ble_operation_unsupported",
                    ),
                )
            BleAvailability(
                capability = CapabilityState(
                    BleCapability.AVAILABLE,
                    CheckStatus.PASS,
                    "ble_operation_available",
                ),
                scanner = scanner,
            )
        } catch (_: Exception) {
            BleAvailability(
                CapabilityState(
                    BleCapability.CHECK_FAILED,
                    CheckStatus.NOT_RUN,
                    "ble_capability_check_failed",
                ),
            )
        }
    }

    private fun NetworkCapabilities.toActiveTransport(): ActiveTransport = when {
        hasTransport(NetworkCapabilities.TRANSPORT_VPN) -> ActiveTransport.VPN
        hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> ActiveTransport.WIFI
        hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> ActiveTransport.ETHERNET
        hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR) -> ActiveTransport.CELLULAR
        hasTransport(NetworkCapabilities.TRANSPORT_BLUETOOTH) -> ActiveTransport.BLUETOOTH
        hasTransport(NetworkCapabilities.TRANSPORT_LOWPAN) -> ActiveTransport.LOWPAN
        else -> ActiveTransport.OTHER
    }

    @SuppressLint("InlinedApi")
    private fun BlePermissionKind.androidPermission(): String = when (this) {
        BlePermissionKind.LEGACY_LOCATION -> Manifest.permission.ACCESS_FINE_LOCATION
        BlePermissionKind.SCAN -> Manifest.permission.BLUETOOTH_SCAN
        BlePermissionKind.ADVERTISE -> Manifest.permission.BLUETOOTH_ADVERTISE
        BlePermissionKind.CONNECT -> Manifest.permission.BLUETOOTH_CONNECT
    }

    private fun notStartedReconnectAssessment(): ReconnectAssessment = ReconnectAssessment(
        status = CheckStatus.NOT_RUN,
        code = "intentional_interruption_not_started",
        interruptionStartedAtEpochMs = null,
        networkAvailableAtEpochMs = null,
        backendConnectedAtEpochMs = null,
        reconnectDurationMs = null,
    )

    private data class BleAvailability(
        val capability: CapabilityState<BleCapability>,
        val scanner: BluetoothLeScanner? = null,
    )

    private class AndroidBleScanOperation(
        private val scanner: BluetoothLeScanner,
    ) : BleOperation {
        private val scanCallback = AtomicReference<ScanCallback?>(null)

        @SuppressLint("MissingPermission")
        override fun start(callback: BleOperationCallback) {
            val androidCallback = object : ScanCallback() {
                override fun onScanResult(callbackType: Int, result: ScanResult) {
                    // Discovery data is deliberately discarded at the callback boundary.
                }

                override fun onBatchScanResults(results: MutableList<ScanResult>) {
                    // Discovery data is deliberately discarded at the callback boundary.
                }

                override fun onScanFailed(errorCode: Int) {
                    callback.failed()
                }
            }
            if (!scanCallback.compareAndSet(null, androidCallback)) {
                callback.failed()
                return
            }
            scanner.startScan(androidCallback)
        }

        @SuppressLint("MissingPermission")
        override fun stop() {
            scanCallback.getAndSet(null)?.let(scanner::stopScan)
        }
    }
}

fun interface RuntimeEnvironmentDetector {
    fun isEmulatorLike(): Boolean
}

object AndroidRuntimeEnvironmentDetector : RuntimeEnvironmentDetector {
    override fun isEmulatorLike(): Boolean {
        val fingerprint = Build.FINGERPRINT.lowercase(Locale.ROOT)
        val model = Build.MODEL.lowercase(Locale.ROOT)
        val manufacturer = Build.MANUFACTURER.lowercase(Locale.ROOT)
        val hardware = Build.HARDWARE.lowercase(Locale.ROOT)
        val product = Build.PRODUCT.lowercase(Locale.ROOT)
        return ActivityManager.isRunningInUserTestHarness() ||
            fingerprint.startsWith("generic") ||
            fingerprint.contains("emulator") ||
            model.contains("sdk_gphone") ||
            model.contains("emulator") ||
            model.startsWith("android sdk built for") ||
            manufacturer == "genymotion" ||
            hardware == "goldfish" ||
            hardware == "ranchu" ||
            product.contains("sdk_gphone") ||
            product.contains("emulator")
    }
}
