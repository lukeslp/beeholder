package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.json.JSONObject
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import javax.crypto.SecretKey

/** Immutable source binding for review-derived data, never a capture or delivery identity. */
data class ReviewSource(val binding:AuthorityBinding,val recordingId:String,val revision:String,val sourceRevision:String) {
    init {
        require(binding.kind==NativeAuthorityProfile.REVIEWER.kind)
        require(recordingId.matches(Regex("[A-Za-z0-9_-]{1,64}")) && validHash(revision))
        require(validHash(sourceRevision))
    }
}
enum class ReviewOperation { CORRECTION, TASK, EPISODES, CONTEXT, WATCH }
enum class ReviewOutcome { SENT, CONFIRMED, REJECTED, UNCERTAIN }
data class ReviewDraft(val id:String,val source:ReviewSource,val operation:ReviewOperation,val document:String,val updatedAtMs:Long) {
    override fun toString()="Native review draft (content redacted)"
}
data class ReviewOutcomeReceipt(val requestId:String,val source:ReviewSource,val operation:ReviewOperation,
    val payloadSha256:String,val outcome:ReviewOutcome,val updatedAtMs:Long,val responseDocument:String?=null) {
    override fun toString()="Native review outcome: $outcome (content redacted)"
}
class ReviewRequestAlreadyAttempted(val receipt:ReviewOutcomeReceipt):java.io.IOException("This review request was already attempted; check its saved outcome before another action")

/** IO-only atomic encrypted drafts and outcome receipts. No credentials or plaintext temp files.
 * The authority and source revision are part of every record and its filename identity. */
class ReviewLocalStore(root:File,key:SecretKey,private val authority:NativeAuthorityStore,
    private val clock:()->Long={System.currentTimeMillis()},syncDirectory:((File)->Unit)?=null) {
    private val disk=if(syncDirectory==null)NativeHostDisk(root,key) else NativeHostDisk(root,key,syncDirectory)
    private val lock=Any()
    init {require(authority.profile==NativeAuthorityProfile.REVIEWER)}
    private fun current()=authority.snapshot()?.also {require(it.binding.kind==NativeAuthorityProfile.REVIEWER.kind)}
        ?: throw NativeReadUnavailable("Native reviewer enrollment required")
    private fun validUuid(value:String) {require(UUID.fromString(value).toString()==value)}
    private fun digest(value:String)=MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString(""){"%02x".format(it)}
    private fun source(value:ReviewSource)=JSONObject().put("local_epoch",value.binding.localEpoch).put("id",value.binding.readerId)
        .put("epoch",value.binding.readerEpoch).put("origin",value.binding.origin).put("kind",value.binding.kind)
        .put("recording_id",value.recordingId).put("revision",value.revision).put("source_revision",value.sourceRevision)
    private fun decodeSource(value:JSONObject)=ReviewSource(AuthorityBinding(value.integer("local_epoch"),value.text("id",36),value.text("epoch",36),value.text("origin",2048),value.text("kind",64)),
        value.text("recording_id",64),value.text("revision",64),value.text("source_revision",64))
    private fun file(type:String,id:String)=File(disk.root,"$type-$id.enc")
    private fun read(file:File,type:String)=NativeHostJson.parse(disk.read(file,"review/$type/${file.name}",MAX_RECORD_BYTES).toString(Charsets.UTF_8)).also {require(it.integer("version")==1L)}
    private fun write(file:File,type:String,value:JSONObject) {
        val bytes=value.toString().toByteArray();require(bytes.size<=MAX_RECORD_BYTES)
        val existing=disk.root.listFiles().orEmpty().also {require(it.size<=MAX_RECORDS)}
        require(file.exists() || existing.size<MAX_RECORDS) {"Review draft/receipt capacity reached"}
        require(existing.sumOf {it.length()}-file.length()+bytes.size+28<=MAX_TOTAL_BYTES) {"Review draft/receipt capacity reached"}
        disk.write(file,"review/$type/${file.name}",bytes,MAX_RECORD_BYTES)
    }
    private fun document(value:String):String {
        require(value.toByteArray().size<=MAX_DOCUMENT_BYTES)
        return NativeHostJson.parse(value).toString()
    }
    fun saveDraft(draft:ReviewDraft)=synchronized(lock) {
        validUuid(draft.id);authority.requireCurrent(draft.source.binding)
        val body=document(draft.document)
        val value=JSONObject().put("version",1).put("id",draft.id).put("source",source(draft.source)).put("operation",draft.operation.name)
            .put("document",body).put("updated_at_ms",clock())
        write(file("draft",draft.id),"draft",value);authority.requireCurrent(draft.source.binding)
    }
    fun drafts():List<ReviewDraft> = synchronized(lock) {
        val s=current()
        val result=disk.root.listFiles().orEmpty().filter {it.name.startsWith("draft-") && it.name.endsWith(".enc")}.also {require(it.size<=MAX_RECORDS)}.map {f ->
            val v=read(f,"draft");val id=v.text("id",36).also {validUuid(it);require(f.name=="draft-$it.enc")}
            ReviewDraft(id,decodeSource(v.getJSONObject("source")),ReviewOperation.valueOf(v.text("operation",32)),document(v.text("document",MAX_DOCUMENT_BYTES)),v.integer("updated_at_ms"))
        }.filter {it.source.binding==s.binding}
        authority.requireCurrent(s);result
    }
    fun removeDraft(id:String)=synchronized(lock) {
        validUuid(id);val s=current();val f=file("draft",id)
        if(f.exists()) {require(decodeSource(read(f,"draft").getJSONObject("source")).binding==s.binding);check(f.delete());disk.sync(disk.root)}
        authority.requireCurrent(s)
    }
    /** Must durably precede sending a mutation. A duplicate ID cannot silently replay it. */
    fun beginRequest(requestId:String,source:ReviewSource,operation:ReviewOperation,requestDocument:String):ReviewOutcomeReceipt=synchronized(lock) {
        validUuid(requestId);authority.requireCurrent(source.binding);val f=file("receipt",requestId)
        val hash=digest(document(requestDocument))
        if(f.exists()) {
            val previous=receipt(read(f,"receipt"))
            require(previous.source==source && previous.operation==operation && previous.payloadSha256==hash) {"Review request identity was reused for different arguments"}
            throw ReviewRequestAlreadyAttempted(previous)
        }
        val result=ReviewOutcomeReceipt(requestId,source,operation,hash,ReviewOutcome.SENT,clock())
        save(result);authority.requireCurrent(source.binding);result
    }
    fun finishRequest(requestId:String,outcome:ReviewOutcome,responseDocument:String?=null):ReviewOutcomeReceipt=synchronized(lock) {
        require(outcome!=ReviewOutcome.SENT);validUuid(requestId)
        val previous=receipt(read(file("receipt",requestId),"receipt"));authority.requireCurrent(previous.source.binding)
        require(previous.outcome in setOf(ReviewOutcome.SENT,ReviewOutcome.UNCERTAIN)) {"Review request already has a definite outcome"}
        val result=previous.copy(outcome=outcome,updatedAtMs=clock(),responseDocument=responseDocument?.let {document(it)})
        save(result);authority.requireCurrent(previous.source.binding);result
    }
    private fun save(value:ReviewOutcomeReceipt) {
        write(file("receipt",value.requestId),"receipt",JSONObject().put("version",1).put("request_id",value.requestId)
            .put("source",source(value.source)).put("operation",value.operation.name).put("payload_sha256",value.payloadSha256)
            .put("outcome",value.outcome.name).put("updated_at_ms",value.updatedAtMs).put("response",value.responseDocument ?: JSONObject.NULL))
    }
    private fun receipt(v:JSONObject)=ReviewOutcomeReceipt(v.text("request_id",36).also {validUuid(it)},decodeSource(v.getJSONObject("source")),ReviewOperation.valueOf(v.text("operation",32)),
        v.text("payload_sha256",64).also {require(validHash(it))},ReviewOutcome.valueOf(v.text("outcome",32)),v.integer("updated_at_ms"),v.optionalText("response",MAX_DOCUMENT_BYTES)?.let {document(it)})
    fun receipts():List<ReviewOutcomeReceipt> = synchronized(lock) {
        val s=current();val result=disk.root.listFiles().orEmpty().filter {it.name.startsWith("receipt-") && it.name.endsWith(".enc")}.also {require(it.size<=MAX_RECORDS)}
            .map {f ->receipt(read(f,"receipt")).also {require(f.name=="receipt-${it.requestId}.enc")}}.filter {it.source.binding==s.binding}
        authority.requireCurrent(s);result
    }
    /** Only this injected review-derived directory is cleared; authority fencing happens separately. */
    fun clearReviewData()=synchronized(lock) {
        disk.root.listFiles().orEmpty().forEach {f ->require(f.isFile && !java.nio.file.Files.isSymbolicLink(f.toPath()));check(f.delete())}
        disk.sync(disk.root)
    }
    companion object {
        const val MAX_DOCUMENT_BYTES=2*1024*1024
        const val MAX_RECORD_BYTES=MAX_DOCUMENT_BYTES+16384
        const val MAX_RECORDS=128
        const val MAX_TOTAL_BYTES=8L*1024*1024
    }
}
