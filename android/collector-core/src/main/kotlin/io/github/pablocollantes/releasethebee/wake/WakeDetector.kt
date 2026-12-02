package io.github.pablocollantes.releasethebee.wake

import android.content.Context

/** Fail-closed shipping adapter. The evaluated wake model failed its quality gate.
 * No model assets, runtime AAR, downloads or detector activation are included. */
class WakeDetector(@Suppress("UNUSED_PARAMETER") context: Context) : AutoCloseable {
    val modelId: String = "unavailable-quality-gate"
    init { throw IllegalStateException("quality_gate") }
    fun accept(@Suppress("UNUSED_PARAMETER") pcm: ShortArray): Pair<Boolean, Boolean> = false to false
    fun reset() = Unit
    override fun close() = Unit
}
