package com.lukesteuber.beeholder.recordings

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.nio.file.Files
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import kotlin.concurrent.thread

class EncryptedRecordingStoreTest {
    private val id = "e7e170d4-1e4b-4f85-8dbd-99562c620e53"
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private val root = Files.createTempDirectory("beeholder-source-test").toFile().apply { deleteOnExit() }
    private var now = 10000L
    private fun store(sync: RecordingDurability = RecordingDurability.JVM, k: SecretKey = key, max: Long = 1024 * 1024) =
        EncryptedRecordingStore(root, k, sync, { now }, max)
    private fun start(base: Long = 0) = RecordingStart(id, "synthetic-device", 1000, retainedFromOffset = base)
    private fun batch(offset: Long, end: Long, final: Boolean = false, digest: String = hash("batch-$offset-$end-$final")) =
        FrozenRecordingBatch(id, id, digest, offset, end, final)
    private fun receipt(b: FrozenRecordingBatch, final: Boolean = b.final, disposition: HostDisposition = HostDisposition.RECEIVED) =
        MatchedHostReceipt(id, b.batchSha256, if (disposition == HostDisposition.RECEIVED) b.endOffset else 0,
            final, now, "{\"next_offset\":${b.endOffset},\"finalized\":$final}", disposition)
    private fun hash(value: String) = MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString("") { "%02x".format(it) }
    private fun append(s: EncryptedRecordingStore, offset: Long, value: String, seq: Long = offset) =
        s.retainFrame(id, offset, seq, 1000 + seq, value.toByteArray())
    private fun saved(s: EncryptedRecordingStore, b: FrozenRecordingBatch, final: Boolean = b.final) {
        s.registerFrozenBatch(b); s.commitMatchedReceipt(b, receipt(b, final))
    }
    private inline fun <reified T : Throwable> fails(block: () -> Unit): T {
        try { block() } catch (error: Throwable) {
            if (error is T) return error
            throw AssertionError("Expected ${T::class.java.simpleName}, got ${error.javaClass.simpleName}", error)
        }
        throw AssertionError("Expected ${T::class.java.simpleName}")
    }
    private fun frameFile(offset: Long) = File(root, "$id/%016x.frame.enc".format(offset))
    private fun tamper(file: File) { val bytes = file.readBytes(); bytes[bytes.lastIndex] = (bytes.last().toInt() xor 1).toByte(); file.writeBytes(bytes) }

    @Test fun hostExpiryAfterFinalReceiptNeverExpiresTheSolePhoneCopyEvenWithClockRollback() {
        val s=store();s.beginSession(start());append(s,0,"phone-only-copy");s.finishSession(id,"muted")
        val final=batch(0,15,true);saved(s,final)
        assertTrue(s.metadata(id).allSavedAudioReceived)
        now-=1000
        s.commitMatchedReceipt(final,MatchedHostReceipt(id,final.batchSha256,0,true,now,
            "{\"next_offset\":0,\"finalized\":true,\"deleted\":true,\"audio_expired\":true}",HostDisposition.DELETED))
        s.configureRetention(RecordingRetentionPolicy(0))
        assertTrue(s.expireAcknowledged(now+2000).isEmpty())
        val restarted=store()
        assertFalse(restarted.metadata(id).allSavedAudioReceived)
        assertEquals(HostDisposition.DELETED,restarted.metadata(id).latestReceipt?.receipt?.disposition)
        assertEquals("phone-only-copy",restarted.readFrames(restarted.openCursor(id)).frames.single().bytes.toString(Charsets.UTF_8))
        assertTrue(restarted.expireAcknowledged(now+2000).isEmpty())
    }

    @Test fun encryptedSourceAndIndependentMetadataSurviveAckAndRestart() {
        val s = store(); s.beginSession(start()); append(s, 0, "synthetic-audio"); append(s, 15, "second")
        val end = s.finishSession(id, "muted", 3000)
        assertEquals(hash("synthetic-audiosecond"), end.contentSha256)
        assertEquals(21, end.retainedEndOffset)
        assertEquals(2, end.frameCount)
        val b = batch(0, 21, true); saved(s, b)
        val meta = s.metadata(id)
        assertTrue(meta.allSavedAudioReceived); assertEquals(21, meta.retainedBytes)
        assertEquals(1000L, meta.firstCapturedAtMs); assertEquals(1015L, meta.lastCapturedAtMs)
        assertEquals(id, meta.recordingId); assertTrue(meta.issues.isEmpty())
        root.walkTopDown().filter { it.isFile }.forEach {
            val disk = it.readBytes().toString(Charsets.ISO_8859_1)
            assertFalse(disk.contains("synthetic-audio")); assertFalse(disk.contains("synthetic-device"))
        }
        val restarted = store()
        val page = restarted.readFrames(restarted.openCursor(id))
        assertEquals("synthetic-audiosecond", page.frames.joinToString("") { it.bytes.toString(Charsets.UTF_8) })
        assertEquals(listOf(0L, 15L), page.frames.map { it.offset }); assertTrue(page.atEnd)
        assertEquals(1, restarted.receipts(id).size); assertTrue(restarted.metadata(id).allSavedAudioReceived)
        assertEquals(receipt(b).responseBody, restarted.receipts(id).single().receipt.responseBody)
    }

    @Test fun intermediateAckNeverRetiresLocalBytesAndOnlyExactFinalMarkerMeansReceived() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); saved(s, batch(0, 3))
        assertFalse(s.metadata(id).allSavedAudioReceived)
        append(s, 3, "two"); s.finishSession(id, "muted")
        val final = batch(3, 6, true)
        s.registerFrozenBatch(final); s.commitMatchedReceipt(final, receipt(final, false))
        assertFalse(s.metadata(id).allSavedAudioReceived)
        // A lost final-marker ACK retries the exact frozen request after restart.
        val restarted = store(); restarted.registerFrozenBatch(final)
        restarted.commitMatchedReceipt(final, receipt(final, true)); restarted.commitMatchedReceipt(final, receipt(final, true))
        assertTrue(restarted.metadata(id).allSavedAudioReceived)
        assertEquals(3, restarted.receipts(id).size)
        assertEquals(2, restarted.readFrames(restarted.openCursor(id)).frames.size)
    }

    @Test fun mismatchedReceiptAndFrozenOrderNeverAuthorizeCleanup() {
        val s = store(); s.beginSession(start()); append(s, 0, "onetwo"); val first = batch(0, 6)
        s.registerFrozenBatch(first)
        fails<IllegalArgumentException> { s.registerFrozenBatch(batch(0, 6, digest = hash("replacement"))) }
        fails<IllegalArgumentException> { s.commitMatchedReceipt(first, receipt(first).copy(hostSessionId = UUID.randomUUID().toString())) }
        fails<IllegalArgumentException> { s.commitMatchedReceipt(first, receipt(first).copy(batchSha256 = hash("other"))) }
        fails<IllegalArgumentException> { s.commitMatchedReceipt(first, receipt(first).copy(nextOffset = 5)) }
        fails<IllegalArgumentException> { s.commitMatchedReceipt(first, receipt(first).copy(finalized = true)) }
        assertTrue(s.receipts(id).isEmpty()); assertTrue(frameFile(0).exists())
        s.commitMatchedReceipt(first, receipt(first))
        fails<IllegalArgumentException> { s.registerFrozenBatch(batch(0, 6, digest = hash("new-out-of-order"))) }
    }

    private class FailureSync : RecordingDurability {
        var failFile = false
        var failDirectory = false
        override fun syncFile(output: FileOutputStream) {
            if (failFile) { failFile = false; throw IOException("synthetic file-sync failure") }
            RecordingDurability.JVM.syncFile(output)
        }
        override fun syncDirectory(directory: File) {
            if (failDirectory) { failDirectory = false; throw IOException("synthetic directory-sync failure") }
            RecordingDurability.JVM.syncDirectory(directory)
        }
    }

    @Test fun interruptedEncryptedTemporaryWriteDoesNotExtendCommittedPrefix() {
        val sync = FailureSync(); val s = store(sync); s.beginSession(start()); append(s, 0, "one")
        sync.failFile = true
        fails<IOException> { append(s, 3, "uncommitted") }
        fails<RecordingUnavailable> { append(s, 3, "retry") }
        assertTrue(s.metadata(id).issues.contains(RecordingIssue.STORAGE_RECOVERY_REQUIRED))
        val restarted = store(); val meta = restarted.metadata(id)
        assertTrue(meta.interrupted); assertEquals("collector_restarted", meta.end!!.reason)
        assertEquals(3, meta.retainedBytes); assertEquals(1, meta.frameCount)
        assertEquals("one", restarted.readFrames(restarted.openCursor(id)).frames.single().bytes.toString(Charsets.UTF_8))
        assertTrue(File(root, "$id/0000000000000003.frame.enc.tmp").exists())
    }

    @Test fun renameFollowedByUncertainDirectorySyncRecoversCommittedFrameWithoutDuplication() {
        val sync = FailureSync(); val s = store(sync); s.beginSession(start()); append(s, 0, "one")
        sync.failDirectory = true
        fails<IOException> { append(s, 3, "two") }
        assertTrue(frameFile(3).exists()); fails<RecordingUnavailable> { append(s, 3, "two") }
        val restarted = store(); assertEquals(6, restarted.metadata(id).retainedBytes)
        assertEquals(2, restarted.readFrames(restarted.openCursor(id)).frames.size)
        assertTrue(restarted.metadata(id).interrupted)
    }

    @Test fun receiptDurabilityFailureDoesNotReturnPermitOrRemoveSoleSource() {
        val sync = FailureSync(); val s = store(sync); s.beginSession(start()); append(s, 0, "one")
        s.finishSession(id, "muted"); val b = batch(0, 3, true); s.registerFrozenBatch(b)
        var cleaned = false; sync.failDirectory = true
        fails<IOException> { s.commitMatchedReceipt(b, receipt(b)); cleaned = true }
        assertFalse(cleaned); assertTrue(frameFile(0).exists())
        fails<RecordingUnavailable> { s.commitMatchedReceipt(b, receipt(b)) }
        val restarted = store(); assertTrue(restarted.metadata(id).allSavedAudioReceived)
        restarted.commitMatchedReceipt(b, receipt(b)); assertEquals(1, restarted.receipts(id).size)
    }

    @Test fun legacyMissingPrefixIsHonestAndBaselineDoesNotInventExactReceipt() {
        val s = store(); s.beginSession(start(base = 20)); append(s, 20, "remaining")
        val legacyDigest = hash("old-frozen")
        s.importLegacyDeliveryBaseline(id, 20, legacyDigest, false)
        s.finishSession(id, "legacy_interrupted", interrupted = true)
        assertEquals(20, s.metadata(id).missingLegacyPrefixBytes); assertEquals(9, s.metadata(id).retainedBytes)
        assertFalse(s.metadata(id).allSavedAudioReceived); assertNull(s.metadata(id).acknowledgedOffset)
        val b = batch(20, 29, true); saved(s, b)
        val restarted = store(); assertTrue(restarted.metadata(id).allSavedAudioReceived)
        assertEquals(20, restarted.openCursor(id).nextOffset)
        assertEquals(20, restarted.metadata(id).legacyDeliveryBaseline!!.acknowledgedOffset)
    }

    @Test fun legacyAckAheadOfRemainingFramesSupportsExactFinalRetry() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); append(s, 3, "two")
        s.finishSession(id, "muted"); val oldFinal = batch(0, 6, true)
        s.importLegacyDeliveryBaseline(id, 6, oldFinal.batchSha256, false)
        s.registerFrozenBatch(oldFinal); s.commitMatchedReceipt(oldFinal, receipt(oldFinal))
        assertTrue(store().metadata(id).allSavedAudioReceived)
        assertEquals(2, store().readFrames(store().openCursor(id)).frames.size)
    }

    @Test fun duplicateFrameImportChecksExactMetadataAndBytes() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); append(s, 0, "one")
        fails<IllegalArgumentException> { append(s, 0, "ONE") }
        fails<IllegalArgumentException> { append(s, 0, "one", seq = 1) }
        fails<IllegalArgumentException> { append(s, 4, "gap") }
        assertEquals(1, s.metadata(id).frameCount); append(s, 3, "two")
        s.finishSession(id, "muted"); fails<IllegalStateException> { append(s, 6, "late") }
    }

    @Test fun boundedReadAndConcurrentAppendPreserveSourceOrder() {
        val s = store(); s.beginSession(start())
        val begin = CountDownLatch(1); val failure = AtomicReference<Throwable?>(null)
        val writer = thread {
            begin.await()
            try { repeat(120) { n -> s.retainFrame(id, n * 8192L, n.toLong(), n * 64L, ByteArray(8192) { n.toByte() }) } }
            catch (error: Throwable) { failure.set(error) }
        }
        var cursor = s.openCursor(id); var count = 0; begin.countDown()
        while (writer.isAlive || cursor.nextOffset < s.metadata(id).retainedEndOffset) {
            val page = s.readFrames(cursor, maxFrames = 3, maxBytes = 16384)
            assertTrue(page.frames.size <= 2)
            page.frames.forEach { frame -> assertEquals(count.toLong(), frame.sequence); assertTrue(frame.bytes.all { it == count.toByte() }); count++ }
            cursor = page.nextCursor
            Thread.yield()
        }
        writer.join(); failure.get()?.let { throw AssertionError(it) }
        assertEquals(120, count); s.finishSession(id, "muted")
    }

    @Test fun deletionFencesCursorAndNeverReusesUuidAfterRestart() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); val cursor = s.openCursor(id)
        val decodedResult = s.readFrames(cursor)
        s.deleteRecording(id, cursor.generation)
        fails<RecordingUnavailable> { s.requireCurrent(decodedResult.nextCursor) }
        fails<RecordingUnavailable> { s.readFrames(cursor) }
        fails<RecordingUnavailable> { s.beginSession(start()) }
        assertFalse(frameFile(0).exists()); assertTrue(s.listRecordings().isEmpty())
        assertEquals(2, s.metadata(id).generation)
        val restarted = store(); fails<RecordingUnavailable> { restarted.beginSession(start()) }
        fails<RecordingUnavailable> { restarted.openCursor(id) }
    }

    @Test fun failedDeletionFencesActivePlayerBeforeRemovingAnySource() {
        val sync = FailureSync(); val s = store(sync); s.beginSession(start()); append(s, 0, "one")
        val cursor = s.openCursor(id); sync.failDirectory = true
        fails<IOException> { s.deleteRecording(id, cursor.generation) }
        assertTrue(frameFile(0).exists()); fails<RecordingUnavailable> { s.requireCurrent(cursor) }
        fails<RecordingUnavailable> { s.deleteRecording(id, cursor.generation) }
        val restarted = store(); fails<RecordingUnavailable> { restarted.openCursor(id) }
        assertTrue(frameFile(0).exists()) // Durable tombstone wins; later explicit cleanup may remove ciphertext.
    }

    @Test fun defaultRetentionIsForeverAndExpiryRequiresCompleteAckAndUnpinnedRecord() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); s.finishSession(id, "muted")
        assertNull(s.retentionPolicy().acknowledgedAudioRetentionMs)
        assertTrue(s.expireAcknowledged(Long.MAX_VALUE).isEmpty())
        s.configureRetention(RecordingRetentionPolicy(100))
        saved(s, batch(0, 3)); assertTrue(s.expireAcknowledged(Long.MAX_VALUE).isEmpty())
        val final = batch(3, 3, true); saved(s, final)
        s.setPinned(id, 1, true); assertTrue(s.expireAcknowledged(10100).isEmpty())
        s.setPinned(id, 1, false); assertTrue(s.expireAcknowledged(10099).isEmpty())
        assertEquals(listOf(id), s.expireAcknowledged(10100))
        fails<RecordingUnavailable> { s.openCursor(id) }
    }

    @Test fun hostDeletionPreservesLocalAudioAndNeverClaimsReceivedOrExpiresIt() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); s.finishSession(id, "muted")
        val b = batch(0, 3, true); s.registerFrozenBatch(b)
        val permit = s.commitMatchedReceipt(b, receipt(b, true, HostDisposition.DELETED))
        assertEquals(HostDisposition.DELETED, permit.disposition)
        assertFalse(s.metadata(id).allSavedAudioReceived); assertNull(s.metadata(id).acknowledgedOffset)
        s.configureRetention(RecordingRetentionPolicy(0)); assertTrue(s.expireAcknowledged().isEmpty())
        assertEquals(1, store().readFrames(store().openCursor(id)).frames.size)
    }

    @Test fun wrongKeyAndAllCorruptMetadataProduceVisibleRowsWithoutDeletingEvidence() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); s.finishSession(id, "muted")
        val wrong = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
        val unreadable = store(k = wrong)
        assertEquals(1, unreadable.listRecordings().size)
        assertEquals(setOf(RecordingIssue.METADATA_UNREADABLE), unreadable.metadata(id).issues)
        fails<RecordingUnavailable> { unreadable.openCursor(id) }
        assertTrue(frameFile(0).exists()); assertEquals(1, store().readFrames(store().openCursor(id)).frames.size)
        tamper(File(root, "$id/meta.enc")); val corrupt = store()
        assertNull(corrupt.metadata(id).start); assertTrue(frameFile(0).exists())
    }

    @Test fun allCorruptAudioRetainsMetadataAndHonestUndecodableState() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); s.finishSession(id, "muted"); saved(s, batch(0, 3, true))
        tamper(frameFile(0)); val restarted = store(); val row = restarted.metadata(id)
        assertNotNull(row.start); assertEquals(0, row.frameCount)
        assertTrue(row.issues.contains(RecordingIssue.AUDIO_UNREADABLE_OR_MISSING)); assertFalse(row.allSavedAudioReceived)
        val page = restarted.readFrames(restarted.openCursor(id)); assertTrue(page.frames.isEmpty()); assertTrue(page.issues.isNotEmpty())
        assertTrue(frameFile(0).exists())
    }

    @Test fun framePathAadRejectsCiphertextTransplantAndPreservesVerifiedPrefix() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); append(s, 3, "two"); s.finishSession(id, "muted")
        frameFile(3).writeBytes(frameFile(0).readBytes())
        val restarted = store(); assertEquals(3, restarted.metadata(id).retainedBytes)
        assertEquals(1, restarted.readFrames(restarted.openCursor(id)).frames.size)
        assertTrue(restarted.metadata(id).issues.contains(RecordingIssue.AUDIO_UNREADABLE_OR_MISSING))
    }

    @Test fun corruptedReceiptCannotBecomeReceivedAndDoesNotAffectSourceLifetime() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); s.finishSession(id, "muted"); saved(s, batch(0, 3, true))
        File(root, id).listFiles()!!.single { it.name.endsWith("receipt.enc") }.let(::tamper)
        val restarted = store(); assertFalse(restarted.metadata(id).allSavedAudioReceived)
        assertTrue(restarted.metadata(id).issues.contains(RecordingIssue.DELIVERY_EVIDENCE_UNREADABLE))
        assertEquals(1, restarted.readFrames(restarted.openCursor(id)).frames.size)
    }

    @Test fun storageFullStopsAppendWithoutEvictingUnacknowledgedAudio() {
        val s = store(max = 400); s.beginSession(start()); append(s, 0, "one")
        fails<RecordingStorageFull> { s.retainFrame(id, 3, 1, 1, ByteArray(8192)) }
        assertTrue(frameFile(0).exists()); assertFalse(frameFile(3).exists())
        assertEquals(3, store().metadata(id).retainedBytes)
    }

    @Test fun appendNeverRereadsEarlierAudioAndFinishDetectsRuntimeTamper() {
        val s = store(); s.beginSession(start()); append(s, 0, "one"); tamper(frameFile(0))
        append(s, 3, "two") // Appending remains bounded to the new notification.
        assertTrue(frameFile(3).exists())
        fails<Exception> { s.finishSession(id, "muted") }
        assertTrue(s.metadata(id).issues.contains(RecordingIssue.AUDIO_UNREADABLE_OR_MISSING))
    }

    @Test fun tamperAfterSendPreventsAckPermitAndPreservesOutboxCleanupBoundary() {
        val s = store(); s.beginSession(start()); append(s, 0, "one")
        val b = batch(0, 3); s.registerFrozenBatch(b); tamper(frameFile(0))
        var retiredOutbox = false
        fails<RecordingUnavailable> { s.commitMatchedReceipt(b, receipt(b)); retiredOutbox = true }
        assertFalse(retiredOutbox); assertTrue(s.receipts(id).isEmpty()); assertTrue(frameFile(0).exists())
    }

    @Test fun explicitIndexBoundStopsCaptureWithoutEvictionAndAllowsExactDuplicate() {
        val s = EncryptedRecordingStore(root, key, clock = { now }, maxFramesPerRecording = 1)
        s.beginSession(start()); append(s, 0, "one"); append(s, 0, "one")
        fails<RecordingStorageFull> { append(s, 3, "two") }
        assertTrue(frameFile(0).exists()); assertEquals(3, s.metadata(id).retainedBytes)
    }

    @Test fun unreadableDeletionMarkerNeverResurrectsCiphertextLeftByInterruptedCleanup() {
        val sync = FailureSync(); val s = store(sync); s.beginSession(start()); append(s, 0, "one")
        sync.failDirectory = true
        fails<IOException> { s.deleteRecording(id, 1) }
        tamper(File(root, "tombstones/$id.enc"))
        val restarted = store()
        assertTrue(restarted.listRecordings().isEmpty())
        fails<RecordingUnavailable> { restarted.beginSession(start()) }
        fails<RecordingUnavailable> { restarted.openCursor(id) }
        assertTrue(restarted.metadata(id).issues.contains(RecordingIssue.TOMBSTONE_UNREADABLE))
        assertTrue(frameFile(0).exists())
    }

    @Test fun deferredRecoveryImportsOutboxWritesBeyondArchiveAndDelayedMutedEnd() {
        val s = store(); s.beginSession(start()); append(s, 0, "one")
        // Process dies after the next outbox source/end commit, before its archive callbacks.
        val restarted = EncryptedRecordingStore(root, key, clock = { now }, recoverOpenSessionsOnStartup = false)
        assertNull(restarted.metadata(id).end)
        assertTrue(restarted.metadata(id).awaitingOutboxRecovery)
        assertTrue(restarted.metadata(id).interrupted)
        restarted.beginSession(start()); append(restarted, 0, "one"); append(restarted, 3, "two")
        restarted.finishSession(id, "muted", 3000)
        assertFalse(restarted.metadata(id).awaitingOutboxRecovery)
        assertFalse(restarted.metadata(id).interrupted)
        saved(restarted, batch(0, 6, true))
        val final = store().metadata(id)
        assertEquals("muted", final.end!!.reason); assertEquals(6, final.retainedBytes)
        assertTrue(final.allSavedAudioReceived)
    }

    @Test fun deferredRecoveryWithoutDurableEndClosesExactImportedPrefixAsInterrupted() {
        val s = store(); s.beginSession(start()); append(s, 0, "one")
        val restarted = EncryptedRecordingStore(root, key, clock = { now }, recoverOpenSessionsOnStartup = false)
        append(restarted, 3, "two"); restarted.finishSession(id, "collector_restarted", interrupted = true)
        val final = store().metadata(id)
        assertTrue(final.interrupted); assertEquals(6, final.retainedBytes)
        assertEquals(hash("onetwo"), final.end!!.contentSha256)
    }
}
