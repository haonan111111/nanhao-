package com.ai3dcompanion.acceptance

import android.Manifest
import android.app.Activity
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.View
import android.view.WindowManager
import com.ai3dcompanion.acceptance.config.AcceptanceConfigStore
import com.ai3dcompanion.acceptance.config.NotificationPermissionStatus

class MainActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(View(this).apply { setBackgroundColor(Color.BLACK) })
        updateNotificationPermission()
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

    private fun configStore(): AcceptanceConfigStore {
        val isDebugBuild = applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        return AcceptanceConfigStore(this, isDebugBuild)
    }

    private companion object {
        const val NOTIFICATION_PERMISSION_REQUEST = 100
    }
}
