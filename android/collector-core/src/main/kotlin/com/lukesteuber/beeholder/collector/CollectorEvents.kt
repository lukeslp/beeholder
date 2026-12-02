package com.lukesteuber.beeholder.collector

import io.github.pablocollantes.releasethebee.sink.EntryPush
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import java.util.concurrent.CopyOnWriteArrayList

/** Notifications only. Durable recording/receipt state must come from its store. */
sealed interface CollectorEvent {
    data class Started(val session: SessionInfo) : CollectorEvent
    data class Finalized(val session: SessionInfo, val reason: String, val discard: Boolean) : CollectorEvent
    data class EntryChanged(val entry: EntryPush) : CollectorEvent
    data class CommandReceipt(val id: String, val action: String, val state: String, val reason: String?, val generation: Long) : CollectorEvent
    data class InstanceRetired(val linksClosed:Boolean) : CollectorEvent
    data object StorageFailure : CollectorEvent
}
object CollectorEvents {
    private val listeners = CopyOnWriteArrayList<(CollectorEvent) -> Unit>()
    fun observe(listener: (CollectorEvent) -> Unit): AutoCloseable {
        listeners.add(listener)
        return AutoCloseable { listeners.remove(listener) }
    }
    fun publish(event: CollectorEvent) {
        listeners.forEach { listener -> runCatching { listener(event) } }
    }
}
