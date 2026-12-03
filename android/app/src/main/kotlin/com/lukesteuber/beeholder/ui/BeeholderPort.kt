package com.lukesteuber.beeholder.ui

import kotlinx.coroutines.flow.StateFlow
import com.lukesteuber.beeholder.collector.ButtonConfiguration

/** App-owned presentation boundary. Only the controller supplies observed state. */
interface BeeholderController {
    val state: StateFlow<BeeholderUiState>
    fun dispatch(action: BeeholderAction)
}

data class BeeholderUiState(
    val capture: CaptureStatus = CaptureStatus(),
    val connection: ConnectionStatus = ConnectionStatus(),
    val recordings: List<RecordingItem> = emptyList(),
    val player: PlayerStatus = PlayerStatus(),
    val settings: SettingsStatus = SettingsStatus(),
    val notice: String? = null,
    val loading: Boolean = true,
    /** Must remain false in the production controller. Fixtures live in debug source only. */
    val synthetic: Boolean = false,
    val review: ReviewUiState = ReviewUiState(),
    val retention: RetentionUiState = RetentionUiState(),
)

enum class HardwareState { UNKNOWN, MUTED, RECORDING }
enum class CaptureRequest { RECORD, MUTE }
data class CaptureStatus(
    val hardware: HardwareState = HardwareState.UNKNOWN,
    val pending: CaptureRequest? = null,
    val evidence: String = "No fresh microphone confirmation",
    val canRecord: Boolean = false,
    val canMute: Boolean = false,
    val error: String? = null,
    val canStartShortNote: Boolean = false,
    val canFinishShortNote: Boolean = false,
)

enum class LinkState { UNKNOWN, DISCONNECTED, CONNECTING, CONNECTED, DISCONNECTING }
data class ConnectionStatus(
    val link: LinkState = LinkState.UNKNOWN,
    val evidence: String = "Device connection unconfirmed",
    val delivery: String = "Receiver connection unconfirmed",
    val canConnect: Boolean = false,
    val canDisconnect: Boolean = false,
    val canRetryDelivery: Boolean = false,
    val mutedPreparationExperiment: Boolean = false,
)

enum class PhoneSaveState { UNKNOWN, SAVING, SAVED, INTERRUPTED, FAILED }
enum class ReceiptState { UNKNOWN, WAITING, SENDING, PARTIAL, COMPLETE, FAILED, HOST_REMOVED }
enum class AudioState { UNAVAILABLE, RAW_AVAILABLE, PREPARING, OFFLINE, WITH_GAPS, HOST_ONLY, FAILED, TIMING_INCOMPLETE }
enum class TextState { UNKNOWN, NOT_REQUESTED, WAITING, RUNNING, READY, FAILED, NO_SPEECH, STALE }

data class RecordingItem(
    val id: String,
    val title: String,
    val dateLabel: String,
    val durationMs: Long = 0,
    val phoneSave: PhoneSaveState = PhoneSaveState.UNKNOWN,
    val phoneDetail: String = "Phone save unconfirmed",
    val receipt: ReceiptState = ReceiptState.UNKNOWN,
    val receiptDetail: String = "No durable receipt from your Mac",
    val audio: AudioState = AudioState.UNAVAILABLE,
    val audioDetail: String = "Audio availability unconfirmed",
    val transcript: TextStatus = TextStatus(),
    val summary: TextStatus = TextStatus(),
    val warnings: List<String> = emptyList(),
    val bookmarks: List<BookmarkItem> = emptyList(),
    val resumePositionMs: Long = 0,
    val pinned: Boolean = false,
    val retentionLabel: String = "No automatic expiry configured",
    val canPlay: Boolean = false,
    /** False for unacknowledged audio, active capture, or uncertain retention references. */
    val canDeleteLocal: Boolean = false,
    val canPin: Boolean = false,
    val canBookmark: Boolean = false,
    /** Host records and their derived downloads never claim phone capture or a delivery receipt. */
    val hostSource: Boolean = false,
    val canDownload: Boolean = false,
    val downloadProgress: String? = null,
    val canLoadMoreTranscript: Boolean = false,
    /** Timed text is bound to this exact independently enrolled host source. */
    val transcriptSource: ReviewSource? = null,
    val hostOrigin: String? = null,
    val transcriptSegments: List<ReviewSegment> = emptyList(),
)

data class TextStatus(
    val state: TextState = TextState.UNKNOWN,
    val detail: String = "Processing state not loaded",
    val text: String? = null,
    /** For summaries: identify extractive or model generated material explicitly. */
    val provenance: String? = null,
)
data class BookmarkItem(val id: String, val positionMs: Long, val label: String)
enum class PlayerState { IDLE, PREPARING, PLAYING, PAUSED, ENDED, FAILED }
data class PlayerStatus(
    val recordingId: String? = null,
    val state: PlayerState = PlayerState.IDLE,
    val positionMs: Long = 0,
    val durationMs: Long = 0,
    val error: String? = null,
)

enum class AccessState { UNCONFIGURED, CHECKING, READY, DENIED, REVOKED, UNAVAILABLE }
enum class DeviceKeyState { CHECKING, ENROLLED, UNREADABLE, EMPTY }
/** Until the stored slot has been read, say so rather than guessing either way. */
fun deviceKeyState(loaded: Boolean, readable: Boolean, slotOccupied: Boolean): DeviceKeyState = when {
    !loaded -> DeviceKeyState.CHECKING
    readable -> DeviceKeyState.ENROLLED
    slotOccupied -> DeviceKeyState.UNREADABLE
    else -> DeviceKeyState.EMPTY
}
data class SettingsStatus(
    /** Bee's audio key slot. Import only fills an EMPTY slot; an UNREADABLE key is kept, never replaced. */
    val deviceKey: DeviceKeyState = DeviceKeyState.CHECKING,
    val canImportDeviceKey: Boolean = false,
    val receiverUrl: String = "",
    val receiver: AccessState = AccessState.UNCONFIGURED,
    val receiverDetail: String = "Set up a receiver for delivery",
    val readAccess: AccessState = AccessState.UNCONFIGURED,
    val readAccessDetail: String = "Separate read enrollment required for history on your Mac",
    val canEnrollRead:Boolean = true,
    val storageDetail: String = "Storage status unavailable",
    val retentionDetail: String = "Retained on phone; no automatic expiry configured",
    val wakeDetail: String = "Unavailable: wake model did not pass its quality gate",
    val diagnostics: List<DiagnosticItem> = emptyList(),
    val advanced: List<AdvancedFeature> = defaultAdvancedFeatures,
    val canRefreshRead: Boolean = false,
    val buttonActions: ButtonConfiguration = ButtonConfiguration(),
    val canConfigureButtonActions: Boolean = false,
    val buttonActionsNeedSave: Boolean = false,
)
data class DiagnosticItem(val label: String, val value: String)
data class AdvancedFeature(val title: String, val detail: String, val available: Boolean = false)
val defaultAdvancedFeatures = listOf(
    AdvancedFeature("Review & corrections", "Native review authority is not integrated. Existing reviewed workflow remains separate."),
    AdvancedFeature("Version history", "Native read-only history is not integrated."),
    AdvancedFeature("Recall & context", "Native context preview is not integrated. Generated recall remains disabled by its quality gate."),
    AdvancedFeature("Access & sharing", "Native scoped access review is not integrated. No grant is created here."),
    AdvancedFeature("Watch handoffs", "Native watch source review is not integrated."),
)

/** Requests are intentions, never acknowledgements. The controller validates every action. */
sealed interface BeeholderAction {
    data object Record : BeeholderAction
    data object Mute : BeeholderAction
    data object ToggleShortNote : BeeholderAction
    data class SaveButtonActions(val configuration: ButtonConfiguration) : BeeholderAction
    data object Connect : BeeholderAction
    data object ConnectMutedInitializationExperiment : BeeholderAction
    data object Disconnect : BeeholderAction
    data object RetryDelivery : BeeholderAction
    data object Refresh : BeeholderAction
    data class Play(val recordingId: String, val positionMs: Long? = null) : BeeholderAction
    data class PlayTranscriptSegment(val recordingId: String, val source: ReviewSource, val origin: String, val positionMs: Long) : BeeholderAction
    data object Pause : BeeholderAction
    data class Seek(val recordingId: String, val positionMs: Long) : BeeholderAction
    data class AddBookmark(val recordingId: String, val positionMs: Long) : BeeholderAction
    data class SetPinned(val recordingId: String, val pinned: Boolean) : BeeholderAction
    data class DeleteLocalRecording(val recordingId: String) : BeeholderAction
    data class ImportDeviceKey(val uri: String) : BeeholderAction
    data class ConfigureReceiver(val url: String, val collectorCredential: String) : BeeholderAction
    data class EnrollReadAccess(val credential: String, val allowLoopbackUsb: Boolean = false) : BeeholderAction
    data class ImportReadAccess(val uri: String, val allowLoopbackUsb: Boolean = false) : BeeholderAction
    data object RefreshReadAccess : BeeholderAction
    data class OpenRecording(val recordingId: String) : BeeholderAction
    data class DownloadHostAudio(val recordingId: String) : BeeholderAction
    data class LoadMoreTranscript(val recordingId: String) : BeeholderAction
    data object RevokeReadAccess : BeeholderAction
    data class OpenAdvanced(val title: String) : BeeholderAction
    data class Review(val action: ReviewAction) : BeeholderAction
    data class Retention(val action: RetentionAction) : BeeholderAction
}
