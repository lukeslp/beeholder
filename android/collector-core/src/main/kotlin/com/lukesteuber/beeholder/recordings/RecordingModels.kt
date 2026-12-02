package com.lukesteuber.beeholder.recordings

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID

/** Raw source notifications remain encrypted; generated text is never a library index. */
data class RecordingStart(
    val recordingId: String = UUID.randomUUID().toString(),
    val deviceIdHex: String,
    val startedAtMs: Long,
    val kind: String = "summary",
    val trigger: String? = "button",
    val parentId: String? = null,
    val sourceFormat: String = "rtb-adts-aac-lc-16000-mono-v1",
    /** Migration only: already retired legacy bytes cannot be recovered by pretending they exist. */
    val retainedFromOffset: Long = 0,
)

data class RecordingEnd(
    val endedAtMs: Long,
    val reason: String,
    val interrupted: Boolean,
    val retainedEndOffset: Long,
    val frameCount: Long,
    /** SHA-256 of the retained framed AAC bytes in source order, excluding missing legacy prefixes. */
    val contentSha256: String,
)

enum class RecordingIssue { METADATA_UNREADABLE, AUDIO_UNREADABLE_OR_MISSING, END_UNREADABLE,
    DELIVERY_EVIDENCE_UNREADABLE, STORAGE_RECOVERY_REQUIRED, TOMBSTONE_UNREADABLE, VERIFICATION_PENDING }

data class RecordingMetadata(
    val recordingId: String,
    val generation: Long,
    val start: RecordingStart?,
    val end: RecordingEnd?,
    val retainedEndOffset: Long,
    val frameCount: Long,
    val firstCapturedAtMs: Long?,
    val lastCapturedAtMs: Long?,
    val pinned: Boolean,
    val acknowledgedOffset: Long?,
    /** Exact final received receipt covers all retained source. It does not promise gap-free capture. */
    val allSavedAudioReceived: Boolean,
    val latestReceipt: StoredHostReceipt?,
    val issues: Set<RecordingIssue>,
    val deleted: Boolean = false,
    val legacyDeliveryBaseline: LegacyDeliveryBaseline? = null,
    /** Existing committed prefix awaits import of any later durable outbox writes. */
    val awaitingOutboxRecovery: Boolean = false,
) {
    val verificationPending: Boolean get() = RecordingIssue.VERIFICATION_PENDING in issues
    val retainedBytes: Long get() = retainedEndOffset - (start?.retainedFromOffset ?: retainedEndOffset)
    val missingLegacyPrefixBytes: Long get() = start?.retainedFromOffset ?: 0
    val interrupted: Boolean get() = end?.interrupted == true || awaitingOutboxRecovery
}

data class RetainedFrame(val offset: Long, val sequence: Long, val capturedAtMs: Long,
    val bytes: ByteArray, val sha256: String)

/** Generation fences source reads and asynchronous decoder/player results after deletion. */
data class RecordingCursor(val recordingId: String, val generation: Long, val nextOffset: Long)
data class FramePage(val frames: List<RetainedFrame>, val nextCursor: RecordingCursor,
    val atEnd: Boolean, val interrupted: Boolean, val issues: Set<RecordingIssue>)

/** Register the exact frozen request before sending it. The digest is of the unchanged wire body. */
data class FrozenRecordingBatch(val recordingId: String, val hostSessionId: String,
    val batchSha256: String, val offset: Long, val endOffset: Long, val final: Boolean)

enum class HostDisposition { RECEIVED, DELETED }

/** The transport binds this response to the exact in-flight request, never to a status push or ASR. */
data class MatchedHostReceipt(
    val hostSessionId: String,
    val batchSha256: String,
    val nextOffset: Long,
    val finalized: Boolean,
    val receivedAtMs: Long,
    /** Exact bounded UTF-8 response, encrypted on disk; do not include headers or credentials. */
    val responseBody: String,
    val disposition: HostDisposition = HostDisposition.RECEIVED,
    val serverReceiptId: String? = null,
)

data class StoredHostReceipt(val receiptId: String, val batch: FrozenRecordingBatch,
    val receipt: MatchedHostReceipt)

/** Imported old ack.enc is useful delivery state, but is not an exact retained host response. */
data class LegacyDeliveryBaseline(val acknowledgedOffset: Long, val savedBatchSha256: String?,
    val finalized: Boolean, val importedAtMs: Long)

/** Returned only after retained source and the exact matched receipt have completed durable commit. */
class AckRetentionPermit internal constructor(val recordingId: String, val batchSha256: String,
    val endOffset: Long, val finalized: Boolean, val disposition: HostDisposition)

/** No policy means retain acknowledged audio until the owner explicitly chooses a lifetime. */
data class RecordingRetentionPolicy(val acknowledgedAudioRetentionMs: Long? = null)

interface RecordingDurability {
    fun syncFile(output: FileOutputStream)
    fun syncDirectory(directory: File)

    companion object {
        val JVM: RecordingDurability = object : RecordingDurability {
            override fun syncFile(output: FileOutputStream) = output.fd.sync()
            override fun syncDirectory(directory: File) {
                FileChannel.open(directory.toPath(), StandardOpenOption.READ).use { it.force(true) }
            }
        }
    }
}

class RecordingUnavailable(message: String) : IOException(message)
class RecordingStorageFull : IOException("Encrypted recording storage is full; capture must stop")
