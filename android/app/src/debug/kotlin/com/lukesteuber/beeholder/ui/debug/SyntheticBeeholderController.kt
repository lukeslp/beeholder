package com.lukesteuber.beeholder.ui.debug

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import com.lukesteuber.beeholder.ui.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update

/** Debug-only visual/input fixture. It performs no I/O and never resolves real app state. */
class BeeholderFixtureActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val controller = SyntheticBeeholderController(intent.getStringExtra("scenario") ?: "default")
        setContent { BeeholderApp(controller) }
    }
}

class SyntheticBeeholderController(scenario: String = "default") : BeeholderController {
    private val mutableState = MutableStateFlow(fixtureState(scenario))
    override val state: StateFlow<BeeholderUiState> = mutableState
    val actions = mutableListOf<BeeholderAction>()

    override fun dispatch(action: BeeholderAction) {
        actions += action
        when (action) {
            is BeeholderAction.SaveButtonActions -> mutableState.update { it.copy(
                settings = it.settings.copy(buttonActions = action.configuration),
                notice = "Synthetic button actions saved in fixture memory",
            ) }
            BeeholderAction.ToggleShortNote -> mutableState.update { it.copy(
                capture = it.capture.copy(canStartShortNote = it.capture.canFinishShortNote,
                    canFinishShortNote = !it.capture.canFinishShortNote),
                notice = "Synthetic short-note request; microphone confirmation has not changed",
            ) }
            is BeeholderAction.Review -> mutableState.update { it.copy(review = SyntheticReviewFixture.reduce(it.review, action.action)) }
            BeeholderAction.Record -> mutableState.update { it.copy(
                capture = it.capture.copy(pending = CaptureRequest.RECORD, canRecord = false, canMute = true),
                notice = "Synthetic Record request · microphone confirmation has not changed",
            ) }
            BeeholderAction.Mute -> mutableState.update { it.copy(
                capture = it.capture.copy(pending = CaptureRequest.MUTE, canRecord = false, canMute = true),
                notice = "Synthetic Mute request · microphone confirmation has not changed",
            ) }
            BeeholderAction.Connect -> mutableState.update { it.copy(
                connection = it.connection.copy(link = LinkState.CONNECTING),
                notice = "Synthetic Connect request · no Bluetooth connection is made",
            ) }
            BeeholderAction.Disconnect -> mutableState.update { it.copy(
                connection = it.connection.copy(link = LinkState.DISCONNECTING),
                notice = "Synthetic Disconnect request · no device state is inferred",
            ) }
            is BeeholderAction.Play -> mutableState.update { current ->
                val recording = current.recordings.firstOrNull { it.id == action.recordingId } ?: return@update current
                current.copy(player = PlayerStatus(recording.id, PlayerState.PLAYING,
                    action.positionMs ?: recording.resumePositionMs, recording.durationMs),
                    notice = "Synthetic player controls only · this fixture produces no sound")
            }
            BeeholderAction.Pause -> mutableState.update { it.copy(player = it.player.copy(state = PlayerState.PAUSED), notice = "Synthetic player paused") }
            is BeeholderAction.Seek -> mutableState.update { current ->
                val recording = current.recordings.firstOrNull { it.id == action.recordingId } ?: return@update current
                current.copy(player = current.player.copy(recordingId = recording.id,
                    positionMs = action.positionMs.coerceIn(0, recording.durationMs), durationMs = recording.durationMs),
                    notice = "Synthetic seek request received")
            }
            is BeeholderAction.AddBookmark -> mutableState.update { current -> current.copy(
                recordings = current.recordings.map { if (it.id == action.recordingId) it.copy(
                    bookmarks = it.bookmarks + BookmarkItem("fixture-${it.bookmarks.size}", action.positionMs, "Synthetic bookmark"),
                ) else it }, notice = "Synthetic bookmark saved in fixture memory",
            ) }
            is BeeholderAction.SetPinned -> mutableState.update { current -> current.copy(
                recordings = current.recordings.map { if (it.id == action.recordingId) it.copy(pinned = action.pinned) else it },
                notice = "Synthetic pin updated in fixture memory",
            ) }
            is BeeholderAction.DeleteLocalRecording -> mutableState.update { current -> current.copy(
                recordings = current.recordings.filterNot { it.id == action.recordingId && it.canDeleteLocal },
                notice = "Synthetic phone copy removed from fixture memory",
            ) }
            // Receiver, enrollment, refresh and delivery never touch production dependencies.
            else -> mutableState.update { it.copy(notice = "Synthetic request received · no receiver, credentials or library are changed") }
        }
    }

    /** A test can deliver a receipt while focus stays on an existing keyed row. */
    fun receiveForTest(recordingId: String) {
        mutableState.update { current -> current.copy(recordings = current.recordings.map {
            if (it.id == recordingId) it.copy(receipt = ReceiptState.COMPLETE,
                receiptDetail = "Synthetic exact ranges and final marker durably acknowledged") else it
        }) }
    }
    fun updateReviewForTest(change: (ReviewUiState) -> ReviewUiState) {
        mutableState.update { it.copy(review = change(it.review)) }
    }
}

private fun fixtureState(scenario: String): BeeholderUiState {
    val latest = RecordingItem(
        id = "demo-garden", title = "Garden walk", dateLabel = "Today · 09:42 · synthetic", durationMs = 153_000,
        phoneSave = PhoneSaveState.SAVED, phoneDetail = "2:33 retained in the synthetic phone library",
        receipt = ReceiptState.WAITING, receiptDetail = "Synthetic receiver is offline; phone copy retained",
        audio = AudioState.OFFLINE, audioDetail = "Synthetic controls only · no audio is decoded or played",
        transcript = TextStatus(TextState.WAITING, "Audio can be reviewed before text is ready"),
        summary = TextStatus(TextState.NOT_REQUESTED, "No summary requested"),
        resumePositionMs = 24_000, canPlay = true, canPin = true, canBookmark = true,
    )
    val earlier = RecordingItem(
        id = "demo-seeds", title = "Seed packet reminder", dateLabel = "Yesterday · 16:18 · synthetic", durationMs = 41_000,
        phoneSave = PhoneSaveState.SAVED, phoneDetail = "0:41 retained in the synthetic phone library",
        receipt = ReceiptState.COMPLETE, receiptDetail = "Synthetic exact ranges and final marker durably acknowledged",
        audio = AudioState.OFFLINE, audioDetail = "Synthetic controls only · no sound",
        transcript = TextStatus(TextState.READY, "Synthetic transcript", "Bring the seed packets to the garden."),
        summary = TextStatus(TextState.READY, "Synthetic example", "Bring seed packets.", "Extractive example · not a model-generated summary"),
        canPlay = true, canDeleteLocal = true, canPin = true, canBookmark = true,
    )
    val records = when (scenario) {
        "daily-review" -> listOf(earlier.copy(id="host-demo-seeds", hostSource=true, hostOrigin="https://synthetic.invalid",
            transcriptSource=ReviewSource("demo-seeds", "a".repeat(64), "b".repeat(64)),
            transcriptSegments=listOf(ReviewSegment(0.0,7.0,"Bring the seed packets.","speaker-1"), ReviewSegment(8.0,12.0,"Meet by the gate.",null))))
        "empty" -> emptyList()
        "interrupted" -> listOf(latest.copy(phoneSave = PhoneSaveState.INTERRUPTED, audio = AudioState.WITH_GAPS,
            warnings = listOf("Interrupted recording · retained prefix only", "Missing audio duration is unknown")), earlier)
        "storage-failure" -> listOf(latest.copy(phoneSave = PhoneSaveState.FAILED,
            phoneDetail = "Synthetic storage write failed; successful save is not confirmed", canPlay = false,
            audio = AudioState.FAILED, audioDetail = "Raw source is retained for recovery", warnings = listOf("Storage needs attention")), earlier)
        "host" -> listOf(earlier.copy(id="host-demo-garden",title="Your Mac · Garden walk",hostSource=true,
            phoneDetail="Downloaded host copy · encrypted on this phone",receipt=ReceiptState.UNKNOWN,
            receiptDetail="Host copy; historical phone capture/delivery receipt unavailable",canPin=false,canBookmark=false,canDownload=true,
            retentionLabel="Available until read access expires or is removed; remote revocation is learned on reconnect"),
            earlier.copy(id="host-demo-seeds",title="Your Mac · Seed packet reminder",hostSource=true,
                phoneSave=PhoneSaveState.UNKNOWN,phoneDetail="Host source; audio has not been downloaded",receipt=ReceiptState.UNKNOWN,
                receiptDetail="Host copy; historical phone capture/delivery receipt unavailable",audio=AudioState.HOST_ONLY,
                audioDetail="Download deliberately for offline listening",canPlay=false,canDeleteLocal=false,canPin=false,canBookmark=false,canDownload=true))
        else -> listOf(latest, earlier)
    }
    return BeeholderUiState(
        capture = CaptureStatus(HardwareState.UNKNOWN, evidence = "Synthetic fixture has no microphone observation", canRecord = true, canMute = true, canStartShortNote = true),
        connection = ConnectionStatus(LinkState.UNKNOWN, evidence = "Synthetic fixture has no device connection", delivery = "Synthetic receiver offline", canConnect = true, canDisconnect = true, canRetryDelivery = true),
        recordings = records, settings = SettingsStatus(storageDetail = "Synthetic library · 2 recordings · no real files", canConfigureButtonActions = true,
            diagnostics = listOf(DiagnosticItem("Fixture", "No BLE, receiver, Keystore or owner data"), DiagnosticItem("Scenario", scenario))),
        loading = false, synthetic = true, review = if (scenario in setOf("review", "daily-review")) SyntheticReviewFixture.state() else ReviewUiState(),
    )
}
