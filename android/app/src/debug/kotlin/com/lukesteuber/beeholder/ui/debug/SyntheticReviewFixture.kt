package com.lukesteuber.beeholder.ui.debug

import com.lukesteuber.beeholder.ui.*
import java.util.UUID

/** In-memory reviewer fixture only. No credential, Keystore, network, source or watch is consulted. */
internal object SyntheticReviewFixture {
    private val source = ReviewSource("demo-seeds", "a".repeat(64), "b".repeat(64))
    private val other = ReviewSource("demo-garden", "c".repeat(64), "d".repeat(64))
    fun state() = ReviewUiState(
        access = AccessState.READY, accessDetail = "Synthetic reviewer capabilities · no real authority", authorityKey = "synthetic-reviewer", origin = "https://synthetic.invalid",
        capabilities = ReviewCapability.entries.toSet(), canRefresh = true, canMutate = true,
        recordings = listOf(ReviewRecording(source, "Synthetic seed review", "Synthetic date · 2026-11-05", 41.0), ReviewRecording(other, "Synthetic garden review", "Synthetic date · 2026-11-04", 153.0)),
    )
    private fun selected(state: ReviewUiState) = state.recordings.firstOrNull { it.source.recordingId == state.selectedId }?.source ?: source
    private fun draft(source: ReviewSource) = ReviewTranscriptDraft("synthetic-draft-${source.recordingId}", source, 1, "Synthetic title", "Synthetic summary",
        listOf(ReviewSegment(0.0, 7.0, "Bring the seed packets.", "speaker-1"), ReviewSegment(8.0, 12.0, "Meet by the gate.", null)), persisted = false)
    private fun history() = ReviewHistoryVersion("synthetic-history", "transcript", "Synthetic earlier date", "Synthetic actor", "Synthetic correction", "e".repeat(64), payloadDigest = "f".repeat(64))
    private fun watch(source: ReviewSource) = ReviewWatchPreview(source, "synthetic-watch-digest", "Synthetic excerpt", "Only this offered excerpt is shown.", 8.0, 12.0,
        "Existing excerpt grant · synthetic", "Synthetic grant", "Synthetic expiry · no real grant exists", true)
    fun reduce(state: ReviewUiState, action: ReviewAction): ReviewUiState {
        fun editTask(base: ReviewSource, id: String, change: (ReviewTaskDraft) -> ReviewTaskDraft): ReviewUiState {
            val task=state.tasks.single { it.id==id }
            val old=state.taskDrafts.firstOrNull { it.taskId==id && it.source.recordingId==base.recordingId }
                ?: ReviewTaskDraft(UUID.randomUUID().toString(),base,id,task.taskRevision,1,task.text,task.due.orEmpty(),task.approved)
            val next=change(old).copy(editVersion=old.editVersion+1,changed=true,persisted=true)
            return state.copy(taskDrafts=state.taskDrafts.filterNot { it.taskId==id && it.source.recordingId==base.recordingId }+next)
        }
        fun complete(mutation: ReviewMutation, detail: String) = state.copy(operation = ReviewOperation(mutation.requestId, ReviewOperationState.COMPLETE, "Synthetic $detail · in-memory fixture only"))
        return when (action) {
            is ReviewAction.SelectRecording -> state.copy(selectedId = action.recordingId, tasks = emptyList(), tasksLoaded = false, history = emptyList(), historyLoaded = false, historyDetail = null, episodes = null, contexts = emptyList(), contextsLoaded = false, contextImport = null, evidence = null, watch = ReviewWatchState(), error = null)
            is ReviewAction.BeginEdit -> state.copy(draft = draft(selected(state)))
            is ReviewAction.EditDraftSegment -> state.copy(draft = state.draft?.let { if (it.id == action.draftId) it.copy(segments = it.segments.mapIndexed { index, segment -> if (index == action.index) segment.copy(text = action.text) else segment }, editVersion = it.editVersion + 1, changed = true) else it })
            is ReviewAction.EditDraftSpeaker -> state.copy(draft = state.draft?.let { if (it.id == action.draftId) it.withSpeakerCorrection(action.index, action.speaker).copy(editVersion = it.editVersion + 1, changed = true) else it })
            is ReviewAction.EditDraftTitle -> state.copy(draft = state.draft?.let { if (it.id == action.draftId) it.copy(title = action.title, editVersion = it.editVersion + 1, changed = true) else it })
            is ReviewAction.EditDraftSummary -> state.copy(draft = state.draft?.let { if (it.id == action.draftId) it.copy(summary = action.summary, editVersion = it.editVersion + 1, changed = true) else it })
            is ReviewAction.DiscardDraft -> state.copy(draft = null)
            is ReviewAction.ReloadDraft -> state.copy(draft = draft(selected(state)), canMutate = true, error = null)
            is ReviewAction.SaveCorrection -> if (state.draft?.id == action.draftId && state.draft.editVersion == action.editVersion && state.draft.conflict == null) complete(action.mutation, "corrected revision recorded").copy(draft = null) else state.copy(operation = ReviewOperation(action.mutation.requestId, ReviewOperationState.CONFLICT, "Synthetic changed draft denied"))
            is ReviewAction.LoadTasks -> state.copy(tasksLoaded = true, tasks = listOf(ReviewTask("synthetic-task", "Bring seed packets", false, false, null, "synthetic-task-revision", sourceDetail = "Synthetic source · 0 seconds")))
            is ReviewAction.EditTaskText -> editTask(action.source,action.taskId) { it.copy(text=action.text) }
            is ReviewAction.EditTaskDue -> editTask(action.source,action.taskId) { it.copy(due=action.due) }
            is ReviewAction.EditTaskApproval -> editTask(action.source,action.taskId) { it.copy(approved=action.approved) }
            is ReviewAction.ResetTaskDraft -> {
                val task=state.tasks.single { it.id==action.taskId };val base=selected(state)
                val fresh=ReviewTaskDraft(UUID.randomUUID().toString(),base,task.id,task.taskRevision,1,task.text,task.due.orEmpty(),task.approved,persisted=true)
                state.copy(taskDrafts=state.taskDrafts.filterNot { it.taskId==task.id && it.source.recordingId==base.recordingId }+fresh)
            }
            is ReviewAction.RetryTaskDraftSave -> state.copy(taskDrafts=state.taskDrafts.map { if(it.id==action.draftId)it.copy(persisted=true,storageError=null) else it })
            is ReviewAction.SaveTask -> complete(action.mutation, "task saved").copy(tasks = state.tasks.map { if (it.id == action.taskId) it.copy(text = action.text, approved = action.approved, due = action.due, taskRevision = "synthetic-updated-task") else it },taskDrafts=state.taskDrafts.filterNot {it.taskId==action.taskId && it.source.recordingId==action.mutation.source.recordingId})
            is ReviewAction.SetTaskDismissed -> complete(action.mutation, "task dismissal updated").copy(tasks = state.tasks.map { if (it.id == action.taskId) it.copy(dismissed = action.dismissed) else it })
            is ReviewAction.LoadHistory -> state.copy(historyLoaded = true, history = listOf(history()))
            is ReviewAction.OpenHistory -> state.copy(historyDetail = ReviewHistoryDetail(history(), listOf(ReviewEvidenceLine("Provenance", "Synthetic historical snapshot")), listOf(ReviewSegment(0.0, 7.0, "Historical synthetic seed text.")), canCopyTranscript = true))
            is ReviewAction.CopyHistoryTranscript -> state.copy(draft = draft(selected(state)).copy(segments = state.historyDetail?.segments.orEmpty(), fromHistory = action.versionId, changed = true))
            is ReviewAction.LoadContext, is ReviewAction.ReloadEpisodes -> state.copy(episodes = ReviewEpisodeDraft("synthetic-episode-draft", selected(state), 1, "synthetic-document-revision", "Synthetic walk", listOf(ReviewEpisode("synthetic-range", 0.0, 12.0, "Garden", "Synthetic purpose", "Unknown"))), contextsLoaded = true)
            is ReviewAction.EditTripLabel -> state.copy(episodes = state.episodes?.copy(tripLabel = action.label, changed = true, editVersion = state.episodes.editVersion + 1))
            is ReviewAction.PutEpisode -> state.copy(episodes = state.episodes?.let { it.copy(episodes = it.episodes.filterNot { range -> range.id == action.episode.id } + action.episode, changed = true, editVersion = it.editVersion + 1) })
            is ReviewAction.RemoveEpisode -> state.copy(episodes = state.episodes?.let { it.copy(episodes = it.episodes.filterNot { range -> range.id == action.episodeId }, changed = true, editVersion = it.editVersion + 1) })
            is ReviewAction.SaveEpisodes -> complete(action.mutation, "context assertions saved").copy(episodes = state.episodes?.copy(changed = false))
            is ReviewAction.ImportContextFile -> state.copy(contextImport = ReviewContextImport("synthetic-context-import", selected(state), "Synthetic supplied SignalRecord · no file read", listOf(
                ReviewObservation(0, "Synthetic weather", listOf(ReviewEvidenceLine("source", "synthetic-export"), ReviewEvidenceLine("value", "clear"), ReviewEvidenceLine("measured_at", "unknown"), ReviewEvidenceLine("coverage", "partial"))),
                ReviewObservation(1, "Synthetic radio presence", listOf(ReviewEvidenceLine("source", "synthetic-export"), ReviewEvidenceLine("value", "unknown"))),
            )))
            is ReviewAction.SelectObservation -> state.copy(contextImport = state.contextImport?.let { it.copy(selectedIndices = if (action.selected) it.selectedIndices + action.index else it.selectedIndices - action.index, preview = null) })
            is ReviewAction.PreviewContextImport -> state.copy(contextImport = state.contextImport?.let { it.copy(preview = ReviewContextPreview("synthetic-context-digest", "Synthetic preview · no real expiry", it.observations.filter { row -> row.index in it.selectedIndices }.flatMap { row -> row.evidence })) })
            is ReviewAction.SaveContextImport -> complete(action.mutation, "selected observations saved").copy(contexts = state.contexts + ReviewSavedContext("synthetic-context", "Synthetic observations", "Synthetic date", state.contextImport?.preview?.evidence.orEmpty()), contextImport = null)
            is ReviewAction.DeleteContext -> complete(action.mutation, "observations deleted").copy(contexts = state.contexts.filterNot { it.id == action.contextId })
            is ReviewAction.PreviewEvidence -> state.copy(evidence = ReviewEvidencePreview(action.source, action.question, listOf(ReviewEvidenceLine("Transcript evidence", "Synthetic current excerpt"), ReviewEvidenceLine("Selected assertions", action.episodeIds.joinToString()), ReviewEvidenceLine("Selected observations", action.contextIds.joinToString()), ReviewEvidenceLine("Coverage", "Synthetic partial evidence; no answer generated"))))
            is ReviewAction.ImportWatchFile, is ReviewAction.OpenWatchLink -> state.copy(selectedId = selected(state).recordingId, watch = ReviewWatchState(watch(selected(state)), "Synthetic prepared preview · no actual binding file or link is read"))
            is ReviewAction.ConfirmWatch -> complete(action.mutation, "${action.effect.name.lowercase()} effect confirmed").copy(watch = state.watch.copy(preparedRecordingId = if (action.effect == ReviewWatchEffect.OPEN) selected(state).recordingId else null, preparedPositionMs = 8000))
            is ReviewAction.PresentWatchSource -> state.copy(presentedSource = ReviewSourcePresentation(selected(state), "Synthetic current reviewer source", "Synthetic current summary",
                draft(selected(state)).segments, positionMs = state.watch.preparedPositionMs, receiptId = "synthetic-presentation-receipt"))
            is ReviewAction.LoadMoreSourceTranscript -> state
            is ReviewAction.AcknowledgeWatchPresentation -> state.copy(operation = ReviewOperation("synthetic-presentation", ReviewOperationState.COMPLETE, "Synthetic native presentation reported · no physical watch proof"))
            is ReviewAction.RemoveAccess -> ReviewUiState(accessDetail = "Synthetic reviewer removed from fixture memory")
            is ReviewAction.ImportAccess -> state.copy(taskDrafts=emptyList(),access = AccessState.READY, accessDetail = "Synthetic import action only · no file or credential was read")
            ReviewAction.Refresh -> state.copy(error = null)
            is ReviewAction.InspectOperation -> state
        }
    }
}
