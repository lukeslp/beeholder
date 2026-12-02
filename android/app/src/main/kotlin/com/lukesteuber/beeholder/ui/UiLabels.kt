package com.lukesteuber.beeholder.ui

/** Labels are separate so evidence wording can be checked without a device. */
internal fun HardwareState.label() = when (this) {
    HardwareState.UNKNOWN -> "Microphone unconfirmed"
    HardwareState.MUTED -> "Muted · confirmed"
    HardwareState.RECORDING -> "Recording · confirmed"
}

internal fun LinkState.label() = when (this) {
    LinkState.UNKNOWN -> "Connection unconfirmed"
    LinkState.DISCONNECTED -> "Disconnected"
    LinkState.CONNECTING -> "Connecting · pending"
    LinkState.CONNECTED -> "Connected · confirmed"
    LinkState.DISCONNECTING -> "Disconnecting · pending"
}

internal fun PhoneSaveState.label() = when (this) {
    PhoneSaveState.UNKNOWN -> "Phone save unconfirmed"
    PhoneSaveState.SAVING -> "Saving on phone"
    PhoneSaveState.SAVED -> "Saved on phone"
    PhoneSaveState.INTERRUPTED -> "Saved prefix · interrupted"
    PhoneSaveState.FAILED -> "Phone save failed"
}

internal fun ReceiptState.label() = when (this) {
    ReceiptState.UNKNOWN -> "Your Mac's receipt unconfirmed"
    ReceiptState.WAITING -> "Waiting for your Mac"
    ReceiptState.SENDING -> "Sending to your Mac"
    ReceiptState.PARTIAL -> "Partly received by your Mac"
    ReceiptState.COMPLETE -> "Your Mac received all saved audio"
    ReceiptState.FAILED -> "Delivery needs attention"
    ReceiptState.HOST_REMOVED -> "Not retained by your Mac"
}

internal fun AudioState.label() = when (this) {
    AudioState.UNAVAILABLE -> "Audio unavailable"
    AudioState.RAW_AVAILABLE -> "Saved source · tap Play to prepare"
    AudioState.PREPARING -> "Preparing audio"
    AudioState.OFFLINE -> "Available offline"
    AudioState.WITH_GAPS -> "Playable with gaps"
    AudioState.TIMING_INCOMPLETE -> "Playable · timing incomplete"
    AudioState.HOST_ONLY -> "On your Mac · connection required"
    AudioState.FAILED -> "No decodable audio"
}

internal fun RecordingItem.storageLabel() = if (!hostSource) phoneSave.label() else when (phoneSave) {
    PhoneSaveState.UNKNOWN -> "No completed host download"
    PhoneSaveState.SAVING -> "Downloading a host copy"
    PhoneSaveState.SAVED -> "Downloaded host copy on this phone"
    PhoneSaveState.INTERRUPTED -> "Host download interrupted"
    PhoneSaveState.FAILED -> "Downloaded copy needs attention"
}

internal fun RecordingItem.receiptLabel() = if (hostSource) "Host source · no phone upload receipt" else receipt.label()

internal fun RecordingItem.downloadActionLabel() = when {
    phoneSave == PhoneSaveState.SAVED -> "Repair downloaded audio"
    phoneSave == PhoneSaveState.FAILED || phoneSave == PhoneSaveState.INTERRUPTED || audio == AudioState.FAILED -> "Retry audio download"
    else -> "Download host audio"
}

internal fun TextState.label() = when (this) {
    TextState.UNKNOWN -> "Not loaded"
    TextState.NOT_REQUESTED -> "Not requested"
    TextState.WAITING -> "Waiting"
    TextState.RUNNING -> "Processing"
    TextState.READY -> "Ready"
    TextState.FAILED -> "Failed"
    TextState.NO_SPEECH -> "No speech recognized"
    TextState.STALE -> "Out of date"
}

internal fun AccessState.label() = when (this) {
    AccessState.UNCONFIGURED -> "Not configured"
    AccessState.CHECKING -> "Checking · pending"
    AccessState.READY -> "Authorized"
    AccessState.DENIED -> "Access denied"
    AccessState.REVOKED -> "Revoked"
    AccessState.UNAVAILABLE -> "Unavailable"
}

internal fun formatDuration(milliseconds: Long): String {
    val bounded = milliseconds.coerceAtLeast(0)
    val seconds = bounded / 1000
    if (bounded < 60_000) return "0:%02d.%d".format(seconds, (bounded % 1000) / 100)
    val hours = seconds / 3600
    val minutes = (seconds % 3600) / 60
    val remaining = seconds % 60
    return if (hours > 0) "%d:%02d:%02d".format(hours, minutes, remaining)
    else "%d:%02d".format(minutes, remaining)
}

internal fun seekPosition(position: Long, delta: Long, duration: Long): Long =
    (position + delta).coerceIn(0, duration.coerceAtLeast(0))

/** Unknown timing covers trailing bytes, resynchronization, interruption and missing prefixes.
 * It does not establish internal gaps or prove an unfinished AAC header. */
internal const val UNKNOWN_AUDIO_TIMING_WARNING = "Some audio timing could not be verified; any missing duration is unknown."
internal fun decodedAudioState(knownGaps: Boolean, unknownTiming: Boolean): AudioState = when {
    knownGaps -> AudioState.WITH_GAPS
    unknownTiming -> AudioState.TIMING_INCOMPLETE
    else -> AudioState.OFFLINE
}
internal fun showResume(positionMs: Long, durationMs: Long, playbackEnded: Boolean): Boolean =
    !playbackEnded && durationMs > 0 && positionMs > 0 && positionMs < durationMs
