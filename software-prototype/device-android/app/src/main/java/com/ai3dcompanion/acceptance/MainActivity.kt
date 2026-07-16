package com.ai3dcompanion.acceptance

import android.Manifest
import android.app.Activity
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.os.Build
import android.os.Bundle
import android.view.ViewGroup
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.NotificationPermissionStatus
import com.ai3dcompanion.acceptance.render.DisplayTestView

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
        applyImmersiveMode()
        updateNotificationPermission()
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
        if (requestCode == NOTIFICATION_PERMISSION_REQUEST) {
            val granted = grantResults.firstOrNull() == PackageManager.PERMISSION_GRANTED
            configStore().recordNotificationPermission(
                if (granted) NotificationPermissionStatus.GRANTED else NotificationPermissionStatus.DENIED,
            )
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
    }
}
