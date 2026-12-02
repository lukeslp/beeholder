package com.lukesteuber.beeholder.recordings

import java.io.ByteArrayInputStream
import java.io.ByteArrayOutputStream
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.security.MessageDigest
import java.util.TreeMap
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.FutureTask
import java.util.concurrent.ExecutionException
import java.util.concurrent.atomic.AtomicLong
import javax.crypto.Cipher
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Captured on IO; checking a prepared source never waits for a disk-held store monitor. */
class RawRecordingPermit internal constructor(private val verify: () -> Unit) {
    fun requireCurrent() = verify()
}

/**
 * Owned encrypted source library, independent of the pending-delivery outbox.
 *
 * Uses the collector's audited AES/GCM/NoPadding + random provider IV + path AAD and
 * fsync/atomic-rename/directory-fsync pattern. The caller supplies the existing
 * Android Keystore SecretKey; this class never exports or serializes a key.
 *
 * One bounded encrypted source notification is one atomic commit. Startup indexes
 * the directory once; append never decrypts/re-encrypts earlier audio. A failed
 * commit parks that recording until a new store instance reconciles disk. Keep
 * one store instance per root. Source commits serialize on one monitor; reviewed
 * cleanup purges already-tombstoned files outside it. No plaintext AAC/WAV files are created.
 */
class EncryptedRecordingStore(
    private val root: File,
    private val key: SecretKey,
    private val durability: RecordingDurability = RecordingDurability.JVM,
    private val clock: () -> Long = { System.currentTimeMillis() },
    private val maxBytes: Long = 512L * 1024 * 1024,
    private val maxFramesPerRecording: Int = 262144,
    private val maxRecordings: Int = 4096,
    /** Android opens false until DiskOutbox has imported its potentially later durable writes. */
    private val recoverOpenSessionsOnStartup: Boolean = true,
    /** Existing recordings stay unavailable until their independent full verification finishes. */
    private val lazyStartup: Boolean = false,
    /** Content-free IO observation, also used to exercise blocked verification in tests. */
    private val beforeEncryptedRead: (String) -> Unit = {},
) {
    companion object {
        const val FORMAT_VERSION = 1
        const val MAX_FRAME_BYTES = 8192
        const val MAX_PAGE_BYTES = 49152
        const val MAX_PAGE_FRAMES = 48
        private const val MAX_RECORD_BYTES = 65536
        private const val CONTROL_RESERVE_BYTES = 8L * 1024 * 1024
        private val HASH = Regex("[0-9a-f]{64}")
        private val FRAME = Regex("[0-9a-f]{16}\\.frame\\.enc")
        private val RECEIPT = Regex("[0-9a-f]{64}\\.[01]\\.[rd]\\.receipt\\.enc")
    }

    private data class FrameIndex(val offset: Long, val size: Int, val sequence: Long,
        val capturedAtMs: Long, val sha256: String)
    private data class State(val id: String, val start: RecordingStart?, var generation: Long = 1,
        val frames: TreeMap<Long, FrameIndex> = TreeMap(), var total: Long = start?.retainedFromOffset ?: 0,
        var end: RecordingEnd? = null, var pinned: Boolean = false,
        var flight: FrozenRecordingBatch? = null,
        var legacyBaseline: LegacyDeliveryBaseline? = null,
        var awaitingOutboxRecovery: Boolean = false,
        val receipts: LinkedHashMap<String, StoredHostReceipt> = linkedMapOf(),
        val issues: MutableSet<RecordingIssue> = linkedSetOf(), var deleted: Boolean = false,
        var revision: Long = 0,
        var receivedOffset: Long? = null,
        var latestReceived: StoredHostReceipt? = null,
        var latestDeleted: StoredHostReceipt? = null,
        var completedReceipt: StoredHostReceipt? = null)
    private data class LoadedRecording(val state: State, val recoveredEnd: RecordingEnd? = null)
    private data class SourceScan(val state: State, val generation: Long, val fromOffset: Long,
        val endOffset: Long, val frames: List<FrameIndex>)

    private val states = linkedMapOf<String, State>()
    private val tombstones = linkedMapOf<String, Long>()
    private var bytesOnDisk = 0L
    private var policy = RecordingRetentionPolicy()
    private var policyReadable = true
    private var retentionRevision = 0L
    private var sourceRevision = 0L
    private data class CleanupProof(val preview: RecordingCleanupPreview, val sourceRevision: Long, val policyRevision: Long)
    private var cleanupProof: CleanupProof? = null
    private data class ReadableSource(val generation: Long, val contentSha256: String)
    private val readableSources = ConcurrentHashMap<String, ReadableSource>()
    private val verificationTasks = HashMap<String, FutureTask<Unit>>()
    private val encryptedReads = AtomicLong()
    fun encryptedReadCount(): Long = encryptedReads.get()

    init {
        require(maxBytes > 0 && maxBytes <= Long.MAX_VALUE - CONTROL_RESERVE_BYTES)
        require(maxFramesPerRecording > 0 && maxRecordings > 0)
        ensureDirectory(root)
        ensureDirectory(File(root, "tombstones"))
        bytesOnDisk = root.walkTopDown().filter { it.isFile && !Files.isSymbolicLink(it.toPath()) }.sumOf { it.length() }
        loadTombstones()
        File(root, "retention.enc").takeIf { it.exists() }?.let { file ->
            try {
                policy = decode(readEncrypted(file, "retention.enc")) {
                    RecordingRetentionPolicy(if (readBoolean()) readLong().also { require(it >= 0) } else null)
                }
            } catch (_: Exception) { policyReadable = false }
        }
        root.listFiles().orEmpty().filter { it.isDirectory && canonicalId(it.name) }.sortedBy { it.name }.forEach { dir ->
            if (dir.name in tombstones) {
                // Deletion intent won before cleanup. Never read or republish this audio.
                states.putIfAbsent(dir.name, State(dir.name, null, tombstones.getValue(dir.name), deleted = true))
                return@forEach
            }
            if (lazyStartup) {
                val loaded = readHeader(dir, summary = true)
                if (loaded.start != null) loaded.issues += RecordingIssue.VERIFICATION_PENDING
                states[dir.name] = loaded
            } else installLoaded(readRecording(dir))
        }
        states.values.forEach(::publishReadableSource)
    }

    /** IO-only, coalesced per recording. No full source scan owns the store monitor. */
    fun verifyRecording(recordingId: String): RecordingMetadata {
        val task = synchronized(this) {
            val original = live(recordingId)
            if (RecordingIssue.VERIFICATION_PENDING !in original.issues) return snapshot(original)
            verificationTasks.getOrPut(recordingId) {
                FutureTask<Unit> {
                    try {
                        val loaded = readRecording(File(root, recordingId))
                        synchronized(this) {
                            if (states[recordingId] !== original || original.deleted || recordingId in tombstones)
                                throw RecordingUnavailable("Recording was retired during verification")
                            if (loaded.state.start != original.start) {
                                loaded.state.issues += RecordingIssue.METADATA_UNREADABLE
                            }
                            loaded.state.generation = original.generation
                            installLoaded(loaded)
                            sourceRevision++; cleanupProof = null
                        }
                    } catch (error: Exception) {
                        synchronized(this) {
                            if (states[recordingId] === original && !original.deleted) {
                                original.issues.remove(RecordingIssue.VERIFICATION_PENDING)
                                sourceIssue(original, RecordingIssue.STORAGE_RECOVERY_REQUIRED)
                            }
                        }
                        throw error
                    }
                    Unit
                }
            }
        }
        task.run() // FutureTask runs its body exactly once; concurrent IO callers share it.
        try { task.get() } catch (error: ExecutionException) {
            throw RecordingUnavailable("Recording verification failed; evidence preserved").apply { initCause(error.cause) }
        } catch (error: InterruptedException) {
            Thread.currentThread().interrupt()
            throw RecordingUnavailable("Recording verification interrupted").apply { initCause(error) }
        }
        return synchronized(this) { snapshot(live(recordingId)) }
    }

    /** Must commit before an outbox can ever ACK-prune any source belonging to this ID. */
    @Synchronized fun beginSession(start: RecordingStart) {
        validateStart(start)
        if (start.recordingId in tombstones) throw RecordingUnavailable("Recording was deleted")
        states[start.recordingId]?.let { old ->
            writable(old)
            require(old.start == start) { "Recording UUID already belongs to different metadata" }
            return
        }
        if (states.values.count { !it.deleted } >= maxRecordings) throw RecordingStorageFull()
        val state = State(start.recordingId, start)
        states[start.recordingId] = state
        mutate(state) { write(state.id, "meta.enc", encode { writeStart(start) }) }
    }

    /**
     * Idempotent exact-offset import/append. Commit source before outbox append or ACK.
     * A duplicate must match sequence, capture time and every raw byte; gaps fail closed.
     */
    @Synchronized fun retainFrame(recordingId: String, offset: Long, sequence: Long,
        capturedAtMs: Long, bytes: ByteArray) {
        val state = live(recordingId)
        writable(state)
        require(offset >= 0 && sequence in 0..0xffffffffL && capturedAtMs >= 0)
        require(bytes.isNotEmpty() && bytes.size <= MAX_FRAME_BYTES)
        val copy = bytes.copyOf()
        if (offset < state.total) {
            val existing = state.frames[offset] ?: throw RecordingUnavailable("Retained frame boundary is missing")
            val saved = readFrame(state.id, existing)
            require(saved.sequence == sequence && saved.capturedAtMs == capturedAtMs && saved.bytes.contentEquals(copy)) {
                "Retained frame differs from source"
            }
            return
        }
        check(state.end == null) { "Recording is already ended" }
        require(offset == state.total) { "Retained source has a missing range" }
        if (state.frames.size >= maxFramesPerRecording) throw RecordingStorageFull()
        require(offset <= Long.MAX_VALUE - copy.size)
        val index = FrameIndex(offset, copy.size, sequence, capturedAtMs, sha256(copy))
        mutate(state) {
            write(state.id, frameName(offset), encode {
                writeLong(offset); writeLong(sequence); writeLong(capturedAtMs); writeUTF(index.sha256)
                writeInt(copy.size); write(copy)
            }, audio = true)
            state.frames[offset] = index
            state.total += copy.size
        }
    }

    fun finishSession(recordingId: String, reason: String,
        endedAtMs: Long = clock(), interrupted: Boolean = false): RecordingEnd {
        val scan = synchronized(this) {
            val state = live(recordingId); writable(state)
            require(reason.isNotBlank() && reason.length <= 160 && endedAtMs >= 0)
            state.end?.let { old ->
                require(old.reason == reason && old.interrupted == interrupted) { "Recording end already committed" }
                return old
            }
            sourceScan(state, state.start!!.retainedFromOffset, state.total)
        }
        val contentSha = authenticate(scan)
        return synchronized(this) {
            requireScanCurrent(scan)
            val state = scan.state
            if (state.total != scan.endOffset || state.end != null)
                throw RecordingUnavailable("Recording changed during finalization; retry")
            val end = RecordingEnd(endedAtMs, reason, interrupted, state.total, state.frames.size.toLong(), contentSha)
            mutate(state) {
                write(state.id, "end.enc", encode { writeEnd(end) }); state.end = end; state.awaitingOutboxRecovery = false
            }
            end
        }
    }

    /** Frozen request registration and receipt validation are mandatory before outbox cleanup. */
    @Synchronized fun registerFrozenBatch(batch: FrozenRecordingBatch) {
        val state = live(batch.recordingId)
        writable(state)
        validateBatch(batch, state)
        val current = state.flight
        if (current == batch) return
        require(current == null || retired(state, current)) { "A different frozen request is still pending" }
        require(batch.offset == deliveryOffset(state) || matchesLegacyBaseline(state, batch)) { "Frozen request is out of ACK order" }
        mutate(state) { write(state.id, "flight.enc", encode { writeBatch(batch) }); state.flight = batch }
    }

    /**
     * Migration only, after retaining every extant outbox/frozen-request frame.
     * Saved ACK offsets may be later than the first remaining frame (crash before
     * prune), so this cursor is distinct from retainedFromOffset. Old ack.enc did
     * not store a response body; preserve that limitation instead of inventing one.
     */
    @Synchronized fun importLegacyDeliveryBaseline(recordingId: String, acknowledgedOffset: Long,
        savedBatchSha256: String?, finalized: Boolean): LegacyDeliveryBaseline {
        val state = live(recordingId); writable(state)
        require(acknowledgedOffset in state.start!!.retainedFromOffset..state.total)
        require(acknowledgedOffset == state.total || state.frames.containsKey(acknowledgedOffset))
        require(savedBatchSha256 == null || HASH.matches(savedBatchSha256))
        state.legacyBaseline?.let { old ->
            require(old.acknowledgedOffset == acknowledgedOffset && old.savedBatchSha256 == savedBatchSha256 && old.finalized == finalized) {
                "Legacy delivery baseline already imported; use exact receipts for new delivery"
            }
            return old
        }
        require(state.receipts.isEmpty()) { "Exact delivery evidence already exists" }
        val baseline = LegacyDeliveryBaseline(acknowledgedOffset, savedBatchSha256, finalized, clock())
        mutate(state) { write(state.id, "legacy-delivery.enc", encode { writeLegacyBaseline(baseline) }); state.legacyBaseline = baseline }
        return baseline
    }

    /**
     * The caller must parse/validate the authenticated transport response, bind it to
     * the exact request object, and pass the unchanged bounded response body here.
     * A returned permit authorizes only pending-delivery cleanup; local audio remains.
     */
    fun commitMatchedReceipt(batch: FrozenRecordingBatch,
        receipt: MatchedHostReceipt): AckRetentionPermit {
        val scan = synchronized(this) {
            val state = live(batch.recordingId); writable(state)
            validateBatch(batch, state); validateReceipt(batch, receipt)
            // Final/deleted ACKs still authenticate the entire retained prefix.
            sourceScan(state,
                if (batch.final || receipt.disposition == HostDisposition.DELETED) state.start!!.retainedFromOffset else batch.offset,
                if (receipt.disposition == HostDisposition.DELETED) state.total else batch.endOffset)
        }
        authenticate(scan)
        return synchronized(this) {
            requireScanCurrent(scan)
            val state = scan.state
            validateBatch(batch, state); validateReceipt(batch, receipt)
            val name = receiptName(batch.batchSha256, receipt.finalized, receipt.disposition)
            state.receipts[name]?.let { saved ->
                require(saved.batch == batch && sameAcknowledgement(saved.receipt, receipt)) { "Conflicting duplicate receipt" }
                return permit(batch, saved.receipt)
            }
            require(state.flight == batch) { "Receipt does not match the registered frozen request" }
            require(batch.offset == deliveryOffset(state) ||
                (batch.final && batch.endOffset == deliveryOffset(state))) { "Receipt is out of ACK order" }
            // For a host tombstone the whole pending session may be removed, so all of
            // its present source (not merely this flight) must already be retained.
            check(state.total == (state.frames.lastEntry()?.let { it.key + it.value.size }
                ?: state.start!!.retainedFromOffset))
            val id = sha256(encode { writeBatch(batch); writeReceipt(receipt) })
            val stored = StoredHostReceipt(id, batch, receipt)
            mutate(state) {
                write(state.id, name, encode { writeUTF(id); writeBatch(batch); writeReceipt(receipt) })
                rememberReceipt(state, name, stored)
            }
            permit(batch, receipt)
        }
    }

    @Synchronized fun receipts(recordingId: String): List<StoredHostReceipt> =
        live(recordingId).receipts.values.sortedWith(compareBy({ it.receipt.nextOffset }, { it.receipt.receivedAtMs }))

    @Synchronized fun metadata(recordingId: String): RecordingMetadata = snapshot(any(recordingId))

    /** Mandatory preservation gate for constructor cleanup of legacy ACKed ranges. */
    fun requireRetainedRange(recordingId: String, fromOffset: Long, endOffset: Long) {
        val scan = synchronized(this) {
            val state = live(recordingId); writable(state)
            sourceScan(state, fromOffset, endOffset)
        }
        authenticate(scan)
        synchronized(this) { requireScanCurrent(scan) }
    }

    @Synchronized fun listRecordings(includeDeleted: Boolean = false): List<RecordingMetadata> =
        states.values.filter { includeDeleted || !it.deleted }.map(::snapshot)
            .sortedWith(compareByDescending<RecordingMetadata> { it.start?.startedAtMs ?: Long.MIN_VALUE }.thenBy { it.recordingId })

    fun openCursor(recordingId: String): RecordingCursor {
        verifyRecording(recordingId)
        return synchronized(this) { openVerifiedCursor(recordingId) }
    }
    private fun openVerifiedCursor(recordingId: String): RecordingCursor {
        val state = live(recordingId)
        if (state.start == null) throw RecordingUnavailable("Recording metadata is unreadable")
        return RecordingCursor(state.id, state.generation, state.start.retainedFromOffset)
    }

    /** Validate again before publishing an asynchronous decoded/player result. */
    @Synchronized fun requireCurrent(cursor: RecordingCursor) {
        val state = live(cursor.recordingId)
        if (state.generation != cursor.generation) throw RecordingUnavailable("Recording generation was retired")
    }

    /** IO-only permit acquisition. The returned check is memory-only, including during deletion fsync. */
    @Synchronized fun playbackPermit(cursor: RecordingCursor, contentSha256: String): RawRecordingPermit {
        requireCurrent(cursor)
        val identity = readableSources[cursor.recordingId]
            ?: throw RecordingUnavailable("Recording source is not readable")
        if (identity.generation != cursor.generation || identity.contentSha256 != contentSha256)
            throw RecordingUnavailable("Recording source changed")
        return RawRecordingPermit {
            if (readableSources[cursor.recordingId] != identity)
                throw RecordingUnavailable("Recording source was retired")
        }
    }

    /** Bounded ordered source reads; corrupt tails leave the verified prefix and explicit issues. */
    @Synchronized fun readFrames(cursor: RecordingCursor, maxFrames: Int = MAX_PAGE_FRAMES,
        maxBytes: Int = MAX_PAGE_BYTES): FramePage {
        require(maxFrames in 1..MAX_PAGE_FRAMES && maxBytes in MAX_FRAME_BYTES..MAX_PAGE_BYTES)
        requireCurrent(cursor)
        val state = live(cursor.recordingId)
        val start = state.start ?: throw RecordingUnavailable("Recording metadata is unreadable")
        require(cursor.nextOffset in start.retainedFromOffset..state.total)
        require(cursor.nextOffset == state.total || state.frames.containsKey(cursor.nextOffset)) { "Cursor is not a source boundary" }
        var next = cursor.nextOffset
        var count = 0
        val frames = ArrayList<RetainedFrame>()
        for (index in state.frames.tailMap(next, true).values) {
            if (frames.size >= maxFrames || count + index.size > maxBytes) break
            try {
                val frame = readFrame(state.id, index)
                frames += frame; count += frame.bytes.size; next += frame.bytes.size
            } catch (error: Exception) {
                sourceIssue(state, RecordingIssue.AUDIO_UNREADABLE_OR_MISSING)
                throw RecordingUnavailable("Retained source authentication failed; evidence preserved").apply { initCause(error) }
            }
        }
        return FramePage(frames, cursor.copy(nextOffset = next), next == state.total,
            state.end?.interrupted == true, state.issues.toSet())
    }

    @Synchronized fun setPinned(recordingId: String, expectedGeneration: Long, pinned: Boolean) {
        val state = live(recordingId)
        requireGeneration(state, expectedGeneration); writable(state)
        mutate(state) { write(state.id, "preferences.enc", encode { writeBoolean(pinned) }); state.pinned = pinned }
    }

    @Synchronized fun retentionPolicy(): RecordingRetentionPolicy = policy
    @Synchronized fun retentionPolicyReadable(): Boolean = policyReadable

    @Synchronized fun configureRetention(value: RecordingRetentionPolicy) {
        require(value.acknowledgedAudioRetentionMs == null || value.acknowledgedAudioRetentionMs >= 0)
        retentionRevision++;sourceRevision++;cleanupProof=null
        try {
            atomic(File(root, "retention.enc"), "retention.enc", encode {
                writeBoolean(value.acknowledgedAudioRetentionMs != null)
                value.acknowledgedAudioRetentionMs?.let { writeLong(it) }
            })
            policy = value; policyReadable = true
        } catch(error: Exception) { policyReadable=false;throw error }
    }

    @Synchronized fun retentionState() = RecordingRetentionState(policy, policyReadable, retentionRevision)

    /** Saving a rule changes no source bytes and never calls expiry. */
    @Synchronized fun configureReviewedRetention(expectedRevision: Long, value: RecordingRetentionPolicy) {
        require(expectedRevision == retentionRevision) { "Retention policy changed; review it again" }
        configureRetention(value)
    }

    /** The guard must be memory/filesystem-only and must NOT acquire an outbox monitor.
     * Outbox ACK takes outbox -> retained-store locks. Calling outbox here would invert that order.
     * A final-received ID whose queue directory is absent cannot legally be requeued: the
     * outbox's durable tombstone rejects same-ID starts. Legacy offsets do not qualify. */
    @Synchronized fun previewAcknowledgedCleanup(blocked: (String) -> Boolean): RecordingCleanupPreview {
        check(policyReadable) { "Retention policy needs recovery" }
        val now=clock();require(now>=0 && now<=Long.MAX_VALUE-60000)
        val preview=RecordingCleanupPreview(UUID.randomUUID().toString(),now,now+60000,policy,cleanupItems(now,blocked))
        cleanupProof=CleanupProof(preview,sourceRevision,retentionRevision)
        return preview.copy(items=preview.items.toList())
    }

    /** One explicit confirmation removes only the exact reviewed set. All guards are checked
     * before the first tombstone. A later disk failure can leave partial completion; the proof
     * is consumed and never auto-retried. Each existing tombstone still fences its source. */
    fun removeReviewedAcknowledgedCopies(previewId: String, blocked: (String) -> Boolean): List<String> {
        val (proof,candidates) = synchronized(this) {
            val selected=cleanupProof ?: throw RecordingUnavailable("Prepare a new cleanup preview")
            require(selected.preview.id==previewId) { "Cleanup preview changed" }
            cleanupProof=null
            validateCleanupProof(selected, selected.sourceRevision)
            selected to cleanupItems(selected.preview.preparedAtMs) {false}
        }
        // Bulk filesystem exclusion checks must not hold up a new capture. Every
        // metadata epoch and the individual exclusion are checked again at commit.
        require(candidates.filterNot {blocked(it.recordingId)}==proof.preview.items) { "A reviewed recording is no longer eligible" }
        var expectedSourceRevision=proof.sourceRevision
        val removed=ArrayList<String>()
        proof.preview.items.forEach {item ->
            val retired=synchronized(this) {
                validateCleanupProof(proof,expectedSourceRevision)
                val state=live(item.recordingId)
                require(cleanupItem(state,proof.preview.preparedAtMs,blocked)==item) { "A reviewed recording is no longer eligible" }
                commitRetirement(state,"owner_reviewed_retention").also {
                    // Account only for our own retirement while still holding the monitor.
                    // A capture/pin/policy ABA during purge must invalidate the remainder.
                    expectedSourceRevision=sourceRevision
                }
            }
            purgeRetired(retired) // Large unlink/root-sync work must not block a new capture's store monitor.
            removed+=item.recordingId
        }
        return removed
    }

    @Synchronized fun cancelCleanupPreview() { cleanupProof=null }

    private fun validateCleanupProof(proof: CleanupProof, expectedSourceRevision: Long) {
        require(clock() in proof.preview.preparedAtMs..proof.preview.expiresAtMs && policyReadable &&
            proof.policyRevision==retentionRevision && expectedSourceRevision==sourceRevision && proof.preview.policy==policy) {
            "Recording or retention policy changed; prepare a new preview"
        }
    }

    private fun cleanupItems(atMs: Long, blocked: (String) -> Boolean): List<RecordingCleanupItem> {
        val lifetime=policy.acknowledgedAudioRetentionMs ?: return emptyList()
        return states.values.mapNotNull {cleanupItem(it,atMs,blocked,lifetime)}.sortedBy {it.recordingId}
    }

    private fun cleanupItem(state: State, atMs: Long, blocked: (String) -> Boolean,
        lifetime: Long? = policy.acknowledgedAudioRetentionMs): RecordingCleanupItem? {
        val age=lifetime ?: return null
        val start=state.start ?: return null
        val end=state.end ?: return null
        if(state.deleted || state.pinned || end.interrupted || state.awaitingOutboxRecovery ||
            start.retainedFromOffset!=0L || state.issues.isNotEmpty() || blocked(state.id))return null
        val receipt=completeReceipt(state) ?: return null
        val receivedAt=receipt.receipt.receivedAtMs
        val bytes=state.total-start.retainedFromOffset
        if(bytes<=0 || atMs<receivedAt || atMs-receivedAt<age)return null
        return RecordingCleanupItem(state.id,state.generation,bytes,start.startedAtMs,receivedAt,end.contentSha256,receipt.receiptId)
    }

    /** Explicit owner deletion can delete pending audio; automatic expiry never can. */
    @Synchronized fun deleteRecording(recordingId: String, expectedGeneration: Long) {
        val state = any(recordingId)
        if (state.deleted) {
            if (state.issues.contains(RecordingIssue.STORAGE_RECOVERY_REQUIRED))
                throw RecordingUnavailable("Deletion commit needs recovery; readers remain fenced")
            return
        }
        requireGeneration(state, expectedGeneration)
        retireAndDelete(state, "owner_deleted")
    }

    /** Uses final ACK receipt time, not wall-clock file ages, ASR, network state, or partial ACK. */
    @Synchronized fun expireAcknowledged(nowMs: Long = clock()): List<String> {
        require(nowMs >= 0)
        if (!policyReadable) return emptyList()
        val lifetime = policy.acknowledgedAudioRetentionMs ?: return emptyList()
        val expired = ArrayList<String>()
        states.values.toList().forEach { state ->
            if (state.deleted || state.pinned || state.end == null || state.issues.isNotEmpty()) return@forEach
            val receipt = completeReceipt(state) ?: return@forEach
            val receivedAt = receipt.receipt.receivedAtMs
            if (nowMs >= receivedAt && nowMs - receivedAt >= lifetime) {
                retireAndDelete(state, "owner_retention_expired"); expired += state.id
            }
        }
        return expired
    }

    private fun loadTombstones() {
        File(root, "tombstones").listFiles().orEmpty().filter { it.name.endsWith(".enc") }.forEach { file ->
            val id = file.name.removeSuffix(".enc")
            if (!canonicalId(id)) return@forEach
            try {
                val generation = decode(readEncrypted(file, "tombstones/${file.name}")) {
                    val stored = readUTF(); require(stored == id)
                    val gen = readLong(); require(gen >= 2); readUTF(); readLong(); gen
                }
                tombstones[id] = generation
            } catch (_: Exception) {
                // An unreadable deletion marker is a fence, never permission to resurrect.
                tombstones[id] = Long.MAX_VALUE
                states[id] = State(id, null, Long.MAX_VALUE, deleted = true,
                    issues = linkedSetOf(RecordingIssue.TOMBSTONE_UNREADABLE))
            }
        }
    }

    private fun readHeader(dir: File, summary: Boolean = false): State {
        val id = dir.name
        val state = try {
            require(!Files.isSymbolicLink(dir.toPath()))
            val start = decode(readEncrypted(File(dir, "meta.enc"), "$id/meta.enc")) { readStart() }
            validateStart(start); require(start.recordingId == id)
            State(id, start)
        } catch (_: Exception) {
            return State(id, null, issues = linkedSetOf(RecordingIssue.METADATA_UNREADABLE))
        }
        if (summary) {
            File(dir, "end.enc").takeIf { it.exists() }?.let { file ->
                try {
                    state.end = decode(readEncrypted(file, "$id/end.enc")) { readEnd() }
                    require(state.end!!.retainedEndOffset >= state.total)
                    state.total = state.end!!.retainedEndOffset
                } catch (_: Exception) { state.end = null; state.issues += RecordingIssue.END_UNREADABLE }
            }
            File(dir, "preferences.enc").takeIf { it.exists() }?.let { file ->
                try { state.pinned = decode(readEncrypted(file, "$id/preferences.enc")) { readBoolean() } }
                catch (_: Exception) { state.pinned = true; state.issues += RecordingIssue.METADATA_UNREADABLE }
            }
        }
        return state
    }

    /** Builds an isolated candidate. It never mutates shared state or source files. */
    private fun readRecording(dir: File): LoadedRecording {
        val id = dir.name
        val state = readHeader(dir)
        if (state.start == null) return LoadedRecording(state)
        val digest = MessageDigest.getInstance("SHA-256")
        val files = dir.listFiles().orEmpty().filter { FRAME.matches(it.name) }.sortedBy { it.name }
        for (file in files) {
            try {
                val offset = file.name.substringBefore('.').toLong(16)
                require(offset == state.total)
                val frame = decodeFrame(readEncrypted(file, "$id/${file.name}"))
                require(frame.offset == offset)
                state.frames[offset] = FrameIndex(offset, frame.bytes.size, frame.sequence, frame.capturedAtMs, frame.sha256)
                state.total += frame.bytes.size; digest.update(frame.bytes)
            } catch (_: Exception) {
                state.issues += RecordingIssue.AUDIO_UNREADABLE_OR_MISSING
                break
            }
        }
        val contentSha = hex(digest.digest())
        val endFile = File(dir, "end.enc")
        if (endFile.exists()) {
            try {
                val end = decode(readEncrypted(endFile, "$id/end.enc")) { readEnd() }
                require(end.retainedEndOffset == state.total && end.frameCount == state.frames.size.toLong() && end.contentSha256 == contentSha)
                state.end = end
            } catch (_: Exception) { state.issues += RecordingIssue.END_UNREADABLE }
        }
        File(dir, "preferences.enc").takeIf { it.exists() }?.let {
            try { state.pinned = decode(readEncrypted(it, "$id/preferences.enc")) { readBoolean() } }
            catch (_: Exception) { state.pinned = true; state.issues += RecordingIssue.METADATA_UNREADABLE }
        }
        try {
            File(dir, "legacy-delivery.enc").takeIf { it.exists() }?.let {
                state.legacyBaseline = decode(readEncrypted(it, "$id/legacy-delivery.enc")) { readLegacyBaseline() }.also { baseline ->
                    require(baseline.acknowledgedOffset in state.start!!.retainedFromOffset..state.total)
                    require(baseline.acknowledgedOffset == state.total || state.frames.containsKey(baseline.acknowledgedOffset))
                }
            }
            val receipts = dir.listFiles().orEmpty().filter { RECEIPT.matches(it.name) }.map { file ->
                val saved = decode(readEncrypted(file, "$id/${file.name}")) {
                    StoredHostReceipt(readUTF(), readBatch(), readReceipt())
                }
                require(saved.receiptId == sha256(encode { writeBatch(saved.batch); writeReceipt(saved.receipt) }))
                validateBatch(saved.batch, state)
                validateReceipt(saved.batch, saved.receipt)
                require(file.name == receiptName(saved.batch.batchSha256, saved.receipt.finalized, saved.receipt.disposition))
                file.name to saved
            }.sortedWith(compareBy({ it.second.batch.offset }, { it.second.receipt.nextOffset }, { it.second.receipt.finalized }))
            var ack = state.legacyBaseline?.acknowledgedOffset ?: state.start!!.retainedFromOffset
            receipts.forEach { (name, saved) ->
                require(saved.batch.offset == ack || (saved.batch.final && saved.batch.endOffset == ack))
                if (saved.receipt.disposition == HostDisposition.RECEIVED) ack = saved.receipt.nextOffset
                rememberReceipt(state, name, saved)
            }
            File(dir, "flight.enc").takeIf { it.exists() }?.let {
                state.flight = decode(readEncrypted(it, "$id/flight.enc")) { readBatch() }.also { batch -> validateBatch(batch, state) }
            }
        } catch (_: Exception) { state.issues += RecordingIssue.DELIVERY_EVIDENCE_UNREADABLE }
        if (!endFile.exists() && state.issues.isEmpty()) {
            if (!recoverOpenSessionsOnStartup) {
                // The durable outbox can be ahead by a write when capture dies
                // between its commit and this archive's commit. Keep the prefix
                // explicitly interrupted while accepting only exact source import.
                state.awaitingOutboxRecovery = true
                return LoadedRecording(state)
            }
            // A process cannot resume the old capture; save the exact recoverable prefix honestly.
            val end = RecordingEnd(state.frames.lastEntry()?.value?.capturedAtMs ?: state.start!!.startedAtMs,
                "collector_restarted", true, state.total, state.frames.size.toLong(), contentSha)
            return LoadedRecording(state, end)
        }
        // Uncommitted encrypted .tmp files are not catalog entries and are preserved
        // for inspection. They cannot alter the last committed prefix or receipts.
        return LoadedRecording(state)
    }

    /** Caller owns the monitor (or is in construction); only bounded marker IO remains. */
    private fun installLoaded(loaded: LoadedRecording) {
        val state = loaded.state
        loaded.recoveredEnd?.takeIf { state.issues.isEmpty() }?.let { end ->
            try { write(state.id, "end.enc", encode { writeEnd(end) }); state.end = end }
            catch (_: Exception) { state.issues += RecordingIssue.STORAGE_RECOVERY_REQUIRED }
        }
        states[state.id] = state
        publishReadableSource(state)
    }

    private fun validateBatch(batch: FrozenRecordingBatch, state: State) {
        require(batch.recordingId == state.id && batch.hostSessionId == state.id && HASH.matches(batch.batchSha256))
        val start = state.start ?: throw RecordingUnavailable("Recording metadata is unreadable")
        require(batch.offset >= start.retainedFromOffset && batch.offset <= batch.endOffset && batch.endOffset <= state.total)
        require(batch.offset == state.total || state.frames.containsKey(batch.offset))
        require(batch.endOffset == state.total || state.frames.containsKey(batch.endOffset))
        if (batch.final) require(state.end != null && batch.endOffset == state.total) { "Final batch does not cover ended retained audio" }
    }

    private fun validateReceipt(batch: FrozenRecordingBatch, receipt: MatchedHostReceipt) {
        require(receipt.hostSessionId == batch.hostSessionId && receipt.batchSha256 == batch.batchSha256) { "Receipt session or frozen digest mismatch" }
        require(receipt.receivedAtMs >= 0 && receipt.responseBody.toByteArray(Charsets.UTF_8).size in 1..16384)
        require(receipt.serverReceiptId == null || receipt.serverReceiptId.length in 1..256)
        if (receipt.disposition == HostDisposition.RECEIVED) {
            require(receipt.nextOffset == batch.endOffset) { "Receipt offset does not match frozen range" }
            require(!receipt.finalized || batch.final) { "Unexpected final receipt" }
        } else require(receipt.finalized && receipt.nextOffset >= 0) { "Host deletion must be final" }
    }

    private fun sameAcknowledgement(a: MatchedHostReceipt, b: MatchedHostReceipt) =
        a.hostSessionId == b.hostSessionId && a.batchSha256 == b.batchSha256 &&
            a.nextOffset == b.nextOffset && a.finalized == b.finalized && a.disposition == b.disposition

    private fun permit(batch: FrozenRecordingBatch, receipt: MatchedHostReceipt) =
        AckRetentionPermit(batch.recordingId, batch.batchSha256, batch.endOffset, receipt.finalized, receipt.disposition)

    private fun retired(state: State, batch: FrozenRecordingBatch): Boolean =
        listOf(false, true).any { final -> HostDisposition.entries.any { disposition ->
            state.receipts[receiptName(batch.batchSha256, final, disposition)]?.let {
                it.batch == batch && (it.receipt.disposition == HostDisposition.DELETED || !batch.final || it.receipt.finalized)
            } == true
        } }

    private fun deliveryOffset(state: State) = state.receivedOffset
        ?: state.legacyBaseline?.acknowledgedOffset ?: state.start!!.retainedFromOffset

    private fun matchesLegacyBaseline(state: State, batch: FrozenRecordingBatch): Boolean = state.legacyBaseline?.let {
        it.savedBatchSha256 == batch.batchSha256 && it.acknowledgedOffset == batch.endOffset && batch.final
    } == true

    private fun completeReceipt(state: State) = state.completedReceipt.takeIf { state.latestDeleted == null }

    private fun rememberReceipt(state: State, name: String, saved: StoredHostReceipt) {
        state.receipts[name] = saved
        if (saved.receipt.disposition == HostDisposition.DELETED) {
            if (state.latestDeleted == null || saved.receipt.receivedAtMs > state.latestDeleted!!.receipt.receivedAtMs)
                state.latestDeleted = saved
        } else {
            state.receivedOffset = maxOf(state.receivedOffset ?: Long.MIN_VALUE, saved.receipt.nextOffset)
            if (state.latestReceived == null || saved.receipt.receivedAtMs > state.latestReceived!!.receipt.receivedAtMs)
                state.latestReceived = saved
            if (saved.batch.final && saved.receipt.finalized && saved.receipt.nextOffset == state.total &&
                (state.completedReceipt == null || saved.receipt.receivedAtMs > state.completedReceipt!!.receipt.receivedAtMs))
                state.completedReceipt = saved
        }
    }

    private fun snapshot(state: State): RecordingMetadata {
        // A terminal host tombstone dominates wall-clock ties or clock rollback.
        val latest = state.latestDeleted ?: state.latestReceived
        return RecordingMetadata(state.id, state.generation, state.start, state.end, state.total,
            if (RecordingIssue.VERIFICATION_PENDING in state.issues) state.end?.frameCount ?: 0 else state.frames.size.toLong(),
            state.frames.firstEntry()?.value?.capturedAtMs,
            state.frames.lastEntry()?.value?.capturedAtMs, state.pinned,
            state.receivedOffset,
            state.issues.isEmpty() && state.end != null && completeReceipt(state) != null,
            latest, state.issues.toSet(), state.deleted, state.legacyBaseline, state.awaitingOutboxRecovery)
    }

    /** Snapshot only the selected recording; unrelated capture never invalidates this proof. */
    private fun sourceScan(state: State, fromOffset: Long, endOffset: Long): SourceScan {
        require(fromOffset >= state.start!!.retainedFromOffset && fromOffset <= endOffset && endOffset <= state.total)
        require(fromOffset == state.total || state.frames.containsKey(fromOffset))
        require(endOffset == state.total || state.frames.containsKey(endOffset))
        return SourceScan(state, state.generation, fromOffset, endOffset,
            state.frames.subMap(fromOffset, true, endOffset, false).values.toList())
    }

    private fun requireScanCurrent(scan: SourceScan) {
        val state = live(scan.state.id)
        if (state !== scan.state || state.generation != scan.generation || state.total < scan.endOffset)
            throw RecordingUnavailable("Recording changed during source verification; retry")
        // Committed frame indexes are immutable and append-only until whole-source retirement.
        // Appending a later prefix cannot invalidate authentication of this selected range.
        writable(state)
    }

    private fun authenticate(scan: SourceScan): String {
        val digest = MessageDigest.getInstance("SHA-256")
        try {
            var expected = scan.fromOffset
            scan.frames.forEach { index ->
                require(index.offset == expected)
                val frame = readFrame(scan.state.id, index)
                digest.update(frame.bytes); expected += index.size
            }
            require(expected == scan.endOffset)
            return hex(digest.digest())
        } catch (error: Exception) {
            synchronized(this) {
                if (states[scan.state.id] === scan.state && !scan.state.deleted)
                    sourceIssue(scan.state, RecordingIssue.AUDIO_UNREADABLE_OR_MISSING)
            }
            throw RecordingUnavailable("Retained source authentication failed; evidence preserved").apply { initCause(error) }
        }
    }

    private fun readFrame(id: String, index: FrameIndex): RetainedFrame {
        val frame = decodeFrame(readEncrypted(File(root, "$id/${frameName(index.offset)}"), "$id/${frameName(index.offset)}"))
        require(frame.offset == index.offset && frame.sequence == index.sequence &&
            frame.capturedAtMs == index.capturedAtMs && frame.bytes.size == index.size && frame.sha256 == index.sha256)
        return frame
    }

    private fun decodeFrame(bytes: ByteArray): RetainedFrame = decode(bytes) {
        val offset = readLong(); val sequence = readLong(); val captured = readLong(); val hash = readUTF(); val size = readInt()
        require(offset >= 0 && sequence in 0..0xffffffffL && captured >= 0 && HASH.matches(hash) && size in 1..MAX_FRAME_BYTES)
        val audio = ByteArray(size); readFully(audio); require(sha256(audio) == hash)
        RetainedFrame(offset, sequence, captured, audio, hash)
    }

    private data class RetiredSource(val state: State, val directory: File)

    /** Caller owns the store monitor. One normal durable marker precedes all unlink work. */
    private fun commitRetirement(state: State, reason: String): RetiredSource {
        sourceRevision++;cleanupProof=null;state.revision++
        val generation = state.generation + 1
        // Fence in-memory readers even when fsync reports an uncertain result.
        readableSources.remove(state.id)
        state.deleted = true
        val file = File(root, "tombstones/${state.id}.enc")
        try {
            atomic(file, "tombstones/${state.id}.enc", encode {
                writeUTF(state.id); writeLong(generation); writeUTF(reason); writeLong(clock())
            })
            tombstones[state.id] = generation
            state.generation = generation
        } catch (error: Exception) {
            state.issues += RecordingIssue.STORAGE_RECOVERY_REQUIRED
            throw error
        }
        state.frames.clear(); state.receipts.clear(); state.flight = null
        state.receivedOffset = null; state.latestReceived = null; state.latestDeleted = null; state.completedReceipt = null
        return RetiredSource(state,File(root,state.id))
    }

    private fun purgeRetired(retired: RetiredSource) {
        // No cleanup until the tombstone and its parent have completed sync.
        val dir=retired.directory
        try {
            if (Files.isSymbolicLink(dir.toPath())) throw IOException("Recording directory is a symbolic link")
            val children=dir.listFiles() ?: if(dir.exists())throw IOException("Recording directory is unreadable") else emptyArray()
            children.forEach {child ->
                require(!child.isDirectory || Files.isSymbolicLink(child.toPath()))
                val size=child.length();check(child.delete())
                synchronized(this) {bytesOnDisk-=size}
            }
            if(dir.exists()) {check(dir.delete());durability.syncDirectory(root)}
        } catch(error: Exception) {
            synchronized(this) {sourceIssue(retired.state,RecordingIssue.STORAGE_RECOVERY_REQUIRED)}
            throw error
        }
    }

    private fun retireAndDelete(state: State, reason: String) {
        purgeRetired(commitRetirement(state,reason))
    }

    private fun any(id: String): State {
        require(canonicalId(id))
        return states[id] ?: throw RecordingUnavailable("Recording is not in the retained library")
    }
    private fun live(id: String): State = any(id).also {
        if (it.deleted || id in tombstones) throw RecordingUnavailable("Recording was deleted")
    }
    private fun requireGeneration(state: State, expected: Long) {
        if (state.generation != expected) throw RecordingUnavailable("Recording generation was retired")
    }
    private fun writable(state: State) {
        if (state.issues.isNotEmpty() || state.start == null) throw RecordingUnavailable("Recording storage needs recovery; evidence preserved")
    }
    private fun mutate(state: State, block: () -> Unit) {
        sourceRevision++;cleanupProof=null;state.revision++
        try { block();publishReadableSource(state) } catch (error: Exception) {
            sourceIssue(state,RecordingIssue.STORAGE_RECOVERY_REQUIRED)
            throw error
        }
    }

    private fun sourceIssue(state: State, issue: RecordingIssue) {
        readableSources.remove(state.id)
        if(state.issues.add(issue)) {sourceRevision++;cleanupProof=null;state.revision++}
    }

    private fun publishReadableSource(state: State) {
        val end=state.end
        if(!state.deleted && state.start!=null && end!=null && state.issues.isEmpty())
            readableSources[state.id]=ReadableSource(state.generation,end.contentSha256)
        else readableSources.remove(state.id)
    }

    private fun validateStart(start: RecordingStart) {
        require(canonicalId(start.recordingId) && (start.parentId == null || canonicalId(start.parentId)))
        require(start.startedAtMs >= 0 && start.retainedFromOffset >= 0 && start.deviceIdHex.length in 1..128)
        require(start.kind.length in 1..64 && (start.trigger == null || start.trigger.length in 1..64))
        require(start.sourceFormat.length in 1..128)
    }
    private fun canonicalId(id: String) = try { UUID.fromString(id).toString() == id } catch (_: Exception) { false }
    private fun frameName(offset: Long) = "%016x.frame.enc".format(offset)
    private fun receiptName(hash: String, final: Boolean, disposition: HostDisposition) =
        "$hash.${if (final) 1 else 0}.${if (disposition == HostDisposition.RECEIVED) 'r' else 'd'}.receipt.enc"

    private fun ensureDirectory(dir: File) {
        if (Files.isSymbolicLink(dir.toPath())) throw IOException("Recording path is a symbolic link")
        if (!dir.exists()) {
            check(dir.mkdirs()) { "Cannot create encrypted recording directory" }
            dir.parentFile?.let { durability.syncDirectory(it) }
        }
        require(dir.isDirectory)
    }
    private fun write(id: String, name: String, plain: ByteArray, audio: Boolean = false) {
        require(canonicalId(id)); val dir = File(root, id); ensureDirectory(dir)
        atomic(File(dir, name), "$id/$name", plain, audio)
    }

    private fun atomic(file: File, aad: String, plain: ByteArray, audio: Boolean = false) {
        require(plain.size <= MAX_RECORD_BYTES)
        if (Files.isSymbolicLink(file.toPath())) throw IOException("Recording file is a symbolic link")
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key)
        require(cipher.iv.size == 12)
        cipher.updateAAD(("beeholder-recordings-v1:$aad").toByteArray(Charsets.UTF_8))
        val encrypted = cipher.iv + cipher.doFinal(plain)
        val ceiling = if (audio) maxBytes else maxBytes + CONTROL_RESERVE_BYTES
        if (bytesOnDisk > ceiling - encrypted.size) throw RecordingStorageFull()
        val temporary = File(file.parentFile, file.name + ".tmp")
        if (Files.isSymbolicLink(temporary.toPath())) throw IOException("Recording temporary path is a symbolic link")
        FileOutputStream(temporary).use { output -> output.write(encrypted); durability.syncFile(output) }
        val old = file.length()
        Files.move(temporary.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
        bytesOnDisk += encrypted.size - old
        durability.syncDirectory(file.parentFile!!)
    }

    private fun readEncrypted(file: File, aad: String): ByteArray {
        beforeEncryptedRead(aad); encryptedReads.incrementAndGet()
        require(!Files.isSymbolicLink(file.toPath()) && file.length() in 28..(MAX_RECORD_BYTES + 28).toLong())
        val encrypted = file.readBytes()
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key, GCMParameterSpec(128, encrypted, 0, 12))
        cipher.updateAAD(("beeholder-recordings-v1:$aad").toByteArray(Charsets.UTF_8))
        return cipher.doFinal(encrypted, 12, encrypted.size - 12)
    }

    private fun encode(body: DataOutputStream.() -> Unit): ByteArray = ByteArrayOutputStream().use { bytes ->
        DataOutputStream(bytes).use { it.writeInt(FORMAT_VERSION); it.body() }; bytes.toByteArray()
    }
    private fun <T> decode(bytes: ByteArray, body: DataInputStream.() -> T): T =
        DataInputStream(ByteArrayInputStream(bytes)).use { input ->
            require(input.readInt() == FORMAT_VERSION) { "Unsupported recording format" }
            val value = input.body(); require(input.read() == -1); value
        }
    private fun DataOutputStream.nullable(value: String?) { writeBoolean(value != null); value?.let { writeUTF(it) } }
    private fun DataInputStream.nullable(): String? = if (readBoolean()) readUTF() else null
    private fun DataOutputStream.writeStart(s: RecordingStart) {
        writeUTF(s.recordingId); writeUTF(s.deviceIdHex); writeLong(s.startedAtMs); writeUTF(s.kind)
        nullable(s.trigger); nullable(s.parentId); writeUTF(s.sourceFormat); writeLong(s.retainedFromOffset)
    }
    private fun DataInputStream.readStart() = RecordingStart(readUTF(), readUTF(), readLong(), readUTF(), nullable(), nullable(), readUTF(), readLong())
    private fun DataOutputStream.writeEnd(e: RecordingEnd) {
        writeLong(e.endedAtMs); writeUTF(e.reason); writeBoolean(e.interrupted); writeLong(e.retainedEndOffset)
        writeLong(e.frameCount); writeUTF(e.contentSha256)
    }
    private fun DataInputStream.readEnd(): RecordingEnd = RecordingEnd(readLong(), readUTF(), readBoolean(), readLong(), readLong(), readUTF()).also {
        require(it.endedAtMs >= 0 && it.reason.length in 1..160 && it.retainedEndOffset >= 0 && it.frameCount >= 0 && HASH.matches(it.contentSha256))
    }
    private fun DataOutputStream.writeBatch(b: FrozenRecordingBatch) {
        writeUTF(b.recordingId); writeUTF(b.hostSessionId); writeUTF(b.batchSha256); writeLong(b.offset); writeLong(b.endOffset); writeBoolean(b.final)
    }
    private fun DataInputStream.readBatch() = FrozenRecordingBatch(readUTF(), readUTF(), readUTF(), readLong(), readLong(), readBoolean())
    private fun DataOutputStream.writeReceipt(r: MatchedHostReceipt) {
        writeUTF(r.hostSessionId); writeUTF(r.batchSha256); writeLong(r.nextOffset); writeBoolean(r.finalized)
        writeLong(r.receivedAtMs); writeUTF(r.responseBody); writeInt(r.disposition.ordinal); nullable(r.serverReceiptId)
    }
    private fun DataInputStream.readReceipt() = MatchedHostReceipt(readUTF(), readUTF(), readLong(), readBoolean(), readLong(), readUTF(),
        HostDisposition.entries[readInt()], nullable())
    private fun DataOutputStream.writeLegacyBaseline(b: LegacyDeliveryBaseline) {
        writeLong(b.acknowledgedOffset); nullable(b.savedBatchSha256); writeBoolean(b.finalized); writeLong(b.importedAtMs)
    }
    private fun DataInputStream.readLegacyBaseline() = LegacyDeliveryBaseline(readLong(), nullable(), readBoolean(), readLong()).also {
        require(it.acknowledgedOffset >= 0 && it.importedAtMs >= 0 && (it.savedBatchSha256 == null || HASH.matches(it.savedBatchSha256)))
    }
    private fun sha256(bytes: ByteArray) = hex(MessageDigest.getInstance("SHA-256").digest(bytes))
    private fun hex(bytes: ByteArray) = bytes.joinToString("") { "%02x".format(it) }
}
