package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.snapshotFlow
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import kotlinx.coroutines.flow.first

/** Text-only presentation. It never consults the phone/audio library or starts playback. */
@Composable
internal fun ReviewSourceScreen(
    state: ReviewUiState,
    requestedRecordingId: String?,
    requestedAuthority: String?,
    acknowledged: List<String>,
    acknowledge: (String, ReviewAction.AcknowledgeWatchPresentation) -> Unit,
    send: (ReviewAction) -> Unit,
    header: (@Composable () -> Unit)? = null,
) {
    val source = state.visiblePresentation(requestedRecordingId, requestedAuthority)
    if (source == null) {
        val authorityChanged = requestedAuthority == null || state.authorityKey != requestedAuthority || state.access != AccessState.READY
        val selected = state.recordings.any { it.source.recordingId == requestedRecordingId }
        val unavailable = authorityChanged || !selected || state.error != null || state.presentedSource != null
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp).testTag("review-source-gate"), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            header?.invoke()
            Heading(if (unavailable) "Reviewer source unavailable" else "Preparing reviewer source…")
            Text(if (authorityChanged) "Reviewer access changed, expired or was removed. Open the source again through currently authorized reviewer access."
                else if (!selected) "This recording is no longer an available selected reviewer source."
                else if (unavailable) "The current selected source could not be presented. Old text is hidden."
                else "Loading the authorized current text at the reviewed handoff position. No presentation receipt has been sent.")
            state.error?.let { ErrorText(it) }
            if (!unavailable) LinearProgressIndicator(Modifier.fillMaxWidth())
        }
        return
    }
    val scroll = rememberLazyListState()
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val lifecycleState by lifecycle.currentStateFlow.collectAsState()
    val currentSource by rememberUpdatedState(state.visiblePresentation(requestedRecordingId, requestedAuthority))
    val target = source.segments.indexOfFirst { source.positionMs / 1000.0 >= it.startSeconds && source.positionMs / 1000.0 <= it.endSeconds }
    val positionReady = target >= 0 || source.positionMs == 0L || (source.segments.isEmpty() && !source.canLoadMore)
    val receiptKey = source.receiptId?.let { "$requestedAuthority|${source.source.recordingId}|${source.source.revision}|${source.source.sourceRevision}|$it" }
    val headerItems = if (header != null) 1 else 0
    // A loaded DTO is not an open. Wait until the requested source row is laid out and a frame passes.
    LaunchedEffect(source.source, source.receiptId, lifecycleState, positionReady, headerItems) {
        if (receiptKey == null || receiptKey in acknowledged || !positionReady || lifecycleState != Lifecycle.State.RESUMED) return@LaunchedEffect
        val targetKey = if (target >= 0) "review-source-segment-$target" else "review-source-heading"
        scroll.scrollToItem(headerItems + if (target >= 0) target + 1 else 0)
        snapshotFlow { scroll.layoutInfo.visibleItemsInfo.any { it.key == targetKey && it.size > 0 } }.first { it }
        withFrameNanos { }
        val visible = currentSource
        if (lifecycle.currentState == Lifecycle.State.RESUMED && visible?.source == source.source && visible.receiptId == source.receiptId) {
            acknowledge(receiptKey, ReviewAction.AcknowledgeWatchPresentation(source.source.recordingId, source.receiptId!!))
        }
    }
    LazyColumn(Modifier.fillMaxSize().testTag("review-source-screen"), state = scroll, contentPadding = PaddingValues(20.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
        if (header != null) item("app-header") { header() }
        item("review-source-heading") {
            Panel {
                Heading(source.title)
                Text("Reviewer source on your Mac · text only", style = MaterialTheme.typography.labelLarge)
                Text("ID ${source.source.recordingId}\nCurrent revision ${source.source.revision}\nSource revision ${source.source.sourceRevision}", style = MaterialTheme.typography.bodySmall)
                Text("Reviewed handoff position: ${source.positionMs / 1000.0} seconds. Playback has not started.")
                Heading("Current summary")
                SelectionContainer { Text(source.summary ?: "Current summary unavailable") }
            }
        }
        itemsIndexed(source.segments, key = { index, _ -> "review-source-segment-$index" }) { index, segment ->
            Panel(compact = true) {
                Heading("Segment ${index + 1} · ${segment.startSeconds}–${segment.endSeconds} seconds")
                segment.speaker?.let { Text("Speaker: $it", style = MaterialTheme.typography.bodySmall) }
                SelectionContainer { Text(segment.text, Modifier.testTag("presented-review-segment-$index")) }
            }
        }
        item("review-source-paging") {
            if (!positionReady) Warning("The requested source position is not yet present in the loaded transcript. No presentation receipt has been sent.")
            if (source.canLoadMore) Action("Load more source transcript", "more-presented-review-transcript", !state.loading, outlined = true,
                onClick = { send(ReviewAction.LoadMoreSourceTranscript(source.source.recordingId)) })
            if (source.segments.isEmpty()) Text("No transcript segments were returned for this current source.")
        }
        item("review-source-receipt") {
            Text("An opened receipt reports this native client's presentation only. It is not proof that a physical watch displayed or received anything.", style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("native-presentation-evidence"))
            state.operation?.let { Text("${it.state}: ${it.detail}", Modifier.testTag("presented-review-operation")) }
            state.error?.let { ErrorText(it) }
        }
    }
}

/** Fail closed on an authority epoch, source identity, membership or capability change. */
internal fun ReviewUiState.visiblePresentation(recordingId: String?, authority: String?): ReviewSourcePresentation? {
    if (authority == null || authorityKey != authority || access != AccessState.READY || ReviewCapability.WATCH !in capabilities) return null
    return presentedSource?.takeIf { presentation ->
        presentation.source.recordingId == recordingId && recordings.any { it.source == presentation.source }
    }
}
