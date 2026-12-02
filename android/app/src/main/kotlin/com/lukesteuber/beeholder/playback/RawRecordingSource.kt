package com.lukesteuber.beeholder.playback

import com.lukesteuber.beeholder.recordings.RawRecordingPermit
import java.util.concurrent.atomic.AtomicReference

/** Immutable captured RAW+derived identity. Safe on Main and for already-buffered reads. */
internal class RawRecordingSource(private val raw: RawRecordingPermit, private val current: () -> Boolean) {
    fun requireCurrent() {
        raw.requireCurrent()
        if(!current())throw PlaybackUnavailable("Prepared audio was invalidated")
        raw.requireCurrent()
    }
}

/** Invalidating publishes its fence before waiting for a decoder or touching disk. */
internal class RawCacheGeneration {
    internal data class State(val revision: Long, val readable: Boolean)
    private val state=AtomicReference(State(0,true))
    fun capture(raw: RawRecordingPermit): RawRecordingSource {
        val captured=state.get()
        if(!captured.readable)throw PlaybackUnavailable("Audio cache cleanup needs recovery")
        return RawRecordingSource(raw) {state.get()==captured}.also {it.requireCurrent()}
    }
    fun retire(): State = state.updateAndGet {State(it.revision+1,false)}
    fun purged(ticket: State) {state.compareAndSet(ticket,State(ticket.revision,true))}
}
