package com.lukesteuber.beeholder.collector

import com.lukesteuber.beeholder.recordings.*
import io.github.pablocollantes.releasethebee.sink.AudioFrame
import io.github.pablocollantes.releasethebee.sink.DiskOutbox
import io.github.pablocollantes.releasethebee.sink.OutboxRetention
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.util.Base64
import javax.crypto.KeyGenerator

/** Real encrypted library + production adapter + real pending-delivery queue, with crash boundaries. */
class RetainedOutboxArchiveTest {
    @get:Rule val temporary = TemporaryFolder()
    private val id = "45d74321-b768-4ad6-8ed8-e81327f06513"
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private val session = SessionInfo(id, "synthetic-device", 1000)
    private val first = "first-synthetic-audio".toByteArray()
    private val second = "second-synthetic-audio".toByteArray()
    private fun sourceRoot() = File(temporary.root, "library")
    private fun queueRoot() = File(temporary.root, "outbox")
    private fun library(sync: RecordingDurability = RecordingDurability.JVM) =
        EncryptedRecordingStore(sourceRoot(), key, sync, recoverOpenSessionsOnStartup = false)
    private fun queue(store: EncryptedRecordingStore, directorySync: (File) -> Unit = { RecordingDurability.JVM.syncDirectory(it) }) =
        DiskOutbox(queueRoot(), key, syncDirectory = directorySync, retention = RetainedOutboxArchive(store))
    private fun oldQueue(directorySync: (File) -> Unit = { RecordingDurability.JVM.syncDirectory(it) }) =
        DiskOutbox(queueRoot(), key, syncDirectory = directorySync)
    private fun frame(bytes: ByteArray = first, seq: Long = 1) = AudioFrame(seq, 1000 + seq, bytes)
    private fun response(next: Long, finalized: Boolean, deleted: Boolean = false) =
        JSONObject().put("next_offset", next).put("finalized", finalized).put("deleted", deleted).toString()
    private fun ack(q: DiskOutbox, b: DiskOutbox.Batch, finalized: Boolean = b.final) =
        q.acknowledge(b, b.endOffset, finalized, responseBody = response(b.endOffset, finalized))
    private fun audio(s: EncryptedRecordingStore): ByteArray {
        var cursor = s.openCursor(id)
        val result = java.io.ByteArrayOutputStream()
        do {
            val page = s.readFrames(cursor)
            page.frames.forEach { result.write(it.bytes) }
            cursor = page.nextCursor
        } while (!page.atEnd)
        return result.toByteArray()
    }
    private fun outboxFrame(offset: Long = 0) = File(queueRoot(), "$id/%016x.frame.enc".format(offset))
    private fun archiveFrame(offset: Long = 0) = File(sourceRoot(), "$id/%016x.frame.enc".format(offset))
    private inline fun <reified T : Throwable> fails(block: () -> Unit): T {
        try { block() } catch (error: Throwable) {
            if (error is T) return error
            throw AssertionError("Expected ${T::class.java.simpleName}, got ${error.javaClass.simpleName}", error)
        }
        throw AssertionError("Expected ${T::class.java.simpleName}")
    }

    @Test fun finalAckRetiresDeliveryButOfflineSourceAndExactReceiptSurviveProcessRestart() {
        val s = library(); val q = queue(s)
        q.start(session); q.append(id, frame()); q.append(id, frame(second, 2)); q.finish(id, "muted")
        val b = q.nextBatch()!!; val raw = response(b.endOffset, true)
        q.acknowledge(b, b.endOffset, true, responseBody = raw)
        assertEquals(0, q.queuedBytes()); assertNull(q.nextBatch()); assertFalse(File(queueRoot(), id).exists())
        assertArrayEquals(first + second, audio(s)); assertTrue(s.metadata(id).allSavedAudioReceived)
        val restarted = library(); assertNull(queue(restarted).nextBatch())
        val evidence = restarted.receipts(id).single()
        assertEquals(raw, evidence.receipt.responseBody); assertEquals(id, evidence.batch.hostSessionId)
        assertEquals(b.digest, evidence.batch.batchSha256); assertEquals(b.endOffset, evidence.receipt.nextOffset)
        assertTrue(evidence.batch.final); assertTrue(evidence.receipt.finalized)
        assertArrayEquals(first + second, audio(restarted))
    }

    @Test fun intermediateAckPrunesOnlyDeliveryAndRestartContinuesAtExactAckOffset() {
        val s = library(); val q = queue(s)
        q.start(session); q.append(id, frame()); val initial = q.nextBatch()!!
        ack(q, initial, false); assertFalse(outboxFrame().exists()); assertTrue(archiveFrame().exists())
        q.append(id, frame(second, 2))
        val restarted = library(); val recovered = queue(restarted)
        assertTrue(restarted.metadata(id).interrupted); assertArrayEquals(first + second, audio(restarted))
        val final = recovered.nextBatch()!!
        assertEquals(first.size.toLong(), final.body.getLong("offset")); assertTrue(final.final)
        assertArrayEquals(second, Base64.getDecoder().decode(final.body.getJSONArray("frames").getJSONObject(0).getString("data")))
        ack(recovered, final); assertTrue(restarted.metadata(id).allSavedAudioReceived)
        assertArrayEquals(first + second, audio(restarted))
    }

    /** Leave old ack.enc committed, with source still present because its directory sync failed. */
    private fun legacyFinalAckCrash(): DiskOutbox.Batch {
        var armed = false
        val old = oldQueue { dir ->
            RecordingDurability.JVM.syncDirectory(dir)
            if (armed && File(dir, "ack.enc").exists()) { armed = false; throw IOException("synthetic crash after old ACK rename") }
        }
        old.start(session); old.append(id, frame()); old.finish(id, "muted")
        val b = old.nextBatch()!!; armed = true
        fails<IOException> { old.acknowledge(b, b.endOffset, true) }
        assertTrue(outboxFrame().exists()); return b
    }

    @Test fun oldFinalAckImportsSourceBeforeCleanupWithoutInventingExactReceipt() {
        val b = legacyFinalAckCrash(); val s = library(); val q = queue(s)
        assertNull(q.nextBatch()); assertFalse(outboxFrame().exists()); assertArrayEquals(first, audio(s))
        val row = s.metadata(id)
        assertFalse(row.allSavedAudioReceived); assertTrue(s.receipts(id).isEmpty()); assertNull(row.acknowledgedOffset)
        assertEquals(b.endOffset, row.legacyDeliveryBaseline!!.acknowledgedOffset)
        assertTrue(row.legacyDeliveryBaseline.finalized)
        val restarted = library(); assertNull(queue(restarted).nextBatch())
        assertArrayEquals(first, audio(restarted)); assertFalse(restarted.metadata(id).allSavedAudioReceived)
    }

    @Test fun uncertainLegacyBaselineCommitOnFirstImportCanReconcileAgainWithoutLosingSource() {
        legacyFinalAckCrash()
        var fail = true
        val sync = object : RecordingDurability {
            override fun syncFile(output: FileOutputStream) = RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory: File) {
                RecordingDurability.JVM.syncDirectory(directory)
                if (fail && File(directory, "legacy-delivery.enc").exists()) {
                    fail = false; throw IOException("synthetic crash after legacy baseline rename")
                }
            }
        }
        fails<IOException> { queue(library(sync)) }
        assertTrue(outboxFrame().exists()); assertTrue(archiveFrame().exists())
        val restarted = library(); assertNull(queue(restarted).nextBatch())
        assertArrayEquals(first, audio(restarted)); assertFalse(restarted.metadata(id).allSavedAudioReceived)
        assertTrue(restarted.receipts(id).isEmpty()); assertFalse(outboxFrame().exists())
    }

    @Test fun oldAlreadyPrunedPrefixRemainsExplicitlyMissingInRetainedLibrary() {
        val old = oldQueue(); old.start(session); old.append(id, frame()); val delivered = old.nextBatch()!!
        old.acknowledge(delivered, delivered.endOffset, false); assertFalse(outboxFrame().exists())
        old.append(id, frame(second, 2)); old.finish(id, "muted")
        val s = library(); val q = queue(s); val row = s.metadata(id)
        assertEquals(first.size.toLong(), row.missingLegacyPrefixBytes)
        assertEquals(second.size.toLong(), row.retainedBytes); assertArrayEquals(second, audio(s))
        val final = q.nextBatch()!!; assertEquals(first.size.toLong(), final.body.getLong("offset"))
        ack(q, final); assertTrue(s.metadata(id).allSavedAudioReceived)
        val restarted = library(); assertArrayEquals(second, audio(restarted))
        assertEquals(first.size.toLong(), restarted.metadata(id).missingLegacyPrefixBytes)
    }

    @Test fun archiveAuthenticationFailureAfterSendBlocksAckAndPreservesPendingDeliverySource() {
        val s = library(); val q = queue(s); q.start(session); q.append(id, frame()); q.finish(id, "muted")
        val b = q.nextBatch()!!
        val bytes = archiveFrame().readBytes(); bytes[bytes.lastIndex] = (bytes.last().toInt() xor 1).toByte(); archiveFrame().writeBytes(bytes)
        fails<IOException> { ack(q, b) }
        assertTrue(outboxFrame().exists()); assertEquals(first.size.toLong(), q.queuedBytes())
        assertFalse(File(queueRoot(), "$id/ack.enc").exists()); assertTrue(s.receipts(id).isEmpty())
    }

    @Test fun archiveFrameFsyncFailureKeepsOutboxAndRestartRecoversLaterDurableSource() {
        var fail = false
        val sync = object : RecordingDurability {
            override fun syncFile(output: FileOutputStream) {
                if (fail) { fail = false; throw IOException("synthetic archive file-sync crash") }
                RecordingDurability.JVM.syncFile(output)
            }
            override fun syncDirectory(directory: File) = RecordingDurability.JVM.syncDirectory(directory)
        }
        val s = library(sync); val q = queue(s); q.start(session); fail = true
        fails<IOException> { q.append(id, frame()) }
        assertTrue(outboxFrame().exists()); assertFalse(archiveFrame().exists())
        fails<IOException> { q.nextBatch() }
        val restarted = library(); val recovered = queue(restarted)
        assertArrayEquals(first, audio(restarted)); assertTrue(restarted.metadata(id).interrupted)
        // Failed source retention prevented sending, but the outbox had already
        // frozen a nonfinal wire body. End-of-process recovery cannot rebuild it.
        val b = recovered.nextBatch()!!; assertFalse(b.final); ack(recovered, b, false)
        assertFalse(restarted.metadata(id).allSavedAudioReceived)
        val final = recovered.nextBatch()!!; assertTrue(final.final); ack(recovered, final)
        assertTrue(restarted.metadata(id).allSavedAudioReceived); assertArrayEquals(first, audio(restarted))
    }

    @Test fun receiptCommittedBeforeOutboxAckFileCrashIsIdempotentOnRestartCleanup() {
        val s = library(); var fail = false
        val q = queue(s) { dir ->
            RecordingDurability.JVM.syncDirectory(dir)
            if (fail && File(dir, "ack.enc").exists()) { fail = false; throw IOException("synthetic crash after outbox ACK rename") }
        }
        q.start(session); q.append(id, frame()); q.finish(id, "muted"); val b = q.nextBatch()!!; fail = true
        fails<IOException> { ack(q, b) }
        assertTrue(s.metadata(id).allSavedAudioReceived); assertEquals(1, s.receipts(id).size); assertTrue(outboxFrame().exists())
        val restarted = library(); assertNull(queue(restarted).nextBatch())
        assertTrue(restarted.metadata(id).allSavedAudioReceived); assertEquals(1, restarted.receipts(id).size)
        assertArrayEquals(first, audio(restarted)); assertFalse(outboxFrame().exists())
    }

    @Test fun receiptCommitCrashBeforeAnyOutboxAckWriteRetainsExactRetry() {
        var fail = false
        val sync = object : RecordingDurability {
            override fun syncFile(output: FileOutputStream) = RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory: File) {
                RecordingDurability.JVM.syncDirectory(directory)
                if (fail && directory.listFiles().orEmpty().any { it.name.endsWith("receipt.enc") }) {
                    fail = false; throw IOException("synthetic crash after receipt rename")
                }
            }
        }
        val s = library(sync); val q = queue(s); q.start(session); q.append(id, frame()); q.finish(id, "muted")
        val b = q.nextBatch()!!; fail = true
        fails<IOException> { ack(q, b) }
        assertFalse(File(queueRoot(), "$id/ack.enc").exists()); assertTrue(outboxFrame().exists())
        val restarted = library(); val recovered = queue(restarted); val retry = recovered.nextBatch()!!
        assertEquals(b.encodedBody, retry.encodedBody); assertEquals(b.digest, retry.digest)
        ack(recovered, retry); assertEquals(1, restarted.receipts(id).size); assertArrayEquals(first, audio(restarted))
    }

    @Test fun hostExpiredResponseRetiresDeliveryWithoutDeletingIndependentLocalAudio() {
        val s = library(); val q = queue(s); q.start(session); q.append(id, frame()); q.finish(id, "muted")
        val b = q.nextBatch()!!
        val expired = JSONObject(response(0, true, true)).put("audio_expired", true).toString()
        q.acknowledge(b, 0, true, true, expired)
        assertNull(q.nextBatch()); assertArrayEquals(first, audio(s)); assertFalse(s.metadata(id).allSavedAudioReceived)
        assertEquals(HostDisposition.DELETED, s.receipts(id).single().receipt.disposition)
        val restarted = library(); assertNull(queue(restarted).nextBatch()); assertArrayEquals(first, audio(restarted))
    }

    @Test fun explicitOwnerDiscardPermanentlyFencesPlaybackAndQueueReplay() {
        val s = library(); val q = queue(s); q.start(session); q.append(id, frame()); val cursor = s.openCursor(id)
        q.finish(id, "owner_deleted", true)
        fails<RecordingUnavailable> { s.readFrames(cursor) }; assertFalse(archiveFrame().exists()); assertFalse(outboxFrame().exists())
        val discard = q.nextBatch()!!; assertTrue(discard.discard)
        q.acknowledge(discard, 0, true, true, response(0, true, true))
        val restarted = library(); val recovered = queue(restarted)
        recovered.start(session); recovered.append(id, frame())
        assertNull(recovered.nextBatch()); fails<RecordingUnavailable> { restarted.openCursor(id) }
        assertTrue(restarted.listRecordings().isEmpty())
    }

    @Test fun uncertainDiscardCommitCannotBeBypassedByRepeatedFinishOrNextBatch() {
        var fail = false
        val sync = object : RecordingDurability {
            override fun syncFile(output: FileOutputStream) = RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory: File) {
                RecordingDurability.JVM.syncDirectory(directory)
                if (fail && File(directory, "$id.enc").exists()) { fail = false; throw IOException("synthetic tombstone sync failure") }
            }
        }
        val s = library(sync); val q = queue(s); q.start(session); q.append(id, frame()); fail = true
        fails<IOException> { q.finish(id, "owner_deleted", true) }
        fails<IOException> { q.finish(id, "owner_deleted", true) }
        assertTrue(outboxFrame().exists())
        fails<IOException> { q.nextBatch() }; assertTrue(outboxFrame().exists())
        val restarted = library(); val recovered = queue(restarted)
        val discard = recovered.nextBatch()!!; assertTrue(discard.discard)
        recovered.acknowledge(discard, 0, true, true, response(0, true, true))
        assertNull(recovered.nextBatch()); fails<RecordingUnavailable> { restarted.openCursor(id) }
    }

    @Test fun duplicateOldAckWithNewerFlightDoesNotDisplaceOrParkNewDelivery() {
        val s = library(); val q = queue(s); q.start(session); q.append(id, frame())
        val old = q.nextBatch()!!; ack(q, old, false)
        q.append(id, frame(second, 2)); val newer = q.nextBatch()!!
        assertEquals(0, ack(q, old, false)); assertEquals(newer.encodedBody, q.nextBatch()!!.encodedBody)
        assertEquals(1, s.receipts(id).size); ack(q, newer, false)
        q.finish(id, "muted"); ack(q, q.nextBatch()!!)
        assertTrue(s.metadata(id).allSavedAudioReceived); assertArrayEquals(first + second, audio(s))
    }

    @Test fun processCrashBetweenOutboxAppendAndArchiveCallbackImportsExactLaterPrefix() {
        val s = library(); val adapter = RetainedOutboxArchive(s); var fail = false
        val boundary = object : OutboxRetention by adapter {
            override fun frame(id: String, offset: Long, sequence: Long, capturedAtMs: Long, bytes: ByteArray) {
                if (fail) throw IOException("synthetic process crash before archive callback")
                adapter.frame(id, offset, sequence, capturedAtMs, bytes)
            }
        }
        val q = DiskOutbox(queueRoot(), key, retention = boundary)
        q.start(session); q.append(id, frame()); fail = true
        fails<IOException> { q.append(id, frame(second, 2)) }
        val restarted = library(); val recovered = queue(restarted)
        assertTrue(restarted.metadata(id).interrupted); assertArrayEquals(first + second, audio(restarted))
        ack(recovered, recovered.nextBatch()!!); assertTrue(restarted.metadata(id).allSavedAudioReceived)
    }
}
