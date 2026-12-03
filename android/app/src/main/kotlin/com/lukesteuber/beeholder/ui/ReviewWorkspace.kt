@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.lukesteuber.beeholder.ui


import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import java.util.UUID

/** Explicit capability workflows. Reads and mutations are always routed through the controller. */
@Composable
internal fun ReviewWorkspace(
    state: ReviewUiState,
    send: (ReviewAction) -> Unit,
    onSettings: () -> Unit,
    importContextFile: ((String) -> Unit)?,
    importWatchFile: ((String) -> Unit)?,
    presentWatchSource: (String) -> Unit,
    header: (@Composable () -> Unit)? = null,
    dailyReview: Boolean = false,
    dailyRecordingId: String? = null,
    initialSegmentIndex: Int = 0,
    reviewAudio: RecordingItem? = null,
    playReviewSegment: ((ReviewSource, Long) -> Unit)? = null,
    pauseReviewAudio: (() -> Unit)? = null,
) {
    var destination by rememberSaveable { mutableStateOf(ReviewDestination.REVIEW) }
    var seenWatchDigest by rememberSaveable(state.authorityKey) { mutableStateOf<String?>(null) }
    LaunchedEffect(state.watch.preview?.digest) {
        val digest = state.watch.preview?.digest
        if (digest != null && digest != seenWatchDigest) {
            seenWatchDigest = digest
            destination = ReviewDestination.WATCH
        }
    }
    var chooseRecording by rememberSaveable(state.authorityKey) { mutableStateOf(false) }
    val selected = state.recordings.firstOrNull { it.source.recordingId == state.selectedId && (!dailyReview || it.source.recordingId == dailyRecordingId) }
    // Large editable inputs live in the controller's encrypted draft pipeline, never a Bundle.
    val savedScreens = key(state.authorityKey) { rememberSaveableStateHolder() }
    // Each recording/destination owns its scroll and small form state. Server updates do not reset it.
    savedScreens.SaveableStateProvider("${state.authorityKey}:${state.selectedId}:$destination") {
        LazyColumn(
            Modifier.fillMaxSize().testTag("review-workspace"), state = rememberLazyListState(),
            contentPadding = PaddingValues(20.dp), verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            if (header != null) item("app-header") { header() }
            item("workspace-heading") {
                Heading(if (dailyReview) "Daily review" else "Review workspace", large = true)
                Text(state.accessDetail)
                Text("Separate reviewer access · no audio or capture authority", style = MaterialTheme.typography.bodySmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Action("Refresh reviewer recordings", "refresh-review", state.canRefresh && !state.loading, outlined = true, onClick = { send(ReviewAction.Refresh) })
                    Action("Reviewer setup", "review-setup", outlined = true, onClick = onSettings)
                }
            }
            if (!dailyReview) item("destinations") {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    ReviewDestination.entries.forEach { item ->
                        Action(item.label(), "review-tab-${item.name.lowercase()}", outlined = destination != item,
                            modifier = Modifier.semantics { this.selected = destination == item }, onClick = { destination = item })
                    }
                }
            }
            if (state.loading) item("review-loading") {
                Text("Loading the requested reviewer data…")
                LinearProgressIndicator(Modifier.fillMaxWidth())
            }
            state.error?.let { item("review-error") { ErrorText(it) } }
            state.operation?.let { operation -> item("review-operation") {
                Panel(compact = true) {
                    Text("${operation.state.label()}: ${operation.detail}", Modifier.testTag("review-operation-status"))
                    if (operation.state == ReviewOperationState.UNCERTAIN || operation.state == ReviewOperationState.PENDING) {
                        Text("No automatic resubmission. Inspect the receipt, then reconcile in the owner console if the outcome remains uncertain.")
                        Action("Inspect operation status", "inspect-review-operation", outlined = true, onClick = { send(ReviewAction.InspectOperation(operation.requestId)) })
                    }
                }
            } }
            item("recording-choice") {
                Panel(compact = true) {
                    Heading(selected?.title ?: "Choose a recording")
                    selected?.let { Text("${it.dateLabel} · ID ${it.source.recordingId}", style = MaterialTheme.typography.bodySmall) }
                    Text("Only the existing recordings explicitly selected in this reviewer enrollment are available.", style = MaterialTheme.typography.bodySmall)
                    if (!dailyReview) Action(if (chooseRecording || selected == null) "Hide recording choices" else "Choose another recording", "choose-review-recording", outlined = true,
                        enabled = state.recordings.isNotEmpty(), onClick = { chooseRecording = !chooseRecording })
                    if (state.recordings.isEmpty() && !state.loading) Text("No reviewer recordings loaded. Import or refresh reviewer access in Settings.")
                }
            }
            if (!dailyReview && (chooseRecording || selected == null)) items(state.recordings, key = { "choice-${it.source.recordingId}" }) { recording ->
                Action("${recording.title} · ${recording.dateLabel} · ${recording.source.recordingId}", "select-review-${recording.source.recordingId}", outlined = true,
                    modifier = Modifier.fillMaxWidth(), onClick = { send(ReviewAction.SelectRecording(recording.source.recordingId)); chooseRecording = false })
            }
            if (selected != null) when (if (dailyReview) ReviewDestination.REVIEW else destination) {
                ReviewDestination.REVIEW -> reviewItems(state, selected, send, dailyReview, reviewAudio, playReviewSegment, pauseReviewAudio, initialSegmentIndex)
                ReviewDestination.HISTORY -> historyItems(state, selected, send)
                ReviewDestination.CONTEXT -> contextItems(state, selected, send, importContextFile)
                ReviewDestination.WATCH -> watchItems(state, selected, send, importWatchFile, presentWatchSource)
            }
            if (!dailyReview) item("review-limitations") {
                Text("Generated recall remains unavailable. Context is not added to recall automatically. Access creation stays in the owner console; no watch transmission occurs here.", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
internal fun ReviewAccessSettings(state: ReviewUiState, send: (ReviewAction) -> Unit, importFile: ((Boolean) -> Unit)?) {
    var allowUsb by rememberSaveable { mutableStateOf(false) }
    var remove by rememberSaveable { mutableStateOf(false) }
    Panel {
        Heading("Reviewer access to your Mac")
        Text(state.access.label(), fontWeight = FontWeight.SemiBold)
        Text(state.accessDetail)
        Text("In the owner console, explicitly review selected existing recordings and corrections, tasks, history, context or watch capabilities. Import the separate reviewer JSON file here. A reader file is never upgraded.")
        Text("Reviewer access includes full current selected text and the chosen historical and write powers. It has no audio, collector or owner authority. Credentials are never pasted or reused from delivery.", style = MaterialTheme.typography.bodySmall)
        CheckRow("USB localhost reviewer origin (development only)", allowUsb, "allow-usb-review-origin", state.canImport) { allowUsb = it }
        Text("Default off. This permits only the selected enrollment's explicit localhost origin; it does not change receiver or reader setup.", style = MaterialTheme.typography.bodySmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action("Import reviewer enrollment file…", "import-review-access", state.canImport && importFile != null, onClick = {
                val choice = allowUsb; allowUsb = false; importFile?.invoke(choice)
            })
            Action("Refresh reviewer access", "refresh-review-access", state.canRefresh && !state.loading, outlined = true, onClick = { send(ReviewAction.Refresh) })
            Action("Remove reviewer access", "remove-review-access", state.access != AccessState.UNCONFIGURED, outlined = true, onClick = { remove = true })
        }
        Text("Expiry, removal and known revocation fence reviewer reads and writes. Remote revocation cannot be learned while offline. Capture, delivery and separate reader access remain independent.", style = MaterialTheme.typography.bodySmall)
    }
    if (remove) ConfirmReview("Remove reviewer access?", "This removes reviewer authority and its encrypted local drafts. It does not revoke the server grant or change capture, outbox or reader access.", "Remove access", { remove = false }) {
        remove = false; send(ReviewAction.RemoveAccess)
    }
}

private fun LazyListScope.reviewItems(state: ReviewUiState, recording: ReviewRecording, send: (ReviewAction) -> Unit,
    dailyReview: Boolean = false, reviewAudio: RecordingItem? = null,
    playReviewSegment: ((ReviewSource, Long) -> Unit)? = null, pauseReviewAudio: (() -> Unit)? = null, initialSegmentIndex: Int = 0) {
    val id = recording.source.recordingId
    if (ReviewCapability.CORRECTIONS in state.capabilities) item("transcript-editor") {
        val draft = state.draft?.takeIf { it.source.recordingId == id }
        if (draft == null) Panel {
            Heading("Current transcript")
            Text("Edit loads this recording's current transcript. Correct words or speaker labels; segment times stay unchanged. Playback starts only when you choose Play.")
            Action("Edit current transcript", "begin-transcript-edit", !state.loading && state.canMutate, onClick = { send(ReviewAction.BeginEdit(id)) })
            state.draft?.let { other ->
                Text(if (dailyReview) "An encrypted draft for another recording is retained. Open Advanced to finish or discard it before starting this correction."
                    else "An encrypted draft for another recording is retained.")
                if (!dailyReview) Action("Return to retained draft", "return-review-draft", outlined = true, onClick = { send(ReviewAction.SelectRecording(other.source.recordingId)) })
            }
        } else TranscriptEditor(draft, state.canMutate && !state.loading, send, reviewAudio, playReviewSegment, pauseReviewAudio, initialSegmentIndex)
    } else item("no-corrections") { Text("Corrections were not granted. Import a separately reviewed enrollment to add that capability.") }
    if (!dailyReview && ReviewCapability.TASKS in state.capabilities) {
        item("task-heading") {
            Heading("Tasks")
            Text("Loading tasks does not fetch every transcript. Source timing and changed-source warnings stay visible.")
            Action(if (state.tasksLoaded) "Refresh tasks" else "Load tasks for this recording", "load-review-tasks", !state.loading,
                outlined = true, onClick = { send(ReviewAction.LoadTasks(id)) })
        }
        if (state.tasksLoaded && state.tasks.isEmpty()) item("no-tasks") { Text("No task rows returned for this recording.") }
        items(state.tasks, key = { "task-${it.id}" }) { task -> TaskEditor(task, recording.source, state.taskDrafts.firstOrNull { it.taskId == task.id && it.source.recordingId == id }, state.canMutate && !state.loading, state.operation?.state != ReviewOperationState.PENDING && !state.loading, send) }
        if (state.canLoadMoreTasks) item("more-tasks") { Action("Load more tasks", "more-review-tasks", !state.loading, outlined = true, onClick = { send(ReviewAction.LoadTasks(id, true)) }) }
    } else item("no-tasks-capability") { Text("Tasks were not granted.") }
}

@Composable
private fun TranscriptEditor(draft: ReviewTranscriptDraft, canMutate: Boolean, send: (ReviewAction) -> Unit,
    reviewAudio: RecordingItem? = null, playReviewSegment: ((ReviewSource, Long) -> Unit)? = null, pauseReviewAudio: (() -> Unit)? = null, initialSegmentIndex: Int = 0) {
    var segmentIndex by rememberSaveable(draft.id, initialSegmentIndex) { mutableStateOf(initialSegmentIndex.coerceAtLeast(0)) }
    var reviewVersion by rememberSaveable(draft.id) { mutableStateOf<Long?>(null) }
    var discard by rememberSaveable(draft.id) { mutableStateOf(false) }
    var reload by rememberSaveable(draft.id) { mutableStateOf(false) }
    val index = segmentIndex.coerceIn(0, (draft.segments.size - 1).coerceAtLeast(0))
    val segment = draft.segments.getOrNull(index)
    // Keep IME whitespace while typing; the encrypted draft stores the normalized label.
    // Editable content stays out of saved-instance Bundles.
    var speakerInput by remember(draft.id, index) { mutableStateOf(segment?.speaker.orEmpty()) }
    Panel {
        Heading("Edit current transcript")
        Text(if (draft.persisted) "Encrypted draft retained on this phone" else "Draft persistence not confirmed", Modifier.testTag("review-draft-storage"))
        draft.fromHistory?.let { Warning("Copied from historical version $it. Saving creates a new revision against the current source.") }
        draft.conflict?.let { ErrorText(it) }
        Text("Current base ${draft.source.revision.take(12)} · source ${draft.source.sourceRevision.take(12)}", style = MaterialTheme.typography.bodySmall)
        OutlinedTextField(draft.title, { send(ReviewAction.EditDraftTitle(draft.id, it)) }, label = { Text("Recording title") }, modifier = Modifier.fillMaxWidth().testTag("review-draft-title"), enabled = canMutate && draft.conflict == null)
        OutlinedTextField(draft.summary, { send(ReviewAction.EditDraftSummary(draft.id, it)) }, label = { Text("Summary correction") }, modifier = Modifier.fillMaxWidth().testTag("review-draft-summary"), enabled = canMutate && draft.conflict == null, minLines = 2)
        if (segment == null) Text("This transcript contains no editable segments. Title and summary can still be reviewed.") else {
            Text("Segment ${index + 1} of ${draft.segments.size} · ${segment.startSeconds}–${segment.endSeconds} seconds${segment.speaker?.let { " · speaker $it" } ?: ""}", Modifier.testTag("review-segment-bounds"))
            OutlinedTextField(segment.text, { send(ReviewAction.EditDraftSegment(draft.id, index, it)) }, label = { Text("Transcript segment ${index + 1}") }, modifier = Modifier.fillMaxWidth().testTag("review-segment-text"), enabled = canMutate && draft.conflict == null, minLines = 4)
            Text(segment.speaker?.let { "Speaker: $it" } ?: "Speaker unknown", Modifier.testTag("review-speaker-status"))
            OutlinedTextField(speakerInput, { if (it.length <= 100) { speakerInput = it; send(ReviewAction.EditDraftSpeaker(draft.id, index, it)) } },
                label = { Text("Speaker label (optional)") }, supportingText = { Text("Use a label you know. Leave blank when uncertain. This changes only this segment.") },
                modifier = Modifier.fillMaxWidth().testTag("review-segment-speaker"), enabled = canMutate && draft.conflict == null, singleLine = true)
            Action("Leave speaker unknown", "review-speaker-unknown", canMutate && draft.conflict == null && segment.speaker != null,
                outlined = true, onClick = { speakerInput = ""; send(ReviewAction.EditDraftSpeaker(draft.id, index, "")) })
            if (playReviewSegment != null) {
                val position = segmentPositionMs(segment)
                Action("Play this segment from ${formatDuration(position ?: 0)}", "review-play-segment",
                    position != null && reviewAudio?.canPlaySegment(draft.source, reviewAudio.hostOrigin, position) == true,
                    outlined = true, onClick = { if (position != null) playReviewSegment(draft.source, position) })
                if (reviewAudio?.canPlay != true) Text("Matching audio needs separate read access and a completed download. Your encrypted correction draft is kept.", style = MaterialTheme.typography.bodySmall)
                if (pauseReviewAudio != null) Action("Pause audio", "review-pause-audio", outlined = true, onClick = pauseReviewAudio)
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Action("Previous segment", "review-previous-segment", index > 0, outlined = true, onClick = { segmentIndex = index - 1 })
                Action("Next segment", "review-next-segment", index < draft.segments.lastIndex, outlined = true, onClick = { segmentIndex = index + 1 })
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action("Review correction…", "review-correction", canMutate && draft.changed && draft.conflict == null, onClick = { reviewVersion = draft.editVersion })
            Action("Cancel draft…", "cancel-review-draft", canMutate || draft.conflict != null, outlined = true, onClick = { discard = true })
            if (draft.conflict != null) Action("Reload current source…", "reload-review-draft", outlined = true, onClick = { reload = true })
        }
    }
    reviewVersion?.let { version ->
        val current = version == draft.editVersion && draft.conflict == null && canMutate
        ConfirmReview("Save a new corrected revision?", "Review the exact words and speaker labels below. Segment times remain unchanged; blank speakers stay unknown. The original current revision is checked again before saving. Separate audio access may need renewal after a revision changes.", "Save reviewed correction", { reviewVersion = null }, current,
            detail = {
                Text("Title: ${draft.title}")
                Text("Summary: ${draft.summary}")
                Text("${draft.segments.size} segments in this draft. Scroll the complete segment review below.")
                LazyColumn(Modifier.fillMaxWidth().heightIn(max = 360.dp).testTag("correction-segment-review"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    items(draft.segments.size, key = { it }) { i ->
                        val item = draft.segments[i]
                        Text("${i + 1}. ${item.startSeconds}–${item.endSeconds} · ${item.speaker?.let { "Speaker: $it" } ?: "Speaker unknown"}: ${item.text}")
                    }
                }
                if (!current) ErrorText("The draft or source changed after this review opened. Cancel and review again.")
            }) {
            reviewVersion = null
            send(ReviewAction.SaveCorrection(mutation(draft.source), draft.id, version))
        }
    }
    if (discard) ConfirmReview("Discard this encrypted draft?", "Unsaved title, summary and transcript changes will be removed. The server revision is unchanged.", "Discard draft", { discard = false }) { discard = false; send(ReviewAction.DiscardDraft(draft.id)) }
    if (reload) ConfirmReview("Reload and replace this draft?", "The conflicted draft will be discarded. The current source is loaded only if this reviewer still has access; external source changes can require deliberate owner re-enrollment.", "Reload current source", { reload = false }) { reload = false; send(ReviewAction.ReloadDraft(draft.id)) }
}

@Composable
private fun TaskEditor(task: ReviewTask, source: ReviewSource, saved: ReviewTaskDraft?, canMutate: Boolean, canReset: Boolean, send: (ReviewAction) -> Unit) {
    val form = saved ?: ReviewTaskDraft("", source, task.id, task.taskRevision, 1, task.text, task.due ?: "", task.approved)
    var reviewVersion by rememberSaveable(task.id) { mutableStateOf<Long?>(null) }
    var reviewDraftId by rememberSaveable(task.id) { mutableStateOf<String?>(null) }
    var dismissVersion by rememberSaveable(task.id) { mutableStateOf<Long?>(null) }
    var dismissDraftId by rememberSaveable(task.id) { mutableStateOf<String?>(null) }
    val stale = form.conflict != null || form.taskRevision != task.taskRevision || form.source != source
    val stored = !form.changed || form.persisted && form.storageError == null
    val canReview = canMutate && !stale && stored
    val canEdit = (canMutate || form.storageError != null) && canReset && !stale && !task.dismissed
    Panel {
        Heading(if (task.dismissed) "Dismissed task" else "Task")
        Text("ID ${task.id} · ${task.sourceDetail}", style = MaterialTheme.typography.bodySmall)
        if (stale) Warning(form.conflict ?: "Task or source changed. Your inputs are retained; explicitly reset to the loaded task before a new review.")
        else if (task.sourceChanged) Warning("This task came from a changed source. Review its text against the current recording before choosing approval.")
        if (form.changed || form.persisted) Text(if (form.persisted) "Encrypted task draft retained on this phone" else "Task draft persistence not confirmed", Modifier.testTag("task-storage-${task.id}"))
        form.storageError?.let { ErrorText(it) }
        OutlinedTextField(form.text, { send(ReviewAction.EditTaskText(form.source, task.id, form.taskRevision, it)) }, label = { Text("Task text · ${task.id}") }, modifier = Modifier.fillMaxWidth().testTag("task-text-${task.id}"), enabled = canEdit)
        OutlinedTextField(form.due, { send(ReviewAction.EditTaskDue(form.source, task.id, form.taskRevision, it)) }, label = { Text("Task due date · ${task.id}") }, supportingText = { Text("Leave empty for no due date. Use a date and time with a timezone.") }, modifier = Modifier.fillMaxWidth().testTag("task-due-${task.id}"), enabled = canEdit)
        CheckRow("${if(stale) "Former draft approval choice" else "Approved task"} · ${task.id}", form.approved, "task-approved-${task.id}", canEdit) { send(ReviewAction.EditTaskApproval(form.source, task.id, form.taskRevision, it)) }
        if (!task.dismissed) Action("Review task changes…", "review-task-${task.id}", canReview && form.text.isNotBlank(), onClick = { reviewVersion = form.editVersion; reviewDraftId = form.id })
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action(if (task.dismissed) "Review undo dismissal…" else "Review dismiss task…", "dismiss-task-${task.id}", canReview, outlined = true, onClick = { dismissVersion = form.editVersion; dismissDraftId = form.id })
            Action("Reset fields to loaded task", "reload-task-${task.id}", canReset, outlined = true, onClick = { send(ReviewAction.ResetTaskDraft(source.recordingId, task.id)) })
            if (form.storageError != null) Action("Retry encrypted task draft save", "retry-task-draft-${task.id}", canReset && !stale, outlined = true, onClick = { send(ReviewAction.RetryTaskDraftSave(form.id, form.editVersion)) })
        }
    }
    reviewVersion?.let { version ->
        val current = canReview && version == form.editVersion && reviewDraftId == form.id
        ConfirmReview("Save reviewed task?", "Text: ${form.text}\nDue: ${form.due.ifBlank { "None" }}\nApproved: ${form.approved}", "Save task", { reviewVersion = null }, current) {
            reviewVersion = null
            send(ReviewAction.SaveTask(mutation(form.source), task.id, form.taskRevision, form.text, form.approved, form.due.takeIf { it.isNotBlank() }, form.id.takeIf { it.isNotBlank() }, version.takeIf { form.id.isNotBlank() }))
        }
    }
    dismissVersion?.let { version ->
        val current = canReview && version == form.editVersion && dismissDraftId == form.id
        ConfirmReview(if (task.dismissed) "Undo task dismissal?" else "Dismiss this task?", task.text, if (task.dismissed) "Undo dismissal" else "Dismiss task", { dismissVersion = null }, current) {
            dismissVersion = null
            send(ReviewAction.SetTaskDismissed(mutation(form.source), task.id, form.taskRevision, !task.dismissed, form.id.takeIf { it.isNotBlank() }, version.takeIf { form.id.isNotBlank() }))
        }
    }
}

private fun LazyListScope.historyItems(state: ReviewUiState, recording: ReviewRecording, send: (ReviewAction) -> Unit) {
    if (ReviewCapability.HISTORY !in state.capabilities) {
        item("no-history") { Text("History was not granted. Existing reader access does not include historical revisions.") }; return
    }
    item("history-heading") {
        Heading("Version history")
        Text("Read-only metadata first. Open one version to load its permitted payload. Older or oversized payloads can be unavailable.")
        Action(if (state.historyLoaded) "Refresh version metadata" else "Load version metadata", "load-review-history", !state.loading, outlined = true, onClick = { send(ReviewAction.LoadHistory(recording.source.recordingId)) })
    }
    if (state.historyLoaded && state.history.isEmpty()) item("empty-history") { Text("No permitted historical versions returned.") }
    items(state.history, key = { "version-${it.id}" }) { version ->
        Panel(compact = true) {
            Heading("${version.kind} · ${version.dateLabel}")
            Text("${version.actor} · ${version.reason}")
            Text("Version ${version.id}\nSource ${version.sourceRevision}\nParent ${version.parentId ?: "None"}\nPayload digest ${version.payloadDigest}", style = MaterialTheme.typography.bodySmall)
            Action("Open version ${version.id}", "open-history-${version.id}", !state.loading, outlined = true, onClick = { send(ReviewAction.OpenHistory(recording.source.recordingId, version.id)) })
        }
    }
    if (state.canLoadMoreHistory) item("more-history") { Action("Load more versions", "more-review-history", !state.loading, outlined = true, onClick = { send(ReviewAction.LoadHistory(recording.source.recordingId, true)) }) }
    state.historyDetail?.let { detail -> item("history-detail") {
        Panel {
            Heading("Historical ${detail.version.kind} · ${detail.version.dateLabel}")
            detail.unavailable?.let { ErrorText(it) }
            EvidenceList(detail.values)
        }
    }
        items(detail.segments.size, key = { "historical-segment-${detail.version.id}-$it" }) { index ->
            val segment = detail.segments[index]
            SelectionContainer { Text("${segment.startSeconds}–${segment.endSeconds}${segment.speaker?.let { " · speaker $it" } ?: ""}: ${segment.text}") }
        }
        item("history-copy") { Panel {
            Text("This historical payload is read-only. Copying stages the ordinary current editor; only its separately reviewed Save can create a new revision.")
            Action("Copy transcript into current editor", "copy-history-transcript", detail.canCopyTranscript && ReviewCapability.CORRECTIONS in state.capabilities && state.canMutate && !state.loading,
                outlined = true, onClick = { send(ReviewAction.CopyHistoryTranscript(recording.source.recordingId, detail.version.id)) })
        }
    } }
}

private fun LazyListScope.contextItems(state: ReviewUiState, recording: ReviewRecording, send: (ReviewAction) -> Unit, importFile: ((String) -> Unit)?) {
    if (ReviewCapability.CONTEXT !in state.capabilities) { item("no-context") { Text("Context was not granted.") }; return }
    val id = recording.source.recordingId
    item("context-heading") {
        Heading("Context & evidence")
        Text("Labels and ranges are your assertions. Imported observations retain their supplied source, timestamps, unknown values and coverage. They do not become inferred facts or enter recall automatically.")
        Action("Load current context document", "load-review-context", !state.loading, outlined = true, onClick = { send(ReviewAction.LoadContext(id)) })
    }
    state.episodes?.takeIf { it.source.recordingId == id }?.let { document -> item("episode-editor") { EpisodeEditor(document, recording.durationSeconds, state.canMutate && !state.loading, send) } }
    item("context-import") {
        Panel {
            Heading("Selected observations")
            Text("Import a supplied SignalRecord JSON file, then select individual observations. Nothing is selected or saved automatically; health observations are excluded by the existing protocol.")
            Action("Import context observations file…", "import-context-file", state.canMutate && importFile != null && !state.loading, outlined = true, onClick = { importFile?.invoke(id) })
            state.contextImport?.takeIf { it.source.recordingId == id }?.let { imported -> ContextImport(imported, state.canMutate && !state.loading, send) }
        }
    }
    if (state.contextsLoaded && state.contexts.isEmpty()) item("no-contexts") { Text("No saved observations returned for this recording.") }
    items(state.contexts, key = { "context-${it.id}" }) { context -> SavedContext(context, recording.source, state.canMutate && !state.loading, send) }
    if (state.canLoadMoreContexts) item("more-contexts") { Action("Load more saved contexts", "more-review-contexts", !state.loading, outlined = true, onClick = { send(ReviewAction.LoadContext(id, true)) }) }
    item("evidence-builder") { EvidenceBuilder(state, recording, send) }
    state.evidence?.takeIf { it.source == recording.source }?.let { evidence -> item("exact-evidence") {
        Panel {
            Heading("Exact evidence preview")
            Text("Question: ${evidence.question}")
            if (evidence.inferenceSent) ErrorText("Unexpected inference status. Do not treat this as the promised local review preview.") else Text("No inference sent · no answer was generated", fontWeight = FontWeight.SemiBold, modifier = Modifier.testTag("evidence-no-inference"))
            EvidenceList(evidence.evidence)
        }
    } }
}

@Composable
private fun EpisodeEditor(document: ReviewEpisodeDraft, duration: Double?, canMutate: Boolean, send: (ReviewAction) -> Unit) {
    var editing by rememberSaveable(document.id) { mutableStateOf<String?>(null) }
    var reviewVersion by rememberSaveable(document.id) { mutableStateOf<Long?>(null) }
    var reviewedSource by rememberSaveable(document.id) { mutableStateOf(false) }
    var reload by rememberSaveable(document.id) { mutableStateOf(false) }
    Panel {
        Heading("Current label & range assertions")
        Text("Document revision ${document.documentRevision ?: "Not yet saved"}", style = MaterialTheme.typography.bodySmall)
        document.conflict?.let { ErrorText(it) }
        if (document.staleSource) Warning("This context document describes an older source. Review every assertion against the current source before saving.")
        OutlinedTextField(document.tripLabel, { send(ReviewAction.EditTripLabel(document.id, it)) }, label = { Text("Recording context label") }, modifier = Modifier.fillMaxWidth().testTag("context-trip-label"), enabled = canMutate && document.conflict == null)
        document.episodes.forEach { episode ->
            Text("${episode.startSeconds}–${episode.endSeconds} seconds · ${episode.label.ifBlank { "Unlabelled range" }}\nPurpose: ${episode.purpose}\nCompanions: ${episode.companions}")
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Action("Edit range ${episode.id}", "edit-range-${episode.id}", canMutate && document.conflict == null, outlined = true, onClick = { editing = episode.id })
                Action("Remove range ${episode.id} from draft", "remove-range-${episode.id}", canMutate && document.conflict == null, outlined = true, onClick = { send(ReviewAction.RemoveEpisode(document.id, episode.id)) })
            }
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action("Add range assertion…", "add-context-range", canMutate && document.conflict == null && document.episodes.size < 64, outlined = true, onClick = { editing = "new-${UUID.randomUUID()}" })
            Action("Review context document…", "review-episodes", canMutate && document.changed && document.conflict == null, onClick = { reviewedSource = false; reviewVersion = document.editVersion })
            Action("Reload document…", "reload-episodes", outlined = true, onClick = { reload = true })
        }
    }
    editing?.let { id ->
        val episode = document.episodes.firstOrNull { it.id == id } ?: ReviewEpisode(id, 0.0, minOf(duration?.takeIf { it > 0 } ?: 10.0, 10.0))
        EpisodeDialog(episode, duration, { editing = null }) { send(ReviewAction.PutEpisode(document.id, it)); editing = null }
    }
    reviewVersion?.let { version ->
        val current = version == document.editVersion && document.conflict == null && canMutate
        ConfirmReview("Save reviewed context assertions?", "These labels and ranges are user assertions, not observed facts. Saving creates a new context-document revision and checks its original source and document revisions.", "Save context document", { reviewVersion = null }, current && (!document.staleSource || reviewedSource), detail = {
            Text("Label: ${document.tripLabel}")
            document.episodes.forEach { Text("${it.startSeconds}–${it.endSeconds}: ${it.label}\nPurpose: ${it.purpose}\nCompanions: ${it.companions}") }
            if (document.staleSource) CheckRow("I reviewed these assertions against the current source", reviewedSource, "review-stale-context") { reviewedSource = it }
            if (!current) ErrorText("The document changed. Cancel and review the current draft again.")
        }) { reviewVersion = null; send(ReviewAction.SaveEpisodes(mutation(document.source), document.id, version, reviewedSource)) }
    }
    if (reload) ConfirmReview("Replace this context draft?", "Unsaved assertions will be discarded before requesting the current document.", "Reload document", { reload = false }) { reload = false; send(ReviewAction.ReloadEpisodes(document.source.recordingId)) }
}

@Composable
private fun EpisodeDialog(episode: ReviewEpisode, duration: Double?, cancel: () -> Unit, apply: (ReviewEpisode) -> Unit) {
    var start by rememberSaveable(episode.id) { mutableStateOf(episode.startSeconds.toString()) }
    var end by rememberSaveable(episode.id) { mutableStateOf(episode.endSeconds.toString()) }
    var label by rememberSaveable(episode.id) { mutableStateOf(episode.label) }
    var purpose by rememberSaveable(episode.id) { mutableStateOf(episode.purpose) }
    var companions by rememberSaveable(episode.id) { mutableStateOf(episode.companions) }
    val startValue = start.toDoubleOrNull()
    val endValue = end.toDoubleOrNull()
    val valid = startValue != null && endValue != null && startValue.isFinite() && endValue.isFinite() && startValue >= 0 && endValue > startValue && (duration == null || endValue <= duration) && label.length <= 160 && purpose.length <= 500 && companions.length <= 240
    ConfirmReview("Edit range assertion", "Use seconds within this recording${duration?.let { " (duration $it seconds)" } ?: "; duration is unverified"}.", "Apply range to draft", cancel, valid, detail = {
        OutlinedTextField(start, { start = it }, label = { Text("Range start in seconds") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth().testTag("range-start"))
        OutlinedTextField(end, { end = it }, label = { Text("Range end in seconds") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth().testTag("range-end"))
        OutlinedTextField(label, { label = it }, label = { Text("Range label (160 characters)") }, modifier = Modifier.fillMaxWidth().testTag("range-label"))
        OutlinedTextField(purpose, { purpose = it }, label = { Text("Purpose assertion (500 characters)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(companions, { companions = it }, label = { Text("Companions assertion (240 characters)") }, modifier = Modifier.fillMaxWidth())
        if (!valid) ErrorText("Enter finite start/end values with end after start, within duration, and keep each field within its limit.")
    }) { apply(episode.copy(startSeconds = startValue!!, endSeconds = endValue!!, label = label, purpose = purpose, companions = companions)) }
}

@Composable
private fun ContextImport(imported: ReviewContextImport, canMutate: Boolean, send: (ReviewAction) -> Unit) {
    var reviewing by rememberSaveable(imported.id) { mutableStateOf<String?>(null) }
    var page by rememberSaveable(imported.id) { mutableStateOf(0) }
    val lastPage = ((imported.observations.size - 1) / 25).coerceAtLeast(0)
    val visiblePage = page.coerceIn(0, lastPage)
    Text(imported.sourceLabel, fontWeight = FontWeight.SemiBold)
    Text("Selected ${imported.selectedIndices.size} of ${imported.observations.size} · maximum 50")
    Text("Observation page ${visiblePage + 1} of ${lastPage + 1}")
    imported.observations.drop(visiblePage * 25).take(25).forEach { observation ->
        CheckRow("Observation ${observation.index}: ${observation.label}", observation.index in imported.selectedIndices, "context-observation-${observation.index}", canMutate && (observation.index in imported.selectedIndices || imported.selectedIndices.size < 50)) {
            send(ReviewAction.SelectObservation(imported.id, observation.index, it))
        }
        EvidenceList(observation.evidence)
    }
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Action("Previous observations", "previous-context-observations", visiblePage > 0, outlined = true, onClick = { page = visiblePage - 1 })
        Action("Next observations", "next-context-observations", visiblePage < lastPage, outlined = true, onClick = { page = visiblePage + 1 })
    }
    Action("Preview selected observations", "preview-context-import", canMutate && imported.selectedIndices.isNotEmpty(), outlined = true, onClick = { send(ReviewAction.PreviewContextImport(imported.id)) })
    imported.preview?.let { preview ->
        Heading("Exact observations to save")
        Text(preview.expiresLabel)
        EvidenceList(preview.evidence)
        Action("Review save of these observations…", "review-context-import", canMutate, onClick = { reviewing = preview.digest })
    }
    reviewing?.let { digest ->
        val valid = canMutate && imported.preview?.digest == digest
        ConfirmReview("Save reviewed observations?", "Only the selected observations shown in the current preview are saved. Their supplied timestamps, unknown values and coverage are retained; no inference is performed.", "Save observations", { reviewing = null }, valid,
            detail = { imported.preview?.let { EvidenceList(it.evidence) }; if (!valid) ErrorText("The preview changed. Cancel and prepare it again.") }) {
            reviewing = null; send(ReviewAction.SaveContextImport(mutation(imported.source), imported.id, digest))
        }
    }
}

@Composable
private fun SavedContext(context: ReviewSavedContext, source: ReviewSource, canMutate: Boolean, send: (ReviewAction) -> Unit) {
    var deleting by rememberSaveable(context.id) { mutableStateOf(false) }
    Panel {
        Heading(context.title)
        Text("${context.dateLabel} · ID ${context.id}", style = MaterialTheme.typography.bodySmall)
        EvidenceList(context.evidence)
        Action("Review delete context ${context.id}…", "delete-context-${context.id}", canMutate, outlined = true, onClick = { deleting = true })
    }
    if (deleting) ConfirmReview("Delete these saved observations?", "${context.title}\nThis removes the selected saved context and its retained review identity. It does not change the supplied export file or the transcript.", "Delete context", { deleting = false }, canMutate) {
        deleting = false; send(ReviewAction.DeleteContext(mutation(source), context.id))
    }
}

@Composable
private fun EvidenceBuilder(state: ReviewUiState, recording: ReviewRecording, send: (ReviewAction) -> Unit) {
    var question by rememberSaveable(recording.source.recordingId) { mutableStateOf("") }
    var episodeIds by rememberSaveable(recording.source.recordingId) { mutableStateOf(emptyList<String>()) }
    var contextIds by rememberSaveable(recording.source.recordingId) { mutableStateOf(emptyList<String>()) }
    var includeLabels by rememberSaveable(recording.source.recordingId) { mutableStateOf(false) }
    val availableEpisodes = state.episodes?.episodes.orEmpty()
    val selectedEpisodes = episodeIds.filter { id -> availableEpisodes.any { it.id == id } }
    val selectedContexts = contextIds.filter { id -> state.contexts.any { it.id == id } }
    Panel {
        Heading("Preview evidence without inference")
        Text("The preview shows the exact current transcript evidence and only the assertions/observations you select. It does not send a model request or save a recall result.")
        OutlinedTextField(question, { question = it }, label = { Text("Evidence question") }, modifier = Modifier.fillMaxWidth().testTag("evidence-question"))
        CheckRow("Include recording context label", includeLabels, "evidence-labels") { includeLabels = it }
        availableEpisodes.forEach { episode -> CheckRow("Include assertion ${episode.label.ifBlank { episode.id }} · ${episode.startSeconds}–${episode.endSeconds} seconds", episode.id in selectedEpisodes, "evidence-range-${episode.id}") { selected -> episodeIds = if (selected) episodeIds + episode.id else episodeIds - episode.id } }
        state.contexts.forEach { context -> CheckRow("Include observations ${context.title} · ${context.id}", context.id in selectedContexts, "evidence-context-${context.id}") { selected -> contextIds = if (selected) contextIds + context.id else contextIds - context.id } }
        Action("Build exact evidence preview", "build-evidence-preview", !state.loading && question.isNotBlank(), outlined = true, onClick = { send(ReviewAction.PreviewEvidence(recording.source, question, selectedEpisodes, selectedContexts, includeLabels)) })
    }
}

private fun LazyListScope.watchItems(state: ReviewUiState, recording: ReviewRecording, send: (ReviewAction) -> Unit, importFile: ((String) -> Unit)?, present: (String) -> Unit) {
    if (ReviewCapability.WATCH !in state.capabilities) { item("no-watch") { Text("Watch handoff review was not granted.") }; return }
    item("watch-import") {
        Panel {
            Heading("Review a Gadget handoff")
            Text(state.watch.detail)
            Text("Open an existing Gadget review link in Beeholder to prepare its preview. A supplied binding JSON file can also be imported for setup. Both must name this selected recording and an active existing full-recording or excerpt grant. Reviewer access cannot widen that grant or transmit to a watch.")
            Action("Import supplied watch binding file…", "import-watch-file", importFile != null && !state.loading, outlined = true, onClick = { importFile?.invoke(recording.source.recordingId) })
            state.watch.error?.let { ErrorText(it) }
        }
    }
    state.watch.preview?.takeIf { it.source.recordingId == recording.source.recordingId }?.let { preview -> item("watch-preview") { WatchPreview(preview, state.canMutate && !state.loading, send) } }
    state.watch.preparedRecordingId?.let { id -> item("watch-prepared") {
        Panel {
            Heading("Source prepared for review")
            Text("Open presents the reviewed source at ${state.watch.preparedPositionMs / 1000.0} seconds without autoplay. Preparation alone is not an opened receipt.")
            Action("Open reviewed source", "present-watch-source", onClick = { present(id) })
        }
    } }
}

@Composable
private fun WatchPreview(preview: ReviewWatchPreview, canMutate: Boolean, send: (ReviewAction) -> Unit) {
    var effect by rememberSaveable(preview.digest) { mutableStateOf<ReviewWatchEffect?>(null) }
    Panel {
        Heading(preview.title)
        Text("${preview.scopeLabel} · exact permitted preview bounds ${preview.startSeconds}–${preview.endSeconds} seconds", Modifier.testTag("watch-exact-bounds"))
        Text("Grant: ${preview.grantLabel}\n${preview.expiresLabel}")
        SelectionContainer { Text(preview.text) }
        Text("Open prepares the existing source handoff; only presenting it can report an open. Bookmark saves the existing watch-review bookmark. Both recheck expiry, revocation and current source before committing.")
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action("Review Open effect…", "review-watch-open", canMutate && preview.canConfirm, onClick = { effect = ReviewWatchEffect.OPEN })
            Action("Review Bookmark effect…", "review-watch-bookmark", canMutate && preview.canConfirm, outlined = true, onClick = { effect = ReviewWatchEffect.BOOKMARK })
        }
    }
    effect?.let { selectedEffect ->
        ConfirmReview(if (selectedEffect == ReviewWatchEffect.OPEN) "Confirm reviewed Open?" else "Confirm reviewed Bookmark?", "${preview.title}\n${preview.scopeLabel}\n${preview.startSeconds}–${preview.endSeconds} seconds\n${preview.expiresLabel}\n${if (selectedEffect == ReviewWatchEffect.OPEN) "Prepare this existing source handoff without autoplay. No watch transmission occurs." else "Save a bookmark with watch-review provenance at this permitted source position."}", "Confirm ${selectedEffect.name.lowercase()}", { effect = null }, canMutate && preview.canConfirm,
            detail = { SelectionContainer { Text(preview.text) } }) {
            effect = null; send(ReviewAction.ConfirmWatch(mutation(preview.source), preview.digest, selectedEffect))
        }
    }
}

@Composable
private fun EvidenceList(lines: List<ReviewEvidenceLine>) {
    SelectionContainer {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            lines.forEach { line -> Text("${line.label}: ${line.value}") }
        }
    }
}

@Composable
private fun CheckRow(label: String, checked: Boolean, tag: String, enabled: Boolean = true, change: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag(tag).toggleable(value = checked, enabled = enabled, role = Role.Checkbox, onValueChange = change), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Checkbox(checked, onCheckedChange = null, enabled = enabled)
        Text(label, Modifier.weight(1f))
    }
}

@Composable
private fun ConfirmReview(title: String, explanation: String, confirm: String, cancel: () -> Unit, enabled: Boolean = true, detail: @Composable () -> Unit = {}, commit: () -> Unit) {
    AlertDialog(onDismissRequest = cancel, title = { Heading(title) }, text = {
        Column(Modifier.verticalScroll(rememberScrollState()).testTag("review-dialog-content"), verticalArrangement = Arrangement.spacedBy(12.dp)) { Text(explanation); detail() }
    }, confirmButton = { Action(confirm, "confirm-reviewed-action", enabled, onClick = commit) }, dismissButton = {
        TextButton(cancel, Modifier.heightIn(min = 48.dp).testTag("cancel-reviewed-action")) { Text("Cancel") }
    })
}

private fun mutation(source: ReviewSource) = ReviewMutation(source, UUID.randomUUID().toString(), reviewed = true)
private fun ReviewDestination.label() = when (this) { ReviewDestination.REVIEW -> "Review"; ReviewDestination.HISTORY -> "History"; ReviewDestination.CONTEXT -> "Context"; ReviewDestination.WATCH -> "Watch" }
private fun ReviewOperationState.label() = when (this) { ReviewOperationState.PENDING -> "Pending"; ReviewOperationState.COMPLETE -> "Confirmed complete"; ReviewOperationState.CONFLICT -> "Conflict"; ReviewOperationState.UNCERTAIN -> "Outcome uncertain"; ReviewOperationState.FAILED -> "Failed" }
