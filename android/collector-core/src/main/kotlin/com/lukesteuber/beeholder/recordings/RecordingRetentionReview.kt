package com.lukesteuber.beeholder.recordings

/** Process-local review identities are never permissions recovered from disk. */
data class RecordingRetentionState(val policy: RecordingRetentionPolicy, val readable: Boolean, val revision: Long)
data class RecordingCleanupItem(val recordingId: String, val generation: Long, val bytes: Long,
    val startedAtMs: Long, val receivedAtMs: Long, val contentSha256: String, val receiptId: String)
data class RecordingCleanupPreview(val id: String, val preparedAtMs: Long, val expiresAtMs: Long,
    val policy: RecordingRetentionPolicy, val items: List<RecordingCleanupItem>) {
    val bytes: Long get() = items.sumOf { it.bytes }
}
