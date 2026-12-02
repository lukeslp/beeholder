package com.lukesteuber.beeholder.recordings

import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.nio.file.Files
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.KeyGenerator
import kotlin.concurrent.thread

class LazyRecordingStoreTest {
    private val root = Files.createTempDirectory("bee-lazy-source").toFile()
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private val id = UUID.randomUUID().toString()
    private fun store(lazy: Boolean = false, recover: Boolean = false, read: (String) -> Unit = {}) =
        EncryptedRecordingStore(root, key, recoverOpenSessionsOnStartup = recover,
            lazyStartup = lazy, beforeEncryptedRead = read)
    private fun start(id: String = this.id) = RecordingStart(id, "synthetic", 1)
    private fun hash(s: String) = MessageDigest.getInstance("SHA-256").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }
    private fun batch(id: String, end: Long, final: Boolean = true) =
        FrozenRecordingBatch(id, id, hash("$id-$end-$final"), 0, end, final)
    private fun receive(s: EncryptedRecordingStore, b: FrozenRecordingBatch) {
        s.registerFrozenBatch(b)
        s.commitMatchedReceipt(b, MatchedHostReceipt(b.hostSessionId, b.batchSha256, b.endOffset,
            b.final, 10, "{\"next_offset\":${b.endOffset},\"finalized\":${b.final}}"))
    }
    private fun source(frames: Int = 1, received: Boolean = true): EncryptedRecordingStore {
        val s = store(); s.beginSession(start())
        repeat(frames) { n -> s.retainFrame(id, n.toLong(), n.toLong(), n.toLong(), byteArrayOf(7)) }
        s.finishSession(id, "muted")
        if (received) receive(s, batch(id, frames.toLong()))
        return s
    }
    private fun files(): Map<String, String> = root.walkTopDown().filter { it.isFile }.associate {
        it.relativeTo(root).path to MessageDigest.getInstance("SHA-256").digest(it.readBytes()).joinToString("") { b -> "%02x".format(b) }
    }
    private fun tamper(file: File) { val b = file.readBytes(); b[b.lastIndex] = (b.last().toInt() xor 1).toByte(); file.writeBytes(b) }
    private inline fun <reified T : Throwable> fails(block: () -> Unit) {
        try { block() } catch (e: Throwable) { if (e is T) return; throw e }
        throw AssertionError("Expected ${T::class.java.simpleName}")
    }

    @Test fun legacyStartupAuthenticatesHeadersWithoutReadingAudioOrReceipts() {
        source(frames = 2000)
        val before = files()
        val s = store(lazy = true)
        assertEquals(2L, s.encryptedReadCount()) // metadata and end; no persisted index required
        repeat(20) {
            val row = s.listRecordings().single()
            assertTrue(row.verificationPending)
            assertEquals(2000L, row.frameCount) // authenticated header claim, explicitly pending
            assertEquals(2000L, row.retainedBytes)
            assertFalse(row.allSavedAudioReceived)
            assertNull(row.latestReceipt)
            assertTrue(s.receipts(id).isEmpty())
        }
        assertEquals(2L, s.encryptedReadCount())
        fails<RecordingUnavailable> { s.playbackPermit(RecordingCursor(id, 1, 0), hash("unused")) }
        s.configureRetention(RecordingRetentionPolicy(0))
        assertTrue(s.previewAcknowledgedCleanup { false }.items.isEmpty())
        assertTrue(s.expireAcknowledged(Long.MAX_VALUE).isEmpty())
        // Retention configuration is the only intentional write after opening.
        assertEquals(before, files().filterKeys { it != "retention.enc" })
        val verified = s.verifyRecording(id)
        assertFalse(verified.verificationPending)
        assertTrue(verified.allSavedAudioReceived)
        assertTrue(verified.issues.isEmpty())
        val page = s.readFrames(s.openCursor(id), maxFrames = 48)
        assertEquals(48, page.frames.size); assertEquals(48L, page.nextCursor.nextOffset)
        assertEquals(before, files().filterKeys { it != "retention.enc" })
    }

    @Test fun blockedOldVerificationDoesNotBlockNewCaptureOrReceiptAndConcurrentReadersShareWork() {
        source(frames = 3)
        val entered = CountDownLatch(1); val release = CountDownLatch(1)
        val frameReads = AtomicInteger(); val failure = AtomicReference<Throwable?>()
        val s = store(lazy = true) { aad ->
            if (aad.startsWith("$id/") && aad.endsWith(".frame.enc")) {
                frameReads.incrementAndGet(); entered.countDown(); check(release.await(10, TimeUnit.SECONDS))
            }
        }
        val first = thread { try { s.verifyRecording(id) } catch (e: Throwable) { failure.set(e) } }
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        val second = thread { try { s.verifyRecording(id) } catch (e: Throwable) { failure.set(e) } }
        val fresh = UUID.randomUUID().toString(); val completed = CountDownLatch(1)
        val writer = thread {
            try {
                s.beginSession(start(fresh)); s.retainFrame(fresh, 0, 1, 1, byteArrayOf(8))
                s.finishSession(fresh, "muted"); receive(s, batch(fresh, 1))
                assertTrue(s.metadata(fresh).allSavedAudioReceived)
                assertEquals(1, s.readFrames(s.openCursor(fresh)).frames.size)
            } catch (e: Throwable) { failure.set(e) } finally { completed.countDown() }
        }
        try { assertTrue("New source waited for unrelated old verification", completed.await(3, TimeUnit.SECONDS)) }
        finally { release.countDown() }
        first.join(5000); second.join(5000); writer.join(5000)
        failure.get()?.let { throw AssertionError(it) }
        assertFalse(first.isAlive); assertFalse(second.isAlive)
        assertEquals(3, frameReads.get())
        assertFalse(s.metadata(id).verificationPending)
    }

    @Test fun deletionDuringVerificationNeverResurrectsSourceOrCreatesAnEndMarker() {
        val original = store(); original.beginSession(start()); original.retainFrame(id, 0, 1, 1, byteArrayOf(1))
        val entered = CountDownLatch(1); val release = CountDownLatch(1)
        val s = store(lazy = true, recover = true) { aad ->
            if (aad.endsWith(".frame.enc")) { entered.countDown(); check(release.await(10, TimeUnit.SECONDS)) }
        }
        val failure = AtomicReference<Throwable?>()
        val loader = thread { try { s.verifyRecording(id) } catch (e: Throwable) { failure.set(e) } }
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        s.deleteRecording(id, 1)
        release.countDown(); loader.join(5000)
        assertFalse(loader.isAlive); assertTrue(failure.get() is RecordingUnavailable)
        assertTrue(s.listRecordings().isEmpty()); assertTrue(s.metadata(id).deleted)
        assertFalse(File(root, "$id/end.enc").exists())
        fails<RecordingUnavailable> { s.openCursor(id) }
        assertTrue(store(lazy = true).listRecordings().isEmpty())
    }

    @Test fun corruptLegacySourceAndReceiptRemainVisibleButCannotClaimDelivery() {
        source()
        val receipt = File(root, id).listFiles()!!.single { it.name.endsWith(".receipt.enc") }
        tamper(receipt)
        val s = store(lazy = true)
        assertTrue(s.metadata(id).verificationPending)
        val checked = s.verifyRecording(id)
        assertFalse(checked.verificationPending)
        assertTrue(RecordingIssue.DELIVERY_EVIDENCE_UNREADABLE in checked.issues)
        assertFalse(checked.allSavedAudioReceived)
        assertTrue(receipt.exists()); assertTrue(File(root, "$id/0000000000000000.frame.enc").exists())
        val fresh = UUID.randomUUID().toString(); s.beginSession(start(fresh))
        s.retainFrame(fresh, 0, 1, 1, byteArrayOf(2)); s.finishSession(fresh, "muted")
        assertEquals(1, s.readFrames(s.openCursor(fresh)).frames.size)
    }

    @Test fun lazyOpenSessionRetainsOutboxRecoveryBoundaryAndExactLaterImport() {
        val original = store(); original.beginSession(start()); original.retainFrame(id, 0, 1, 1, byteArrayOf(1))
        val s = store(lazy = true)
        assertTrue(s.metadata(id).verificationPending)
        val checked = s.verifyRecording(id)
        assertTrue(checked.awaitingOutboxRecovery); assertNull(checked.end)
        s.beginSession(start()); s.retainFrame(id, 0, 1, 1, byteArrayOf(1)); s.retainFrame(id, 1, 2, 2, byteArrayOf(2))
        s.finishSession(id, "collector_restarted", interrupted = true)
        assertEquals(2L, s.metadata(id).retainedBytes)
        assertTrue(s.metadata(id).interrupted)
    }

    @Test fun oldFinishAndRetentionScanDoNotHoldMonitorAgainstNewSource() {
        val original = store(); original.beginSession(start()); original.retainFrame(id, 0, 1, 1, byteArrayOf(1))
        val entered = CountDownLatch(1); val release = CountDownLatch(1); val block = AtomicBoolean(false)
        val s = store(read = { aad -> if (block.get() && aad.startsWith("$id/") && aad.endsWith(".frame.enc")) {
            entered.countDown(); check(release.await(10, TimeUnit.SECONDS))
        } })
        block.set(true)
        val failure = AtomicReference<Throwable?>()
        val old = thread { try { s.finishSession(id, "collector_restarted", interrupted = true) } catch (e: Throwable) { failure.set(e) } }
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        val done = CountDownLatch(1); val fresh = UUID.randomUUID().toString()
        val writer = thread { try {
            s.beginSession(start(fresh)); s.retainFrame(fresh, 0, 2, 2, byteArrayOf(2)); s.finishSession(fresh, "muted")
        } catch (e: Throwable) { failure.set(e) } finally { done.countDown() } }
        try { assertTrue(done.await(3, TimeUnit.SECONDS)) } finally { release.countDown() }
        old.join(5000); writer.join(5000); failure.get()?.let { throw AssertionError(it) }
        assertEquals("collector_restarted", s.metadata(id).end?.reason)
    }

    @Test fun intermediateAckAuthenticatesImmutablePrefixWhileTailAppends() {
        val original = store(); original.beginSession(start()); original.retainFrame(id, 0, 1, 1, byteArrayOf(1))
        val entered = CountDownLatch(1); val release = CountDownLatch(1); val block = AtomicBoolean(false)
        val s = store(read = { aad -> if (block.get() && aad == "$id/0000000000000000.frame.enc") {
            entered.countDown(); check(release.await(10, TimeUnit.SECONDS))
        } })
        val b = batch(id, 1, false); s.registerFrozenBatch(b); block.set(true)
        val failure = AtomicReference<Throwable?>()
        val ack = thread { try {
            s.commitMatchedReceipt(b, MatchedHostReceipt(id, b.batchSha256, 1, false, 2, "{\"next_offset\":1}"))
        } catch (e: Throwable) { failure.set(e) } }
        assertTrue(entered.await(5, TimeUnit.SECONDS))
        s.retainFrame(id, 1, 2, 2, byteArrayOf(2)); release.countDown(); ack.join(5000)
        failure.get()?.let { throw AssertionError(it) }
        assertFalse(ack.isAlive); assertEquals(1L, s.metadata(id).acknowledgedOffset)
        assertEquals(2L, s.metadata(id).retainedEndOffset)
    }

    @Test fun fullPrefixPreservationAndFinalAckScansAllowUnrelatedNewCapture() {
        source(received = false)
        for (finalAck in listOf(false, true)) {
            val entered = CountDownLatch(1); val release = CountDownLatch(1); val block = AtomicBoolean(false)
            val s = store(read = { aad -> if (block.get() && aad == "$id/0000000000000000.frame.enc") {
                entered.countDown(); check(release.await(10, TimeUnit.SECONDS))
            } })
            val b = batch(id, 1); if (finalAck) s.registerFrozenBatch(b)
            val failure = AtomicReference<Throwable?>(); block.set(true)
            val scanner = thread { try {
                if (finalAck) s.commitMatchedReceipt(b, MatchedHostReceipt(id, b.batchSha256, 1, true, 2,
                    "{\"next_offset\":1,\"finalized\":true}"))
                else s.requireRetainedRange(id, 0, 1)
            } catch (e: Throwable) { failure.set(e) } }
            assertTrue(entered.await(5, TimeUnit.SECONDS))
            val done = CountDownLatch(1); val fresh = UUID.randomUUID().toString()
            val writer = thread { try {
                s.beginSession(start(fresh)); s.retainFrame(fresh, 0, 1, 1, byteArrayOf(3))
                s.finishSession(fresh, "muted"); receive(s, batch(fresh, 1))
            } catch (e: Throwable) { failure.set(e) } finally { done.countDown() } }
            try { assertTrue("Old prefix scan blocked a new source", done.await(3, TimeUnit.SECONDS)) }
            finally { release.countDown() }
            scanner.join(5000); writer.join(5000); failure.get()?.let { throw AssertionError(it) }
            assertFalse(scanner.isAlive); assertTrue(s.metadata(fresh).allSavedAudioReceived)
            if (finalAck) assertTrue(s.metadata(id).allSavedAudioReceived)
        }
    }

    @Test fun pendingLegacyAudioCorruptionCannotAcquirePermitOrEraseEvidence() {
        source()
        val frame = File(root, "$id/0000000000000000.frame.enc"); tamper(frame)
        val before = files(); val s = store(lazy = true)
        assertTrue(s.metadata(id).verificationPending)
        val checked = s.verifyRecording(id)
        assertTrue(RecordingIssue.AUDIO_UNREADABLE_OR_MISSING in checked.issues)
        assertFalse(checked.allSavedAudioReceived)
        fails<RecordingUnavailable> { s.playbackPermit(RecordingCursor(id, 1, 0), hash("unused")) }
        assertEquals(before, files())
    }

    @Test fun unopenedLegacyRecordingsStillCountAgainstCapacityAndRecordingLimit() {
        source()
        val before = files()
        val countBound = EncryptedRecordingStore(root, key, maxRecordings = 1, lazyStartup = true)
        fails<RecordingStorageFull> { countBound.beginSession(start(UUID.randomUUID().toString())) }
        assertEquals(before, files())
        val byteBound = EncryptedRecordingStore(root, key, maxBytes = 1, lazyStartup = true)
        val fresh = UUID.randomUUID().toString(); byteBound.beginSession(start(fresh))
        fails<RecordingStorageFull> { byteBound.retainFrame(fresh, 0, 1, 1, byteArrayOf(4)) }
        assertTrue(File(root, "$id/0000000000000000.frame.enc").exists())
        assertFalse(File(root, "$fresh/0000000000000000.frame.enc").exists())
    }
}
