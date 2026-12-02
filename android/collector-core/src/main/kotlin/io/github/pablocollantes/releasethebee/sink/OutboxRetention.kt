package io.github.pablocollantes.releasethebee.sink

import org.json.JSONObject

/** Mandatory in production. No ACK/restart cleanup may run ahead of this durable boundary. */
interface OutboxRetention {
    fun start(meta: JSONObject, retainedFromOffset: Long)
    fun frame(id: String, offset: Long, sequence: Long, capturedAtMs: Long, bytes: ByteArray)
    fun finish(id: String, reason: String, discard: Boolean)
    /** Legacy ACKs lack their exact response and cannot become verified host receipts. */
    fun legacyAcknowledgement(id: String, offset: Long, batchSha256: String?, finalized: Boolean)
    fun frozen(batch: DiskOutbox.Batch)
    fun acknowledged(batch: DiskOutbox.Batch, next: Long, finalized: Boolean,
        deleted: Boolean, responseBody: String)
}
