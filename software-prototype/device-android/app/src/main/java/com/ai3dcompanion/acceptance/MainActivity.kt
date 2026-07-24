package com.ai3dcompanion.acceptance

import android.Manifest
import android.app.Activity
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.Button
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.NotificationPermissionStatus
import com.ai3dcompanion.acceptance.render.DisplayTestView
import com.ai3dcompanion.acceptance.render.RenderSurfaceHolder

class MainActivity : Activity() {
    private lateinit var renderView: DisplayTestView
    private var decorFitsSystemWindowsDisabled = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.setDecorFitsSystemWindows(false)
        decorFitsSystemWindowsDisabled = true
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        renderView = DisplayTestView(this)
        setContentView(
            renderView,
            ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT,
            ),
        )
        RenderSurfaceHolder.view = renderView
        applyImmersiveMode()
        updateNotificationPermission()
        updateRecordAudioPermission()
        maybeShowConfigEntry()
    }

    override fun onResume() {
        super.onResume()
        renderView.onResume()
        applyImmersiveMode()
    }

    override fun onPause() {
        renderView.onPause()
        super.onPause()
    }

    override fun onDestroy() {
        if (RenderSurfaceHolder.view === renderView) {
            RenderSurfaceHolder.view = null
        }
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) applyImmersiveMode()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray,
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        when (requestCode) {
            NOTIFICATION_PERMISSION_REQUEST -> {
                val granted = grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED
                configStore().recordNotificationPermission(
                    if (granted) NotificationPermissionStatus.GRANTED else NotificationPermissionStatus.DENIED,
                )
            }
            RECORD_AUDIO_PERMISSION_REQUEST -> {
                // Capture-permission outcome is observed at runtime by the audio
                // controller; nothing else needs to be persisted here.
            }
        }
    }

    private fun updateNotificationPermission() {
        val store = configStore()
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            store.recordNotificationPermission(NotificationPermissionStatus.NOT_REQUIRED)
            return
        }
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED) {
            store.recordNotificationPermission(NotificationPermissionStatus.GRANTED)
            return
        }
        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), NOTIFICATION_PERMISSION_REQUEST)
    }

    private fun updateRecordAudioPermission() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) return
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), RECORD_AUDIO_PERMISSION_REQUEST)
    }

    private fun maybeShowConfigEntry() {
        if (configStore().load() != null) return
        val button = Button(this).apply {
            text = getString(R.string.config_entry_button)
            alpha = 0.85f
            setOnClickListener {
                startActivity(Intent(this@MainActivity, ConfigActivity::class.java))
            }
        }
        addContentView(
            button,
            ViewGroup.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT,
            ),
        )
    }

    fun displayTestView(): DisplayTestView = renderView

    fun isDecorFitsSystemWindowsDisabled(): Boolean = decorFitsSystemWindowsDisabled

    private fun applyImmersiveMode() {
        window.insetsController?.run {
            hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
            systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    private fun configStore(): AcceptanceConfigStore {
        val isDebugBuild = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        return AcceptanceConfigStore(this, isDebugBuild)
    }

    private companion object {
        const val NOTIFICATION_PERMISSION_REQUEST = 100
        const val RECORD_AUDIO_PERMISSION_REQUEST = 101
    }
}
