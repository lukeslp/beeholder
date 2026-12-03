@file:OptIn(androidx.compose.foundation.layout.ExperimentalLayoutApi::class)

package com.lukesteuber.beeholder.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Tab
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp

/** Navigation is presentation state; screen changes never change capture or playback. */
@Composable
fun BeeholderApp(
    controller: BeeholderController,
    modifier: Modifier = Modifier,
    onImportReadAccessFile: ((allowLoopbackUsb: Boolean) -> Unit)? = null,
    onImportReviewAccessFile: ((allowLoopbackUsb: Boolean) -> Unit)? = null,
    onImportContextFile: ((recordingId: String) -> Unit)? = null,
    onImportWatchFile: ((recordingId: String) -> Unit)? = null,
    onImportDeviceKeyFile: (() -> Unit)? = null,
) {
    val state by controller.state.collectAsState()
    var screen by rememberSaveable { mutableStateOf("recordings") }
    var settingsReturnScreen by rememberSaveable { mutableStateOf("recordings") }
    var selectedId by rememberSaveable { mutableStateOf<String?>(null) }
    var dailySegmentIndex by rememberSaveable { mutableStateOf(0) }
    var restoreFocusId by rememberSaveable { mutableStateOf<String?>(null) }
    var seenWatchDigest by rememberSaveable { mutableStateOf<String?>(null) }
    var presentedReviewId by rememberSaveable { mutableStateOf<String?>(null) }
    var presentedReviewAuthority by rememberSaveable { mutableStateOf<String?>(null) }
    var acknowledgedPresentations by rememberSaveable { mutableStateOf(emptyList<String>()) }
    val libraryScroll = rememberLazyListState()
    LaunchedEffect(state.review.watch.preview?.digest) {
        val digest = state.review.watch.preview?.digest
        if (digest != null && digest != seenWatchDigest) {
            seenWatchDigest = digest
            screen = "advanced"
        }
    }
    val recording = state.recordings.firstOrNull { it.id == selectedId }
    val navigateHome = {
        if (screen == "detail") restoreFocusId = selectedId
        screen = "recordings"
        selectedId = null
    }
    val openSettings = {
        if (screen != "settings") settingsReturnScreen = screen
        screen = "settings"
    }
    val navigateBack = {
        when (screen) {
            "settings" -> screen = settingsReturnScreen
            "review-source" -> screen = "advanced"
            "daily-review" -> screen = "detail"
            else -> navigateHome()
        }
    }
    val openBee = {
        if (screen == "detail") restoreFocusId = selectedId
        screen = "bee"
    }
    val backTarget = when (screen) {
        "settings" -> when (settingsReturnScreen) {
            "bee" -> "Bee"
            "advanced" -> "Advanced"
            "review-source" -> "Source review"
            "detail" -> "Recording"
            else -> "Recordings"
        }
        "review-source" -> "Advanced"
        "daily-review" -> "Recording"
        else -> "Recordings"
    }
    val beeSelected = screen == "bee" || screen == "settings" && settingsReturnScreen == "bee"
    BackHandler(enabled = screen != "recordings", onBack = navigateBack)

    BeeholderTheme {
        Surface(modifier = modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            BoxWithConstraints(Modifier.fillMaxSize().safeDrawingPadding().imePadding()) {
                // Measure the allocated page after system/IME insets, not the physical device.
                val scrollingHeader = maxHeight < 600.dp
                val header: @Composable () -> Unit = {
                    AppHeader(
                        topLevel = screen == "recordings" || screen == "bee",
                        backTarget = backTarget,
                        beeSelected = beeSelected,
                        onBack = navigateBack,
                        onRecordings = navigateHome,
                        onBee = openBee,
                        onSettings = openSettings,
                        onAdvanced = { screen = "advanced" },
                    )
                    if (state.synthetic) {
                        Notice("Synthetic data · no device, receiver or real recordings", "synthetic-banner")
                    }
                    state.notice?.let { Notice(it, "controller-notice", announce = true) }
                }
                val pageHeader = if (scrollingHeader) header else null
                // Pages keep one composition location when the header moves between pinned and scrolling.
                Column {
                    if (!scrollingHeader) header()
                    when (screen) {
                        "bee" -> BeeScreen(state.capture, state.connection, state.settings, controller::dispatch, pageHeader)
                        "settings" -> SettingsScreen(state.settings, controller::dispatch, onImportReadAccessFile, state.review, onImportReviewAccessFile, state.retention, pageHeader, onImportDeviceKeyFile)
                        "advanced" -> ReviewWorkspace(state.review, { controller.dispatch(BeeholderAction.Review(it)) },
                            onSettings = openSettings, importContextFile = onImportContextFile, importWatchFile = onImportWatchFile,
                            presentWatchSource = { id ->
                                presentedReviewId = id
                                presentedReviewAuthority = state.review.authorityKey
                                controller.dispatch(BeeholderAction.Review(ReviewAction.PresentWatchSource(id)))
                                screen = "review-source"
                            }, header = pageHeader)
                        "daily-review" -> ReviewWorkspace(state.review, { controller.dispatch(BeeholderAction.Review(it)) },
                            onSettings = openSettings, importContextFile = null, importWatchFile = null,
                            presentWatchSource = {}, header = pageHeader, dailyReview = true, dailyRecordingId = selectedId?.removePrefix("host-"), initialSegmentIndex = dailySegmentIndex,
                            reviewAudio = state.recordings.firstOrNull { item ->
                                state.review.draft?.source?.let { item.matchesReview(it, state.review.origin) } == true
                            }, playReviewSegment = { source, position ->
                                state.recordings.firstOrNull { it.canPlaySegment(source, state.review.origin, position) }?.let { item ->
                                    controller.dispatch(BeeholderAction.PlayTranscriptSegment(item.id, source, requireNotNull(item.hostOrigin), position))
                                }
                            }, pauseReviewAudio = { controller.dispatch(BeeholderAction.Pause) })
                        "review-source" -> ReviewSourceScreen(state.review, presentedReviewId, presentedReviewAuthority,
                            acknowledgedPresentations, { key, action ->
                                acknowledgedPresentations = (acknowledgedPresentations + key).takeLast(100)
                                controller.dispatch(BeeholderAction.Review(action))
                            }, { controller.dispatch(BeeholderAction.Review(it)) }, header = pageHeader)
                        "detail" -> if (recording == null) {
                            Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                                pageHeader?.invoke()
                                Heading("Recording unavailable")
                                Text(if (selectedId?.startsWith("host-") == true) "This host source changed or its read access is unavailable. Your original audio and correction history are retained. Refresh selected recordings or renew read access in Settings."
                                    else "This recording is no longer in the phone library.")
                                Action("Back to recordings", onClick = navigateHome)
                            }
                        } else RecordingScreen(recording, state.player, controller::dispatch, pageHeader, state.review,
                            onReview = { source, index ->
                                dailySegmentIndex = index
                                controller.dispatch(BeeholderAction.Review(ReviewAction.SelectRecording(source.source.recordingId)))
                                screen = "daily-review"
                            }, onReviewSetup = openSettings)
                        else -> RecordingsScreen(state, libraryScroll, restoreFocusId, { restoreFocusId = null }, controller::dispatch, openBee, pageHeader) {
                            selectedId = it
                            controller.dispatch(BeeholderAction.OpenRecording(it))
                            screen = "detail"
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun AppHeader(
    topLevel: Boolean, backTarget: String, beeSelected: Boolean,
    onBack: () -> Unit, onRecordings: () -> Unit, onBee: () -> Unit,
    onSettings: () -> Unit, onAdvanced: () -> Unit,
) {
    Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp)) {
        FlowRow(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalArrangement = Arrangement.Center,
        ) {
            if (topLevel) {
                Column(Modifier.padding(vertical = 12.dp, horizontal = 4.dp)) {
                    Text("BEEHOLDER", style = MaterialTheme.typography.labelLarge)
                }
            } else TextButton(onClick = onBack, modifier = Modifier.heightIn(min = 48.dp).testTag("back-${backTarget.lowercase().replace(' ', '-')}")) {
                Text("← $backTarget")
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                TextButton(onClick = onAdvanced, modifier = Modifier.heightIn(min = 48.dp).testTag("open-advanced")) { Text("Advanced") }
                TextButton(onClick = onSettings, modifier = Modifier.heightIn(min = 48.dp).testTag("open-settings")) { Text("Settings") }
            }
        }
        Row(Modifier.fillMaxWidth().selectableGroup()) {
            SectionTab("Recordings", "nav-recordings", !beeSelected, onRecordings, Modifier.weight(1f))
            SectionTab("Bee", "nav-bee", beeSelected, onBee, Modifier.weight(1f))
        }
    }
}

@Composable
private fun SectionTab(label: String, tag: String, selected: Boolean, open: () -> Unit, modifier: Modifier) {
    Column(modifier) {
        Tab(selected = selected, onClick = open,
            modifier = Modifier.heightIn(min = 48.dp).testTag(tag),
            text = { Text(label, fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal) })
        // The underline and selected semantics distinguish the section without hue.
        HorizontalDivider(thickness = if (selected) 3.dp else 1.dp,
            color = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.outlineVariant)
    }
}

@Composable
private fun RecordingsScreen(
    state: BeeholderUiState,
    scroll: LazyListState,
    restoreFocusId: String?,
    focusRestored: () -> Unit,
    send: (BeeholderAction) -> Unit,
    openBee: () -> Unit,
    header: (@Composable () -> Unit)?,
    open: (String) -> Unit,
) {
    val returnFocus = remember { FocusRequester() }
    // Deliberate navigation restores the opener. Receipt updates never request focus.
    LaunchedEffect(restoreFocusId, header != null) {
        if (restoreFocusId != null) {
            val recordingIndex = state.recordings.indexOfFirst { it.id == restoreFocusId }
            if (recordingIndex >= 0) {
                val itemIndex = (if (header != null) 1 else 0) + 2 + (if (state.loading) 1 else 0) + recordingIndex + (if (recordingIndex > 0) 1 else 0)
                scroll.scrollToItem(itemIndex)
                withFrameNanos { }
                returnFocus.requestFocus()
            }
            focusRestored()
        }
    }
    // IDs, rather than status text, preserve row identity when durable receipts arrive.
    LazyColumn(
        modifier = Modifier.fillMaxSize().testTag("recordings-list"),
        state = scroll,
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        if (header != null) item(key = "app-header") { header() }
        item(key = "heading") {
          Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Heading("Recordings", large = true)
                TextButton(onClick = { send(BeeholderAction.Refresh) }, modifier = Modifier.heightIn(min = 48.dp).testTag("refresh-library")) { Text("Refresh library") }
            }
            val selectedTranscripts = state.recordings.filter { it.hostSource }.take(3)
            if (selectedTranscripts.isNotEmpty() || state.settings.canRefreshRead) Panel {
                Heading("Transcript review")
                Text("Selected recordings on your Mac · choose one to read and review", style = MaterialTheme.typography.bodySmall)
                if (state.settings.canRefreshRead) Action("Refresh selected transcripts", "refresh-daily-transcripts", !state.loading,
                    outlined = true, onClick = { send(BeeholderAction.RefreshReadAccess) })
                if (selectedTranscripts.isEmpty()) Text("Refresh to load your enrolled recordings. Opening the app does not fetch transcript text.", style = MaterialTheme.typography.bodySmall)
                selectedTranscripts.forEach { recording ->
                    Action("Open transcript · ${recording.dateLabel}", "open-daily-${recording.id}", outlined = true,
                        onClick = { open(recording.id) })
                }
            }
          }
        }
        item(key = "device-summary") {
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween,
                verticalArrangement = Arrangement.Center) {
                Column {
                    Text(state.capture.hardware.label(), style = MaterialTheme.typography.bodyMedium,
                        modifier = Modifier.testTag("library-hardware-status"))
                    Text("Delivery: ${state.connection.delivery}", style = MaterialTheme.typography.bodySmall)
                }
                TextButton(onClick = openBee, modifier = Modifier.heightIn(min = 48.dp).testTag("open-bee")) {
                    Text("Open Bee")
                }
            }
        }
        if (state.loading) item(key = "loading") {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Reading the encrypted phone library…")
                LinearProgressIndicator(Modifier.fillMaxWidth().semantics { contentDescription = "Loading phone recordings" })
            }
        }
        val latest = state.recordings.firstOrNull()
        if (latest == null && !state.loading) item(key = "empty") {
            Panel {
                Heading("No recordings loaded on this phone")
                Text("Saved phone audio appears independently of transcripts and summaries. Open Bee to check the microphone and connection before recording.")
                Text("No phone recording is confirmed in this list yet.", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Text("Older uploads may already be on your Mac. Open Settings → Read access to your Mac to import reviewed access and refresh selected recordings.")
            }
        }
        if (latest != null) item(key = latest.id) {
            RecordingCard(latest, state.player, true, send, open, if (latest.id == restoreFocusId) returnFocus else null)
        }
        if (state.recordings.size > 1) item(key = "earlier-heading") { Heading("Earlier recordings") }
        items(state.recordings.drop(1), key = { it.id }) { item ->
            RecordingCard(item, state.player, false, send, open, if (item.id == restoreFocusId) returnFocus else null)
        }
        item(key = "audio-first-note") {
            Text("Audio first. Text can arrive later.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun BeeScreen(capture: CaptureStatus, link: ConnectionStatus, settings: SettingsStatus, send: (BeeholderAction) -> Unit, header: (@Composable () -> Unit)? = null) {
    var diagnosticsOpen by rememberSaveable { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp).testTag("bee-screen"),
        verticalArrangement = Arrangement.spacedBy(16.dp)) {
        header?.invoke()
        Heading("Bee", large = true)
        Text("Connection and microphone controls", style = MaterialTheme.typography.bodyMedium)
        CapturePanel(capture, link, send)
        Panel {
            Heading("Pairing & device key")
            Text(settings.diagnostics.firstOrNull { it.label == "Provisioning" }?.value ?: "Device key status unavailable")
            Text("Connect uses the Bee already configured on this phone. New pairing and device-key setup are not available here yet.",
                style = MaterialTheme.typography.bodySmall)
        }
        Panel {
            Heading("Wake listening")
            Text(settings.wakeDetail)
            Text("Disabled", fontWeight = FontWeight.SemiBold)
        }
        Panel {
            Action(if (diagnosticsOpen) "Hide diagnostics" else "Show diagnostics", "toggle-diagnostics", outlined = true,
                onClick = { diagnosticsOpen = !diagnosticsOpen })
            if (diagnosticsOpen) {
                Text("Content-free connection and storage evidence", style = MaterialTheme.typography.bodySmall)
                if (settings.diagnostics.isEmpty()) Text("No diagnostic evidence available.")
                settings.diagnostics.forEach { item ->
                    Column {
                        Text(item.label, style = MaterialTheme.typography.labelLarge)
                        Text(item.value, style = MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
    }
}

@Composable
private fun CapturePanel(capture: CaptureStatus, link: ConnectionStatus, send: (BeeholderAction) -> Unit) {
    var detailsOpen by rememberSaveable { mutableStateOf(false) }
    Panel(compact = true) {
        Text(
            capture.hardware.label(),
            style = MaterialTheme.typography.titleMedium,
            fontWeight = FontWeight.SemiBold,
            modifier = Modifier.testTag("hardware-status").semantics { liveRegion = LiveRegionMode.Polite },
        )
        capture.pending?.let {
            Text(if (it == CaptureRequest.RECORD) "Record requested · waiting for confirmation" else "Mute requested · waiting for confirmation", modifier = Modifier.testTag("capture-pending"))
        }
        capture.error?.let { ErrorText(it) }
        Text("Bee: ${link.link.label()}", style = MaterialTheme.typography.bodySmall, modifier = Modifier.testTag("connection-status"))
        // Connection problems and delivery recourse stay visible when details are collapsed.
        Text(link.evidence, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text("Delivery: ${link.delivery}", style = MaterialTheme.typography.bodySmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Action("Record", "record-control", capture.canRecord, compact = true, onClick = { send(BeeholderAction.Record) })
            Action("Mute", "mute-control", capture.canMute, outlined = true, compact = true, onClick = { send(BeeholderAction.Mute) })
            Action("Connect", "connect-control", link.canConnect, outlined = true, compact = true, onClick = { send(BeeholderAction.Connect) })
            Action("Disconnect", "disconnect-control", link.canDisconnect, outlined = true, compact = true, onClick = { send(BeeholderAction.Disconnect) })
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (capture.canFinishShortNote) {
                Action("Finish short note", "finish-short-note", outlined = true, compact = true,
                    onClick = { send(BeeholderAction.ToggleShortNote) })
            } else {
                Action("Start short note", "start-short-note", capture.canStartShortNote, outlined = true, compact = true,
                    onClick = { send(BeeholderAction.ToggleShortNote) })
            }
        }
        Text("Short notes end after the selected limit. Notes shorter than one second are not kept. They save audio and do not run external actions.", style = MaterialTheme.typography.bodySmall)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            TextButton(onClick = { detailsOpen = !detailsOpen }, modifier = Modifier.heightIn(min = 48.dp).testTag("toggle-device-details")) {
                Text(if (detailsOpen) "Hide device details" else "Device details")
            }
            if (link.canRetryDelivery) Action("Retry delivery", "retry-delivery", outlined = true, compact = true, onClick = { send(BeeholderAction.RetryDelivery) })
        }
        if (detailsOpen) {
            Text(capture.evidence, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if(com.lukesteuber.beeholder.BuildConfig.DEBUG) {
                Heading("Muted-start experiment")
                Text("An explicitly selected connection test: request mute, prepare encrypted audio, then verify mute. Its effect on the physical button is unverified. Keep Bee in view.",
                    style=MaterialTheme.typography.bodySmall)
                if(link.mutedPreparationExperiment)Text("Experimental connection active",fontWeight=FontWeight.SemiBold)
                Action("Experimental muted Connect","connect-muted-experiment",link.canConnect,outlined=true,
                    onClick={send(BeeholderAction.ConnectMutedInitializationExperiment)})
                if(!link.canConnect && link.canDisconnect)Text("Disconnect before starting another connection test.",style=MaterialTheme.typography.bodySmall)
            }
        }
    }
}

@Composable
private fun RecordingCard(item: RecordingItem, player: PlayerStatus, latest: Boolean, send: (BeeholderAction) -> Unit, open: (String) -> Unit, returnFocus: FocusRequester? = null) {
    Panel(emphasized = latest) {
        if (latest) Text("LATEST RECORDING", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
        if (item.hostSource) Text("From your Mac · separate read access", style = MaterialTheme.typography.labelMedium)
        Text(item.title, style = MaterialTheme.typography.titleLarge, modifier = Modifier.semantics { heading() })
        Text("${item.dateLabel} · ${if (item.durationMs > 0) formatDuration(item.durationMs) else "Duration not yet verified"}", style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        item.warnings.firstOrNull()?.let { Warning(it) }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val playing = player.recordingId == item.id && player.state == PlayerState.PLAYING
            Action(
                if (playing) "Pause ${if (latest) "latest recording" else item.title}" else "Play ${if (latest) "latest recording" else item.title}",
                "play-${item.id}", item.canPlay || playing,
                onClick = { send(if (playing) BeeholderAction.Pause else BeeholderAction.Play(item.id)) },
            )
            Action("Open ${item.title}", "open-${item.id}", outlined = true,
                modifier = if (returnFocus != null) Modifier.focusRequester(returnFocus) else Modifier,
                onClick = { open(item.id) })
            if (item.hostSource) HostDownloadAction(item, send)
        }
        item.downloadProgress?.let { Text("Download: $it", style = MaterialTheme.typography.bodyMedium, modifier = Modifier.testTag("download-progress-${item.id}")) }
        EvidenceLine(item.storageLabel(), symbolFor(item.phoneSave), item.phoneDetail)
        SourceReceiptLine(item)
        EvidenceLine(item.audio.label(), if (item.canPlay) "▶" else "—", item.audioDetail)
        Text("Transcript: ${item.transcript.state.label()} · Summary: ${item.summary.state.label()}", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun RecordingScreen(item: RecordingItem, player: PlayerStatus, send: (BeeholderAction) -> Unit, header: (@Composable () -> Unit)? = null,
    review: ReviewUiState = ReviewUiState(), onReview: (ReviewRecording, Int) -> Unit = { _, _ -> }, onReviewSetup: () -> Unit = {}) {
    var deleteOpen by rememberSaveable(item.id) { mutableStateOf(false) }
    LazyColumn(
        Modifier.fillMaxSize().testTag("recording-detail"), contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        if (header != null) item(key = "app-header") { header() }
        item(key = "title") {
            Text(item.dateLabel, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold,
                modifier = Modifier.testTag("detail-recording-date").semantics { heading() })
            if (item.hostSource && item.title != item.dateLabel) Text(item.title, style = MaterialTheme.typography.titleMedium)
            Text("Source ID · ${item.id.removePrefix("host-")}", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.testTag("detail-source-id"))
        }
        item(key = "player") { AudioPanel(item, player, send) }
        item(key = "evidence") {
            Panel {
                Heading(if (item.hostSource) "Host source & downloaded copy" else "Saved & received")
                EvidenceLine(item.storageLabel(), symbolFor(item.phoneSave), item.phoneDetail)
                SourceReceiptLine(item)
                Text(if (item.hostSource) "Downloaded host audio is separate from phone capture and its upload acknowledgements."
                    else "A complete receipt covers the audio saved by the phone. Known gaps remain part of the recording.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        item(key = "transcript") {
            if (item.transcriptSegments.isEmpty()) TextPanel("Transcript", item.transcript) {
                if (item.canLoadMoreTranscript) Action("Load more transcript", "load-more-transcript", onClick = {
                    send(BeeholderAction.LoadMoreTranscript(item.id))
                })
            }
            else Panel {
                Heading("Transcript")
                Text(item.transcript.detail)
                Text("Choose a timestamp to listen. Opening text does not start audio.", style = MaterialTheme.typography.bodySmall)
            }
            if (item.hostSource) {
                val reviewer = item.reviewSource(review)
                if (reviewer != null) Action("Review transcript & speakers", "daily-review-transcript", onClick = { onReview(reviewer, 0) })
                else {
                    Text("Corrections need separate reviewer access for this exact source. Saved audio remains available independently.", style = MaterialTheme.typography.bodySmall)
                    Action("Set up transcript review", "daily-review-setup", outlined = true, onClick = onReviewSetup)
                }
            }
        }
        items(item.transcriptSegments.size, key = { "transcript-segment-$it" }) { index ->
            val segment = item.transcriptSegments[index]
            val position = segmentPositionMs(segment)
            val source = item.transcriptSource
            Panel(compact = true) {
                Heading("Segment ${index + 1} · ${formatDuration(position ?: 0)}")
                Text(segment.speaker?.let { "Speaker: $it" } ?: "Speaker unknown", style = MaterialTheme.typography.labelLarge)
                androidx.compose.foundation.text.selection.SelectionContainer { Text(segment.text) }
                Action("Play segment ${index + 1} from ${formatDuration(position ?: 0)}", "play-transcript-$index",
                    source != null && position != null && item.canPlaySegment(source, item.hostOrigin, position), outlined = true,
                    onClick = { if (source != null && position != null && item.hostOrigin != null)
                        send(BeeholderAction.PlayTranscriptSegment(item.id, source, item.hostOrigin, position)) })
                if (!item.canPlay) Text("Download the matching audio above to listen to this segment.", style = MaterialTheme.typography.bodySmall)
                item.reviewSource(review)?.let { reviewer ->
                    Action("Correct words or speaker in segment ${index + 1}", "review-transcript-$index", outlined = true,
                        onClick = { onReview(reviewer, index) })
                }
            }
        }
        if (item.transcriptSegments.isNotEmpty() && item.canLoadMoreTranscript) item("transcript-paging") {
            Action("Load more transcript", "load-more-transcript", onClick = { send(BeeholderAction.LoadMoreTranscript(item.id)) })
        }
        item(key = "summary") { TextPanel("Summary", item.summary) }
        item(key = "bookmarks") {
            Panel {
                Heading("Bookmarks")
                if (item.bookmarks.isEmpty()) Text("No bookmarks yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                item.bookmarks.forEachIndexed { index, bookmark ->
                    Action("Play bookmark ${index + 1} at ${formatDuration(bookmark.positionMs)} · ${bookmark.label}", enabled = item.canPlay, outlined = true,
                        onClick = { send(BeeholderAction.Play(item.id, bookmark.positionMs)) })
                }
            }
        }
        item(key = "retention") {
            Panel {
                Heading("On this phone")
                Text(item.retentionLabel)
                Text(if (item.pinned) "Pinned · protected from automatic expiry" else "Not pinned", style = MaterialTheme.typography.bodySmall)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Action(if (item.pinned) "Unpin ${item.title}" else "Pin ${item.title}", "pin-recording", item.canPin, outlined = true,
                        onClick = { send(BeeholderAction.SetPinned(item.id, !item.pinned)) })
                    Action(if (item.hostSource) "Remove downloaded copy…" else "Delete phone copy…", "delete-recording", item.canDeleteLocal, outlined = true, onClick = { deleteOpen = true })
                }
                if (!item.canDeleteLocal) Text(if (item.hostSource) "Downloaded-copy removal is unavailable while its local state is unconfirmed."
                    else "Deletion is unavailable while capture, delivery or storage safety is unconfirmed.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    if (deleteOpen) AlertDialog(
        onDismissRequest = { deleteOpen = false },
        title = { Text(if (item.hostSource) "Remove downloaded copy?" else "Delete this phone copy?") },
        text = { Text(if (item.hostSource) "Remove this downloaded copy of ${item.title} from this phone. The source on your Mac and independently captured phone recordings are unchanged."
            else "${item.title} will no longer be available offline on this phone. This does not delete received copies on your Mac.") },
        confirmButton = {
            TextButton(onClick = { deleteOpen = false; send(BeeholderAction.DeleteLocalRecording(item.id)) }, enabled = item.canDeleteLocal, modifier = Modifier.heightIn(min = 48.dp).testTag("confirm-delete")) { Text(if (item.hostSource) "Remove downloaded copy" else "Delete phone copy") }
        },
        dismissButton = { TextButton(onClick = { deleteOpen = false }, modifier = Modifier.heightIn(min = 48.dp)) { Text("Keep recording") } },
    )
}

@Composable
private fun AudioPanel(item: RecordingItem, player: PlayerStatus, send: (BeeholderAction) -> Unit) {
    val active = player.recordingId == item.id
    val position = if (active) player.positionMs else item.resumePositionMs
    val duration = if (active && player.durationMs > 0) player.durationMs else item.durationMs
    var dragging by remember(item.id) { mutableStateOf(false) }
    var dragPosition by remember(item.id) { mutableLongStateOf(0) }
    val playing = active && player.state == PlayerState.PLAYING
    Panel(emphasized = true) {
        Heading("Audio")
        if (item.hostSource) Text("Host source · separate from phone capture", style = MaterialTheme.typography.labelLarge)
        EvidenceLine(item.audio.label(), if (item.canPlay) "▶" else "—", item.audioDetail)
        item.warnings.forEach { Warning(it) }
        if (item.hostSource) HostDownloadAction(item, send, tag = "detail-download")
        item.downloadProgress?.let { Text("Download: $it", modifier = Modifier.testTag("detail-download-progress")) }
        if (active && player.state == PlayerState.PREPARING) Text("Preparing playback…")
        if (active) player.error?.let { ErrorText(it) }
        Text("${formatDuration(if (dragging) dragPosition else position)} / ${if (duration > 0) formatDuration(duration) else "—"}", style = MaterialTheme.typography.headlineMedium, modifier = Modifier.testTag("playback-position"))
        if (duration <= 0) Text("Source duration is available after audio preparation.", style = MaterialTheme.typography.bodySmall)
        Slider(
            value = (if (dragging) dragPosition else position).coerceIn(0, duration.coerceAtLeast(1)).toFloat(),
            onValueChange = { dragging = true; dragPosition = it.toLong() },
            onValueChangeFinished = { send(BeeholderAction.Seek(item.id, dragPosition)); dragging = false },
            valueRange = 0f..duration.coerceAtLeast(1).toFloat(),
            enabled = item.canPlay && duration > 0,
            modifier = Modifier.heightIn(min = 48.dp).testTag("seek-slider").semantics {
                contentDescription = "Playback position for ${item.title}"
                stateDescription = "${formatDuration(if (dragging) dragPosition else position)} of ${if (duration > 0) formatDuration(duration) else "duration unverified"}"
            },
        )
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Action(if (playing) "Pause audio" else "Play audio", "detail-play", item.canPlay || playing,
                onClick = { send(if (playing) BeeholderAction.Pause else BeeholderAction.Play(item.id)) })
            Action("Back 10 seconds", "seek-back", item.canPlay && duration > 0, outlined = true,
                onClick = { send(BeeholderAction.Seek(item.id, seekPosition(position, -10_000, duration))) })
            Action("Forward 10 seconds", "seek-forward", item.canPlay && duration > 0, outlined = true,
                onClick = { send(BeeholderAction.Seek(item.id, seekPosition(position, 10_000, duration))) })
        }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (showResume(item.resumePositionMs, duration, active && (player.state == PlayerState.ENDED || position >= duration))) Action("Resume at ${formatDuration(item.resumePositionMs)}", "resume-audio", item.canPlay, outlined = true,
                onClick = { send(BeeholderAction.Play(item.id, item.resumePositionMs)) })
            Action("Bookmark ${formatDuration(position)}", "bookmark-position", item.canBookmark, outlined = true,
                onClick = { send(BeeholderAction.AddBookmark(item.id, position)) })
        }
        Text("Leaving this screen keeps playback and your place.", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun TextPanel(title: String, status: TextStatus, content: @Composable ColumnScope.() -> Unit = {}) {
    Panel {
        Heading(title)
        Text(status.state.label(), fontWeight = FontWeight.SemiBold)
        Text(status.detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        status.provenance?.let { Text(it, style = MaterialTheme.typography.labelMedium) }
        if (status.state == TextState.READY || status.state == TextState.STALE) status.text?.let {
            SelectionContainer { Text(it, style = MaterialTheme.typography.bodyLarge) }
        }
        content()
    }
}

@Composable
private fun SettingsScreen(settings: SettingsStatus, send: (BeeholderAction) -> Unit, importReadAccessFile: ((Boolean) -> Unit)?,
    review: ReviewUiState, importReviewAccessFile: ((Boolean) -> Unit)?, retention: RetentionUiState, header: (@Composable () -> Unit)? = null,
    importDeviceKeyFile: (() -> Unit)? = null) {
    var receiverUrl by rememberSaveable(settings.receiverUrl) { mutableStateOf(settings.receiverUrl) }
    // Secrets deliberately are not saveable, logged, echoed, or included in diagnostics.
    var collectorCredential by remember { mutableStateOf("") }
    var allowLoopbackUsb by rememberSaveable { mutableStateOf(false) }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(20.dp).testTag("settings-screen"),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        header?.invoke()
        Heading("Settings", large = true)
        Panel {
            Heading("Bee audio key")
            Text(when (settings.deviceKey) {
                DeviceKeyState.CHECKING -> "Checking the stored key…"
                DeviceKeyState.ENROLLED -> "Enrolled. Stored encrypted on this phone."
                DeviceKeyState.UNREADABLE -> "A stored key can't be read on this phone. It was kept, and import is off so it isn't replaced."
                DeviceKeyState.EMPTY -> "Not enrolled. Connect needs Bee's audio key."
            }, fontWeight = FontWeight.SemiBold)
            if (settings.deviceKey == DeviceKeyState.EMPTY) {
                Text("Pick the key file copied to this phone, then delete that file. Import works only before a key is enrolled, while Bee is disconnected. It never replaces a key.",
                    style = MaterialTheme.typography.bodySmall)
                Action("Import Bee audio key file…", "import-device-key", settings.canImportDeviceKey && importDeviceKeyFile != null,
                    onClick = { importDeviceKeyFile?.invoke() })
            }
        }
        ButtonActionsSettings(settings.buttonActions, settings.canConfigureButtonActions, send, settings.buttonActionsNeedSave)
        Panel {
            Heading("Receiver setup")
            Text(settings.receiver.label(), fontWeight = FontWeight.SemiBold)
            Text(settings.receiverDetail)
            OutlinedTextField(
                value = receiverUrl, onValueChange = { receiverUrl = it }, label = { Text("Receiver HTTPS address") },
                modifier = Modifier.fillMaxWidth().testTag("receiver-url"), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                singleLine = true,
            )
            OutlinedTextField(
                value = collectorCredential, onValueChange = { collectorCredential = it }, label = { Text("Collector credential") },
                modifier = Modifier.fillMaxWidth().testTag("collector-credential"), singleLine = true,
                visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                supportingText = { Text("Leave empty to keep the existing credential.") },
            )
            Action("Save receiver setup", "save-receiver", receiverUrl.isNotBlank(), onClick = {
                send(BeeholderAction.ConfigureReceiver(receiverUrl.trim(), collectorCredential))
                collectorCredential = ""
            })
        }
        Panel {
            Heading("Read access to your Mac")
            Text(settings.readAccess.label(), fontWeight = FontWeight.SemiBold)
            Text(settings.readAccessDetail)
            Text("In the owner console, use Send to Beeholder to review selected existing recordings, text fields, whole-audio access and expiry. Import that JSON enrollment file here.")
            Text("This is separate read access. Collector credentials are never used to read your library.", style = MaterialTheme.typography.bodySmall)
            Text("Revocation and expiry stop future server reads. A phone that is offline may retain cached copies until it reconnects or the copies are removed here.", style = MaterialTheme.typography.bodySmall)
            Row(
                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp).testTag("allow-usb-read-origin")
                    .toggleable(value = allowLoopbackUsb, enabled = settings.canEnrollRead, role = Role.Checkbox, onValueChange = { allowLoopbackUsb = it }),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Checkbox(checked = allowLoopbackUsb, onCheckedChange = null, enabled = settings.canEnrollRead)
                Text("USB localhost origin (development only)")
            }
            Text("For a deliberate USB localhost enrollment only. This choice applies to the file being imported and does not change collector delivery.", style = MaterialTheme.typography.bodySmall)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Action("Import Beeholder enrollment file…", "import-read-access", settings.canEnrollRead && importReadAccessFile != null, onClick = {
                    val allow = allowLoopbackUsb
                    allowLoopbackUsb = false
                    importReadAccessFile?.invoke(allow)
                })
                Action("Refresh selected host recordings", "refresh-read", settings.canRefreshRead, outlined = true, onClick = { send(BeeholderAction.RefreshReadAccess) })
                Action("Remove read access", "remove-read", settings.readAccess != AccessState.UNCONFIGURED,
                    outlined = true, onClick = { send(BeeholderAction.RevokeReadAccess) })
            }
        }
        ReviewAccessSettings(review, { send(BeeholderAction.Review(it)) }, importReviewAccessFile)
        Panel {
            Heading("Storage & retention")
            Text(settings.storageDetail)
            Text("Pin and deletion are available on each recording. Unacknowledged audio is protected from eviction.", style = MaterialTheme.typography.bodySmall)
        }
        RetentionSettings(retention) {send(BeeholderAction.Retention(it))}
        Spacer(Modifier.height(12.dp))
    }
}

@Composable
private fun HostDownloadAction(item: RecordingItem, send: (BeeholderAction) -> Unit, tag: String = "download-${item.id}") {
    Action(item.downloadActionLabel(), tag, item.canDownload && item.downloadProgress == null, outlined = true,
        onClick = { send(BeeholderAction.DownloadHostAudio(item.id)) })
}

@Composable
private fun SourceReceiptLine(item: RecordingItem) {
    EvidenceLine(item.receiptLabel(), if (item.hostSource) "→" else symbolFor(item.receipt),
        if (item.hostSource) "No phone-capture or upload acknowledgement is claimed for this host source." else item.receiptDetail)
}

@Composable
internal fun Panel(emphasized: Boolean = false, compact: Boolean = false, content: @Composable ColumnScope.() -> Unit) {
    Card(
        modifier = Modifier.fillMaxWidth().widthIn(max = 900.dp), shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(containerColor = if (emphasized) MaterialTheme.colorScheme.surfaceContainerLow else MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, if (emphasized) MaterialTheme.colorScheme.primary.copy(alpha = .45f) else MaterialTheme.colorScheme.outlineVariant),
    ) {
        Column(Modifier.padding(if (compact) 12.dp else 18.dp), verticalArrangement = Arrangement.spacedBy(if (compact) 6.dp else 12.dp), content = content)
    }
}

@Composable
internal fun Heading(text: String, large: Boolean = false) {
    Text(text, style = if (large) MaterialTheme.typography.headlineLarge else MaterialTheme.typography.titleMedium,
        fontWeight = FontWeight.SemiBold, modifier = Modifier.semantics { heading() })
}

@Composable
internal fun Action(label: String, tag: String? = null, enabled: Boolean = true, outlined: Boolean = false, modifier: Modifier = Modifier, compact: Boolean = false, onClick: () -> Unit) {
    var targetModifier = modifier.heightIn(min = 48.dp)
    if (tag != null) targetModifier = targetModifier.testTag(tag)
    val padding = if (compact) PaddingValues(horizontal = 12.dp, vertical = 8.dp) else PaddingValues(horizontal = 16.dp, vertical = 12.dp)
    if (outlined) OutlinedButton(onClick, modifier = targetModifier, enabled = enabled, contentPadding = padding) {
        Text(label)
    } else Button(onClick, modifier = targetModifier, enabled = enabled, contentPadding = padding) {
        Text(label)
    }
}

@Composable
private fun EvidenceLine(label: String, symbol: String, detail: String) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(symbol, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.primary, modifier = Modifier.clearAndSetSemantics { })
        Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(label, style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.Medium)
            if (detail.isNotBlank() && detail != label) Text(detail, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
internal fun Warning(text: String) {
    Surface(color = MaterialTheme.colorScheme.secondaryContainer, shape = RoundedCornerShape(10.dp)) {
        Text("! $text", Modifier.fillMaxWidth().padding(12.dp), color = MaterialTheme.colorScheme.onSecondaryContainer, style = MaterialTheme.typography.bodyMedium)
    }
}

@Composable
internal fun ErrorText(text: String) {
    Text("Attention: $text", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodyMedium)
}

@Composable
private fun Notice(text: String, tag: String, announce: Boolean = false) {
    var modifier = Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 8.dp).testTag(tag)
    if (announce) modifier = modifier.semantics { liveRegion = LiveRegionMode.Polite }
    Surface(color = MaterialTheme.colorScheme.secondaryContainer) {
        Text(text, modifier.padding(10.dp), color = MaterialTheme.colorScheme.onSecondaryContainer, style = MaterialTheme.typography.bodySmall)
    }
}

private fun symbolFor(state: PhoneSaveState) = when (state) {
    PhoneSaveState.SAVED -> "✓"
    PhoneSaveState.INTERRUPTED, PhoneSaveState.FAILED -> "!"
    PhoneSaveState.SAVING -> "…"
    PhoneSaveState.UNKNOWN -> "?"
}

private fun symbolFor(state: ReceiptState) = when (state) {
    ReceiptState.COMPLETE -> "✓"
    ReceiptState.PARTIAL -> "◐"
    ReceiptState.FAILED -> "!"
    ReceiptState.HOST_REMOVED -> "!"
    ReceiptState.SENDING -> "…"
    ReceiptState.UNKNOWN -> "?"
    ReceiptState.WAITING -> "—"
}
