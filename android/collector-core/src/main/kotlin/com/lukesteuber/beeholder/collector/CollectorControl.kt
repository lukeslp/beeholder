package com.lukesteuber.beeholder.collector

import io.github.pablocollantes.releasethebee.service.AppStatus

/** Owned-app port; a request is never evidence that hardware accepted it.
 * Record/Mute return the durable command receipt identifier, when the service is ready. */
interface CollectorControl {
    fun status(): AppStatus.Snapshot
    fun observe(listener: (AppStatus.Snapshot) -> Unit): AutoCloseable
    fun connect()
    /** Explicit local debug experiment; ordinary and network Connect remain unchanged. */
    fun connectMutedInitializationExperiment()
    fun disconnect()
    fun record(): String
    fun mute(): String
    /** Local short-note intent only; actual capture is reported separately by hardware evidence. */
    fun toggleShortNote()
    fun retryDelivery()
}
