package com.lukesteuber.beeholder.ui

/** Presentation boundary for separately enrolled reviewer authority. No credential belongs here. */
data class ReviewUiState(
    val access: AccessState = AccessState.UNCONFIGURED,
    val accessDetail: String = "Import a separately reviewed Beeholder reviewer enrollment file in Settings.",
    /** Changes on removal/replacement. Presentation selections must not cross authority epochs. */
    val authorityKey: String? = null,
    /** Nonsecret origin identity for independently authorized reader/reviewer source matching. */
    val origin: String? = null,
    val capabilities: Set<ReviewCapability> = emptySet(),
    val canImport: Boolean = true,
    val canRefresh: Boolean = false,
    val loading: Boolean = false,
    val recordings: List<ReviewRecording> = emptyList(),
    val selectedId: String? = null,
    val tasks: List<ReviewTask> = emptyList(),
    val tasksLoaded: Boolean = false,
    val canLoadMoreTasks: Boolean = false,
    /** Complete, encrypted controller-owned draft. Never replace it with a late read response. */
    val draft: ReviewTranscriptDraft? = null,
    val history: List<ReviewHistoryVersion> = emptyList(),
    val historyLoaded: Boolean = false,
    val canLoadMoreHistory: Boolean = false,
    val historyDetail: ReviewHistoryDetail? = null,
    val episodes: ReviewEpisodeDraft? = null,
    val contexts: List<ReviewSavedContext> = emptyList(),
    val contextsLoaded: Boolean = false,
    val canLoadMoreContexts: Boolean = false,
    val contextImport: ReviewContextImport? = null,
    val evidence: ReviewEvidencePreview? = null,
    val watch: ReviewWatchState = ReviewWatchState(),
    val operation: ReviewOperation? = null,
    val error: String? = null,
    /** False while pending/uncertain, conflicted, expired, revoked, or source-fenced. */
    val canMutate: Boolean = false,
    val presentedSource: ReviewSourcePresentation? = null,
    val taskDrafts: List<ReviewTaskDraft> = emptyList(),
)

enum class ReviewCapability { CORRECTIONS, TASKS, HISTORY, CONTEXT, WATCH }
enum class ReviewDestination { REVIEW, HISTORY, CONTEXT, WATCH }
data class ReviewSource(val recordingId: String, val revision: String, val sourceRevision: String)
data class ReviewRecording(val source: ReviewSource, val title: String, val dateLabel: String, val durationSeconds: Double? = null)
data class ReviewSegment(val startSeconds: Double, val endSeconds: Double, val text: String, val speaker: String? = null)

data class ReviewTranscriptDraft(
    val id: String,
    val source: ReviewSource,
    val editVersion: Long,
    val title: String,
    val summary: String,
    val segments: List<ReviewSegment>,
    val changed: Boolean = false,
    val fromHistory: String? = null,
    val conflict: String? = null,
    val persisted: Boolean = false,
)

/** Owner-entered label for one segment only; an empty label leaves its speaker unknown. */
internal fun ReviewTranscriptDraft.withSpeakerCorrection(index: Int, value: String): ReviewTranscriptDraft {
    require(index in segments.indices)
    val speaker = value.trim().takeIf { it.isNotEmpty() }
    require(speaker == null || speaker.length <= 100) { "Speaker labels must be at most 100 characters" }
    return copy(segments = segments.mapIndexed { i, segment -> if (i == index) segment.copy(speaker = speaker) else segment })
}
data class ReviewTask(
    val id: String,
    val text: String,
    val approved: Boolean,
    val dismissed: Boolean,
    val due: String?,
    val taskRevision: String,
    val sourceChanged: Boolean = false,
    val sourceDetail: String = "Source timing unavailable",
)
data class ReviewTaskDraft(
    val id: String, val source: ReviewSource, val taskId: String, val taskRevision: String,
    val editVersion: Long, val text: String, val due: String, val approved: Boolean,
    val changed: Boolean = false, val persisted: Boolean = false,
    val conflict: String? = null, val storageError: String? = null,
) {
    override fun toString()="Reviewer task draft (inputs redacted)"
}
/** Review identity only; authority/capability checks remain in the coordinator and server. */
internal fun ReviewTaskDraft.requireReviewedTask(current:ReviewSource,currentTaskRevision:String,draftId:String?,version:Long?,hasEncryptedDraft:Boolean) {
    require(conflict==null && source==current && taskRevision==currentTaskRevision && storageError==null)
    if(draftId==null && version==null)require(!changed && !persisted && !hasEncryptedDraft) {"Review the current encrypted task draft and version first"}
    else require(draftId==id && version==editVersion)
    require(!changed || persisted) {"Task inputs must be saved to encrypted storage before mutation"}
}
data class ReviewHistoryVersion(
    val id: String,
    val kind: String,
    val dateLabel: String,
    val actor: String,
    val reason: String,
    val sourceRevision: String,
    val parentId: String? = null,
    val payloadDigest: String = "",
)
data class ReviewHistoryDetail(
    val version: ReviewHistoryVersion,
    val values: List<ReviewEvidenceLine> = emptyList(),
    val segments: List<ReviewSegment> = emptyList(),
    val unavailable: String? = null,
    val canCopyTranscript: Boolean = false,
)
data class ReviewEpisode(
    val id: String,
    val startSeconds: Double,
    val endSeconds: Double,
    val label: String = "",
    val purpose: String = "",
    val companions: String = "",
)
data class ReviewEpisodeDraft(
    val id: String,
    val source: ReviewSource,
    val editVersion: Long,
    val documentRevision: String?,
    val tripLabel: String,
    val episodes: List<ReviewEpisode>,
    val changed: Boolean = false,
    val staleSource: Boolean = false,
    val conflict: String? = null,
)
data class ReviewEvidenceLine(val label: String, val value: String)
data class ReviewSavedContext(val id: String, val title: String, val dateLabel: String, val evidence: List<ReviewEvidenceLine>)
data class ReviewObservation(val index: Int, val label: String, val evidence: List<ReviewEvidenceLine>)
data class ReviewContextImport(
    val id: String,
    val source: ReviewSource,
    val sourceLabel: String,
    val observations: List<ReviewObservation>,
    val selectedIndices: Set<Int> = emptySet(),
    val preview: ReviewContextPreview? = null,
)
data class ReviewContextPreview(val digest: String, val expiresLabel: String, val evidence: List<ReviewEvidenceLine>)
data class ReviewEvidencePreview(val source: ReviewSource, val question: String, val evidence: List<ReviewEvidenceLine>, val inferenceSent: Boolean = false)
data class ReviewWatchPreview(
    val source: ReviewSource,
    val digest: String,
    val title: String,
    val text: String,
    val startSeconds: Double,
    val endSeconds: Double,
    val scopeLabel: String,
    val grantLabel: String,
    val expiresLabel: String,
    val canConfirm: Boolean = false,
)
data class ReviewWatchState(
    val preview: ReviewWatchPreview? = null,
    val detail: String = "Open a scoped Gadget review link, or import a supplied binding file, to inspect its existing grant and exact bounds.",
    /** Prepared only. The UI must present this source before an opened receipt can be sent. */
    val preparedRecordingId: String? = null,
    val preparedPositionMs: Long = 0,
    val error: String? = null,
)
/** Current selected text loaded through reviewer authority, independent of the audio library. */
data class ReviewSourcePresentation(
    val source: ReviewSource,
    val title: String,
    val summary: String? = null,
    val segments: List<ReviewSegment> = emptyList(),
    val canLoadMore: Boolean = false,
    val positionMs: Long = 0,
    val receiptId: String? = null,
)
enum class ReviewOperationState { PENDING, COMPLETE, CONFLICT, UNCERTAIN, FAILED }
data class ReviewOperation(val requestId: String, val state: ReviewOperationState, val detail: String)
data class ReviewMutation(val source: ReviewSource, val requestId: String, val reviewed: Boolean = true)

/** Intent only. Controller validates capability, source, draft version, and persisted request identity. */
sealed interface ReviewAction {
    data class ImportAccess(val uri: String, val allowLoopbackUsb: Boolean = false) : ReviewAction
    data object RemoveAccess : ReviewAction
    data object Refresh : ReviewAction
    data class SelectRecording(val recordingId: String) : ReviewAction
    data class LoadTasks(val recordingId: String, val more: Boolean = false) : ReviewAction
    data class BeginEdit(val recordingId: String) : ReviewAction
    data class EditDraftSegment(val draftId: String, val index: Int, val text: String) : ReviewAction
    data class EditDraftSpeaker(val draftId: String, val index: Int, val speaker: String) : ReviewAction
    data class EditDraftTitle(val draftId: String, val title: String) : ReviewAction
    data class EditDraftSummary(val draftId: String, val summary: String) : ReviewAction
    data class DiscardDraft(val draftId: String) : ReviewAction
    data class ReloadDraft(val draftId: String) : ReviewAction
    data class SaveCorrection(val mutation: ReviewMutation, val draftId: String, val editVersion: Long) : ReviewAction
    data class SaveTask(val mutation: ReviewMutation, val taskId: String, val taskRevision: String,
        val text: String, val approved: Boolean, val due: String?, val draftId: String? = null, val editVersion: Long? = null) : ReviewAction
    data class SetTaskDismissed(val mutation: ReviewMutation, val taskId: String, val taskRevision: String, val dismissed: Boolean,
        val draftId: String? = null, val editVersion: Long? = null) : ReviewAction
    data class EditTaskText(val source: ReviewSource, val taskId: String, val taskRevision: String, val text: String) : ReviewAction
    data class EditTaskDue(val source: ReviewSource, val taskId: String, val taskRevision: String, val due: String) : ReviewAction
    data class EditTaskApproval(val source: ReviewSource, val taskId: String, val taskRevision: String, val approved: Boolean) : ReviewAction
    data class ResetTaskDraft(val recordingId: String, val taskId: String) : ReviewAction
    data class RetryTaskDraftSave(val draftId: String, val editVersion: Long) : ReviewAction
    data class LoadHistory(val recordingId: String, val more: Boolean = false) : ReviewAction
    data class OpenHistory(val recordingId: String, val versionId: String) : ReviewAction
    data class CopyHistoryTranscript(val recordingId: String, val versionId: String) : ReviewAction
    data class LoadContext(val recordingId: String, val more: Boolean = false) : ReviewAction
    data class EditTripLabel(val draftId: String, val label: String) : ReviewAction
    data class PutEpisode(val draftId: String, val episode: ReviewEpisode) : ReviewAction
    data class RemoveEpisode(val draftId: String, val episodeId: String) : ReviewAction
    data class ReloadEpisodes(val recordingId: String) : ReviewAction
    data class SaveEpisodes(val mutation: ReviewMutation, val draftId: String, val editVersion: Long, val reviewedSource: Boolean = false) : ReviewAction
    data class ImportContextFile(val recordingId: String, val uri: String) : ReviewAction
    data class SelectObservation(val importId: String, val index: Int, val selected: Boolean) : ReviewAction
    data class PreviewContextImport(val importId: String) : ReviewAction
    data class SaveContextImport(val mutation: ReviewMutation, val importId: String, val previewDigest: String) : ReviewAction
    data class DeleteContext(val mutation: ReviewMutation, val contextId: String) : ReviewAction
    data class PreviewEvidence(val source: ReviewSource, val question: String, val episodeIds: List<String>, val contextIds: List<String>, val includeLabels: Boolean) : ReviewAction
    data class ImportWatchFile(val recordingId: String, val uri: String) : ReviewAction
    /** Existing Gadget link; parsing never confirms the prepared effect. Do not log this URL. */
    data class OpenWatchLink(val url: String) : ReviewAction
    data class ConfirmWatch(val mutation: ReviewMutation, val previewDigest: String, val effect: ReviewWatchEffect) : ReviewAction
    /** Explicit visible-source presentation, without autoplay; controller sends receipt only after presentation. */
    data class PresentWatchSource(val recordingId: String) : ReviewAction
    data class LoadMoreSourceTranscript(val recordingId: String) : ReviewAction
    /** Client-reported native presentation only; never physical-watch evidence. */
    data class AcknowledgeWatchPresentation(val recordingId: String, val receiptId: String) : ReviewAction
    data class InspectOperation(val requestId: String) : ReviewAction
}
enum class ReviewWatchEffect { OPEN, BOOKMARK }
