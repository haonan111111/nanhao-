package com.ai3dcompanion.acceptance.network

import com.ai3dcompanion.acceptance.command.DeviceCommand

interface BackendClient {
    fun pending(deviceId: String, limit: Int = 20): List<DeviceCommand>
    fun acknowledge(deviceId: String, commandIds: List<String>): Boolean
    fun postEvent(deviceId: String, type: String, detail: String): Boolean
    fun postCapabilities(deviceId: String, capabilities: List<String>): Boolean
}
