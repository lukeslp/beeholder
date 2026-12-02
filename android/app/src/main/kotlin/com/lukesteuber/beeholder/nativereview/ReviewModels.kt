package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import java.io.InputStream

/** Validated immutable object for existing extensible evidence/history payloads. */
class ReviewDocument private constructor(val json:String) {
    internal fun value()=NativeHostJson.parse(json)
    override fun equals(other:Any?)=other is ReviewDocument && json==other.json
    override fun hashCode()=json.hashCode()
    override fun toString()="Native review document (content redacted)"
    companion object {
        fun parse(json:String):ReviewDocument {
            require(json.toByteArray().size<=ReviewLocalStore.MAX_DOCUMENT_BYTES)
            return ReviewDocument(NativeHostJson.parse(json).toString())
        }
        fun read(input:InputStream)=ReviewDocument(NativeHostJson.read(input,ReviewLocalStore.MAX_DOCUMENT_BYTES).toString())
    }
}

data class ReviewCataloguePage(val binding:AuthorityBinding,val recordings:List<HostRecording>,val nextCursor:String?)
data class ReviewTask(val id:String,val recordingId:String,val text:String,val taskRevision:String,val sourceRevision:String,
    val approved:Boolean,val dismissed:Boolean,val due:String?,val sourceStart:Double?,val sourceChanged:Boolean,val sourceTimingAvailable:Boolean,
    val document:ReviewDocument)
data class ReviewTaskPage(val source:ReviewSource,val tasks:List<ReviewTask>,val nextCursor:Long?)
sealed interface ReviewTaskChanges {
    data class Review(val text:String,val approved:Boolean,val due:String?=null):ReviewTaskChanges
    data class Dismiss(val dismissed:Boolean):ReviewTaskChanges
}
data class ReviewCorrectionChanges(val title:String?=null,val summary:String?=null,val segments:List<HostTranscriptSegment>?=null)
data class ReviewHistoryEntry(val versionId:String,val recordingId:String,val kind:String,val subjectId:String,val createdAtMs:Long,
    val actor:String,val reason:String,val sourceRevision:String,val parentVersionId:String?,val payloadDigest:String,val document:ReviewDocument)
data class ReviewHistoryPage(val source:ReviewSource,val versions:List<ReviewHistoryEntry>,val nextCursor:Long?)
data class ReviewHistoryVersion(val source:ReviewSource,val metadata:ReviewHistoryEntry,val payload:ReviewDocument)
data class ReviewEpisodeRange(val id:String,val startSeconds:Double,val endSeconds:Double,val label:String="",val purpose:String="",val companions:String="")
data class ReviewEpisodeDocument(val source:ReviewSource,val revision:String,val storedSourceRevision:String,val stale:Boolean,
    val tripLabel:String,val episodes:List<ReviewEpisodeRange>)
data class ReviewContextAttachment(val id:String,val source:ReviewSource,val document:ReviewDocument)
data class ReviewContextPage(val source:ReviewSource,val contexts:List<ReviewContextAttachment>,val nextCursor:Long?)
data class ReviewContextPreview(val source:ReviewSource,val previewDigest:String,val expiresInSeconds:Double,val document:ReviewDocument)
data class ReviewEvidenceSelection(val question:String,val episodeIds:List<String> = emptyList(),val contextIds:List<String> = emptyList(),
    val includeLabels:Boolean=false,val transcriptBudgetChars:Int?=null,val contextBudgetChars:Int?=null)
data class ReviewEvidencePreview(val source:ReviewSource,val document:ReviewDocument)
data class ReviewWatchIntent(val grantId:String,val recordingId:String,val revision:String,val startSeconds:Double,val requestId:String,val watchRequestId:Int)
data class ReviewWatchPreview(val source:ReviewSource,val previewDigest:String,val expiresInSeconds:Double,val title:String,val text:String,
    val startSeconds:Double,val endSeconds:Double,val grantName:String?,val document:ReviewDocument)
enum class ReviewWatchAction(val wire:String) { OPEN("open"), BOOKMARK("bookmark") }
data class ReviewRemoteOperation(val requestId:String,val recordingId:String,val kind:String,val state:String,val revision:String,val sourceRevision:String)
data class ReviewMutationResult(val binding:AuthorityBinding,val operation:ReviewRemoteOperation,val currentSource:ReviewSource,
    val result:ReviewDocument?,val replayed:Boolean)
data class ReviewOperationStatus(val binding:AuthorityBinding,val operation:ReviewRemoteOperation,val document:ReviewDocument)
class ReviewConflict(val code:String):java.io.IOException("The reviewed source or approval changed; reload before saving")
class ReviewMutationUncertain(val requestId:String):java.io.IOException("The saved outcome is uncertain; check this request before another mutation")
