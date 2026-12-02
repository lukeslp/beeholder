package com.lukesteuber.beeholder.collector

import com.lukesteuber.beeholder.recordings.*
import io.github.pablocollantes.releasethebee.sink.DiskOutbox
import io.github.pablocollantes.releasethebee.sink.OutboxRetention
import org.json.JSONObject
import java.io.IOException

/** The outbox cannot advance/retire ahead of authenticated phone source and its exact receipt. */
class RetainedOutboxArchive(private val store:EncryptedRecordingStore):OutboxRetention {
    private inline fun <T> durable(operation:()->T):T = try {operation()} catch(error:Exception) {
        throw IOException("Retained recording storage needs recovery; pending delivery preserved",error)
    }
    override fun start(meta:JSONObject,retainedFromOffset:Long)=durable {
        val id=meta.getString("id")
        val old=store.listRecordings(includeDeleted=true).firstOrNull {it.recordingId==id}
        check(old?.deleted!=true) {"Deleted audio cannot be restored by queue replay"}
        if(old!=null)check(store.verifyRecording(id).issues.isEmpty()) {"Previous saved source needs verification or recovery"}
        val proposed=RecordingStart(id,meta.getString("device"),meta.getLong("started_at"),
            meta.getString("kind"),meta.optional("trigger"),meta.optional("parent"),retainedFromOffset=old?.start?.retainedFromOffset ?: retainedFromOffset)
        store.beginSession(proposed)
    }
    override fun frame(id:String,offset:Long,sequence:Long,capturedAtMs:Long,bytes:ByteArray)=durable {
        store.retainFrame(id,offset,sequence,capturedAtMs,bytes)
    }
    override fun finish(id:String,reason:String,discard:Boolean)=durable {
        val row=store.listRecordings(includeDeleted=true).firstOrNull {it.recordingId==id} ?: return@durable
        if(discard)store.deleteRecording(id,row.generation)
        else if(!row.deleted)store.finishSession(id,reason,interrupted=reason in setOf("collector_restarted","link_lost","storage_unavailable","collector_stopped"))
        Unit
    }
    override fun legacyAcknowledgement(id:String,offset:Long,batchSha256:String?,finalized:Boolean)=durable {
        val row=store.metadata(id)
        store.requireRetainedRange(id,requireNotNull(row.start).retainedFromOffset,row.retainedEndOffset)
        if(store.receipts(id).isEmpty()) {
            store.importLegacyDeliveryBaseline(id,offset,batchSha256,finalized)
        } else {
            // New code commits the exact receipt before ack.enc. A restart may
            // verify it, never replace it with weaker historical evidence.
            check((row.acknowledgedOffset ?: -1)>=offset) {"ACK cursor has no retained delivery evidence"}
            if(finalized)check(row.allSavedAudioReceived) {"Final ACK lacks its exact final receipt"}
        }
        Unit
    }
    override fun frozen(batch:DiskOutbox.Batch)=durable {
        if(!batch.discard)store.registerFrozenBatch(binding(batch))
    }
    override fun acknowledged(batch:DiskOutbox.Batch,next:Long,finalized:Boolean,deleted:Boolean,responseBody:String)=durable {
        require(responseBody.toByteArray().size<=16384)
        val ack=JSONObject(responseBody)
        require(ack.getLong("next_offset")==next && ack.optBoolean("finalized",false)==finalized && ack.optBoolean("deleted",false)==deleted)
        if(batch.discard) {
            require(deleted)
            // Persisted explicit owner-discard already removed its playback reference.
            finish(batch.id,"owner_deleted",true)
        } else {
            val bound=binding(batch)
            val permit=store.commitMatchedReceipt(bound,MatchedHostReceipt(batch.id,batch.digest,next,finalized,
                System.currentTimeMillis(),responseBody,if(deleted)HostDisposition.DELETED else HostDisposition.RECEIVED,
                ack.optional("receipt_id")))
            check(permit.recordingId==batch.id && permit.batchSha256==batch.digest)
        }
    }
    private fun binding(batch:DiskOutbox.Batch)=FrozenRecordingBatch(batch.id,batch.id,batch.digest,batch.body.getLong("offset"),batch.endOffset,batch.final)
    private fun JSONObject.optional(key:String)=if(!has(key) || isNull(key))null else getString(key)
}
