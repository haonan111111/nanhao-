package com.ai3dcompanion.acceptance.render

import android.opengl.GLES30
import android.opengl.GLSurfaceView
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.FloatBuffer
import java.util.concurrent.atomic.AtomicReference
import javax.microedition.khronos.egl.EGLConfig
import javax.microedition.khronos.opengles.GL10
import kotlin.math.cos
import kotlin.math.sin

internal class DisplayTestRenderer(
    private val frameTimingAggregator: FrameTimingAggregator = FrameTimingAggregator(),
) : GLSurfaceView.Renderer {
    private val avatarState = AtomicReference(STATE_STYLES.getValue("idle"))
    private val persistentEvidence = AtomicReference<String?>(null)
    private val vertices: FloatBuffer = ByteBuffer
        .allocateDirect(SUBJECT_VERTICES.size * Float.SIZE_BYTES)
        .order(ByteOrder.nativeOrder())
        .asFloatBuffer()
        .apply { put(SUBJECT_VERTICES).position(0) }

    private var program = 0
    private var angleUniform = -1
    private var scaleUniform = -1
    private var aspectScaleUniform = -1
    private var offsetUniform = -1
    private var colorUniform = -1
    private var vertexArray = 0
    private var vertexBuffer = 0
    private var width = 1
    private var height = 1
    private var animationEpochNanos = 0L

    override fun onSurfaceCreated(gl: GL10?, config: EGLConfig?) {
        GLES30.glClearColor(0f, 0f, 0f, 1f)
        animationEpochNanos = System.nanoTime()
        program = 0
        vertexArray = 0
        vertexBuffer = 0
        try {
            program = createProgram()
            angleUniform = requiredUniform(program, "uAngle")
            scaleUniform = requiredUniform(program, "uScale")
            aspectScaleUniform = requiredUniform(program, "uAspectScale")
            offsetUniform = requiredUniform(program, "uOffset")
            colorUniform = requiredUniform(program, "uColor")
            createSubjectGeometry()
        } catch (_: ShaderFailure) {
            if (program != 0) GLES30.glDeleteProgram(program)
            program = 0
            persistentEvidence.compareAndSet(null, DISPLAY_SHADER_COMPILE_FAILED)
        }
    }

    override fun onSurfaceChanged(gl: GL10?, width: Int, height: Int) {
        this.width = width.coerceAtLeast(1)
        this.height = height.coerceAtLeast(1)
        GLES30.glViewport(0, 0, width, height)
    }

    override fun onDrawFrame(gl: GL10?) {
        val frameTimeNanos = System.nanoTime()
        frameTimingAggregator.record(frameTimeNanos)

        if (program == 0) {
            GLES30.glClearColor(0.85f, 0f, 0.18f, 1f)
            GLES30.glClear(GLES30.GL_COLOR_BUFFER_BIT)
            return
        }

        GLES30.glClearColor(0f, 0f, 0f, 1f)
        GLES30.glClear(GLES30.GL_COLOR_BUFFER_BIT)
        GLES30.glUseProgram(program)

        val style = avatarState.get()
        val elapsedSeconds = (frameTimeNanos - animationEpochNanos).toDouble() / NANOS_PER_SECOND
        val phase = elapsedSeconds * style.motionSpeed
        val pulse = 1f + style.pulseAmount * sin(phase * 2.0).toFloat()
        val aspectScaleX = if (width > height) height.toFloat() / width.toFloat() else 1f
        val aspectScaleY = if (height > width) width.toFloat() / height.toFloat() else 1f
        val offsetX = style.orbitRadius * cos(phase).toFloat() * aspectScaleX
        val offsetY = style.orbitRadius * sin(phase * 0.73).toFloat() * aspectScaleY

        GLES30.glUniform1f(angleUniform, phase.toFloat())
        GLES30.glUniform1f(scaleUniform, style.baseScale * pulse)
        GLES30.glUniform2f(aspectScaleUniform, aspectScaleX, aspectScaleY)
        GLES30.glUniform2f(offsetUniform, offsetX, offsetY)
        GLES30.glUniform3f(colorUniform, style.red, style.green, style.blue)
        GLES30.glBindVertexArray(vertexArray)
        GLES30.glDrawArrays(GLES30.GL_TRIANGLE_FAN, 0, SUBJECT_VERTEX_COUNT)
        GLES30.glBindVertexArray(0)
    }

    fun setAvatarState(state: String) {
        val style = STATE_STYLES[state] ?: throw IllegalArgumentException(DISPLAY_AVATAR_STATE_INVALID)
        avatarState.set(style)
    }

    fun frameTimingSnapshot(): FrameTimingSnapshot = frameTimingAggregator.snapshot()

    fun renderEvidence(): String? = persistentEvidence.get()

    private fun createSubjectGeometry() {
        val vertexArrays = IntArray(1)
        val vertexBuffers = IntArray(1)
        GLES30.glGenVertexArrays(1, vertexArrays, 0)
        GLES30.glGenBuffers(1, vertexBuffers, 0)
        if (vertexArrays[0] == 0 || vertexBuffers[0] == 0) throw ShaderFailure()
        vertexArray = vertexArrays[0]
        vertexBuffer = vertexBuffers[0]

        GLES30.glBindVertexArray(vertexArray)
        GLES30.glBindBuffer(GLES30.GL_ARRAY_BUFFER, vertexBuffer)
        vertices.position(0)
        GLES30.glBufferData(
            GLES30.GL_ARRAY_BUFFER,
            SUBJECT_VERTICES.size * Float.SIZE_BYTES,
            vertices,
            GLES30.GL_STATIC_DRAW,
        )
        GLES30.glEnableVertexAttribArray(POSITION_ATTRIBUTE)
        GLES30.glVertexAttribPointer(POSITION_ATTRIBUTE, 2, GLES30.GL_FLOAT, false, 0, 0)
        GLES30.glBindBuffer(GLES30.GL_ARRAY_BUFFER, 0)
        GLES30.glBindVertexArray(0)
    }

    private fun createProgram(): Int {
        val vertexShader = compileShader(GLES30.GL_VERTEX_SHADER, VERTEX_SHADER_SOURCE)
        val fragmentShader = try {
            compileShader(GLES30.GL_FRAGMENT_SHADER, FRAGMENT_SHADER_SOURCE)
        } catch (failure: ShaderFailure) {
            GLES30.glDeleteShader(vertexShader)
            throw failure
        }
        val linkedProgram = GLES30.glCreateProgram()
        if (linkedProgram == 0) {
            GLES30.glDeleteShader(vertexShader)
            GLES30.glDeleteShader(fragmentShader)
            throw ShaderFailure()
        }
        return try {
            GLES30.glAttachShader(linkedProgram, vertexShader)
            GLES30.glAttachShader(linkedProgram, fragmentShader)
            GLES30.glLinkProgram(linkedProgram)
            val linkStatus = IntArray(1)
            GLES30.glGetProgramiv(linkedProgram, GLES30.GL_LINK_STATUS, linkStatus, 0)
            if (linkStatus[0] != GLES30.GL_TRUE) {
                GLES30.glDeleteProgram(linkedProgram)
                throw ShaderFailure()
            }
            linkedProgram
        } finally {
            GLES30.glDeleteShader(vertexShader)
            GLES30.glDeleteShader(fragmentShader)
        }
    }

    private fun compileShader(type: Int, source: String): Int {
        val shader = GLES30.glCreateShader(type)
        if (shader == 0) throw ShaderFailure()
        GLES30.glShaderSource(shader, source)
        GLES30.glCompileShader(shader)
        val compileStatus = IntArray(1)
        GLES30.glGetShaderiv(shader, GLES30.GL_COMPILE_STATUS, compileStatus, 0)
        if (compileStatus[0] != GLES30.GL_TRUE) {
            GLES30.glDeleteShader(shader)
            throw ShaderFailure()
        }
        return shader
    }

    private fun requiredUniform(program: Int, name: String): Int {
        val location = GLES30.glGetUniformLocation(program, name)
        if (location < 0) throw ShaderFailure()
        return location
    }

    private data class AvatarVisualStyle(
        val red: Float,
        val green: Float,
        val blue: Float,
        val motionSpeed: Double,
        val pulseAmount: Float,
        val orbitRadius: Float,
        val baseScale: Float,
    )

    private class ShaderFailure : RuntimeException()

    companion object {
        const val DISPLAY_SHADER_COMPILE_FAILED = "display_shader_compile_failed"
        const val DISPLAY_AVATAR_STATE_INVALID = "display_avatar_state_invalid"

        private const val POSITION_ATTRIBUTE = 0
        private const val SUBJECT_VERTEX_COUNT = 8
        private const val NANOS_PER_SECOND = 1_000_000_000.0
        private val SUBJECT_VERTICES = floatArrayOf(
            0f, 0f,
            0.72f, 0f,
            0.36f, 0.62f,
            -0.36f, 0.62f,
            -0.72f, 0f,
            -0.36f, -0.62f,
            0.36f, -0.62f,
            0.72f, 0f,
        )
        private val STATE_STYLES = mapOf(
            "idle" to AvatarVisualStyle(0.10f, 0.85f, 1.00f, 0.65, 0.06f, 0.05f, 0.58f),
            "listening" to AvatarVisualStyle(0.20f, 1.00f, 0.35f, 1.15, 0.12f, 0.08f, 0.56f),
            "thinking" to AvatarVisualStyle(1.00f, 0.82f, 0.12f, 1.85, 0.05f, 0.14f, 0.52f),
            "speaking" to AvatarVisualStyle(1.00f, 0.25f, 0.72f, 2.60, 0.18f, 0.10f, 0.57f),
            "sleeping" to AvatarVisualStyle(0.32f, 0.48f, 1.00f, 0.22, 0.03f, 0.03f, 0.48f),
            "offline" to AvatarVisualStyle(0.72f, 0.72f, 0.72f, 0.12, 0.02f, 0.02f, 0.44f),
            "error" to AvatarVisualStyle(1.00f, 0.08f, 0.04f, 4.20, 0.22f, 0.18f, 0.60f),
        )
        private const val VERTEX_SHADER_SOURCE = "#version 300 es\n" +
            "layout(location = 0) in vec2 aPosition;\n" +
            "uniform float uAngle;\n" +
            "uniform float uScale;\n" +
            "uniform vec2 uAspectScale;\n" +
            "uniform vec2 uOffset;\n" +
            "void main() {\n" +
            "  float cosine = cos(uAngle);\n" +
            "  float sine = sin(uAngle);\n" +
            "  mat2 rotation = mat2(cosine, -sine, sine, cosine);\n" +
            "  vec2 position = rotation * aPosition * uScale;\n" +
            "  gl_Position = vec4(position * uAspectScale + uOffset, 0.0, 1.0);\n" +
            "}\n"
        private const val FRAGMENT_SHADER_SOURCE = "#version 300 es\n" +
            "precision mediump float;\n" +
            "uniform vec3 uColor;\n" +
            "out vec4 fragmentColor;\n" +
            "void main() {\n" +
            "  fragmentColor = vec4(uColor, 1.0);\n" +
            "}\n"
    }
}
