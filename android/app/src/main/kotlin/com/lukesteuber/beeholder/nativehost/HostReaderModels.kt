package com.lukesteuber.beeholder.nativehost

data class HostSummary(val text:String,val method:String,val sourceRevision:String?)
data class HostRecording(val binding:AuthorityBinding,val id:String,val revision:String,val sourceRevision:String,
    val startedAtMs:Long?,val durationSeconds:Double?,val status:String,val audioAvailable:Boolean,val title:String?,
    val summaryStale:Boolean?,val transcriptState:String?,val summaryState:String?,val summary:HostSummary?=null,
    val transcriptSegments:Long?=null,val transcriptLanguage:String?=null)
data class HostCataloguePage(val binding:AuthorityBinding,val recordings:List<HostRecording>,val nextCursor:String?)
data class HostTranscriptSegment(val startSeconds:Double,val endSeconds:Double,val text:String,val speaker:String?)
data class HostTranscriptPage(val binding:AuthorityBinding,val recordingId:String,val revision:String,val sourceRevision:String,
    val segments:List<HostTranscriptSegment>,val nextCursor:Long?)
data class HostAudioGap(val startSeconds:Double,val endSeconds:Double,val reason:String)
data class HostAudioDiagnostics(val unknownLoss:Boolean,val resyncBytes:Long,val partialTailBytes:Long,val rejectedPackets:Long,
    val gaps:List<HostAudioGap>,val gapDetailsTruncated:Boolean)
/** Downloaded owner-readable host derivation. Never a phone capture or delivery receipt. */
data class HostSourceRef(val binding:AuthorityBinding,val recordingId:String,val revision:String,val sourceRevision:String,
    val audioSource:String,val etag:String,val byteLength:Long,val rawSourceSha256:String,val decoderVersion:String)
data class HostAudioManifest(val source:HostSourceRef,val sampleRate:Int,val channels:Int,val totalSamples:Long,val durationMs:Long,
    val diagnostics:HostAudioDiagnostics,val downloadPath:String,val expectedWavSha256:String?=null)
data class HostDownloadProgress(val source:HostSourceRef,val savedBytes:Long,val complete:Boolean,val wavSha256:String?=null)
