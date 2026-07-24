package com.ai3dcompanion.acceptance

import android.app.Activity
import android.content.pm.ApplicationInfo
import android.os.Bundle
import android.widget.Button
import android.widget.EditText
import android.widget.TextView
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore

/**
 * Minimal configuration entry point.
 *
 * Persists the backend base URL, device id and poll interval through the
 * existing [AcceptanceConfigStore.save], which validates and normalizes input.
 * On success the activity finishes so the operator (or BootReceiver) can start
 * the agent; on failure the validation message is surfaced inline.
 */
class ConfigActivity : Activity() {
    private lateinit var baseUrlInput: EditText
    private lateinit var deviceIdInput: EditText
    private lateinit var pollIntervalInput: EditText
    private lateinit var statusText: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_config)

        baseUrlInput = findViewById(R.id.config_base_url)
        deviceIdInput = findViewById(R.id.config_device_id)
        pollIntervalInput = findViewById(R.id.config_poll_interval)
        statusText = findViewById(R.id.config_status)
        findViewById<Button>(R.id.config_save).setOnClickListener { onSaveClick() }

        prefillIfConfigured()
    }

    private fun prefillIfConfigured() {
        val existing = AcceptanceConfigStore(this, isDebug()).load() ?: return
        baseUrlInput.setText(existing.baseUrl)
        deviceIdInput.setText(existing.deviceId)
        pollIntervalInput.setText(existing.pollIntervalMs.toString())
    }

    private fun onSaveClick() {
        val baseUrl = baseUrlInput.text.toString().trim()
        val deviceId = deviceIdInput.text.toString().trim()
        val pollIntervalText = pollIntervalInput.text.toString().trim()
        val pollIntervalMs = pollIntervalText.toLongOrNull()
        if (pollIntervalMs == null) {
            statusText.text = getString(R.string.config_error_poll_interval)
            return
        }

        try {
            AcceptanceConfigStore(this, isDebug()).save(baseUrl, deviceId, pollIntervalMs)
            setResult(RESULT_OK)
            finish()
        } catch (exception: IllegalArgumentException) {
            statusText.text = getString(R.string.config_error_prefix) + (exception.message ?: "invalid")
        }
    }

    private fun isDebug(): Boolean =
        applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
}
