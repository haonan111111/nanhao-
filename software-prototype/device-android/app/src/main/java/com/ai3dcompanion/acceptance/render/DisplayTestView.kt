package com.ai3dcompanion.acceptance.render

import android.content.Context
import android.opengl.GLSurfaceView

class DisplayTestView(context: Context) : GLSurfaceView(context) {
    private val displayRenderer = DisplayTestRenderer()

    init {
        id = DISPLAY_TEST_VIEW_ID
        setEGLContextClientVersion(3)
        setEGLConfigChooser(8, 8, 8, 8, 16, 0)
        preserveEGLContextOnPause = true
        setRenderer(displayRenderer)
        renderMode = RENDERMODE_CONTINUOUSLY
    }

    fun setAvatarState(state: String) = displayRenderer.setAvatarState(state)

    fun frameTimingSnapshot(): FrameTimingSnapshot = displayRenderer.frameTimingSnapshot()

    fun renderEvidence(): String? = displayRenderer.renderEvidence()

    companion object {
        const val DISPLAY_TEST_VIEW_ID = 0x00A13D05
    }
}
