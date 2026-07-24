package com.ai3dcompanion.acceptance.render

/**
 * Process-wide holder for the live [DisplayTestView] instance.
 *
 * `MainActivity` publishes its view here in [android.app.Activity.onCreate] and
 * clears it in [android.app.Activity.onDestroy]. The [LocalActionRunner] reads
 * the view while handling `avatar_state` commands.
 *
 * The reference is intentionally nullable: whenever the Activity is not alive
 * (background restrictions, headless autostart), the runner must degrade to
 * `BLOCKED` rather than claiming a render took place. This is the single,
 * minimal channel through which the Service reaches the rendering surface.
 */
object RenderSurfaceHolder {
    @Volatile
    var view: DisplayTestView? = null
}
