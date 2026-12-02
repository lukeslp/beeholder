package com.lukesteuber.beeholder.collector

import com.lukesteuber.beeholder.recordings.*
import io.github.pablocollantes.releasethebee.sink.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.crypto.KeyGenerator
import kotlin.concurrent.thread

class DeferredOutboxRecoveryTest {
    @get:Rule val temporary=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private val old="45d74321-b768-4ad6-8ed8-e81327f06513"
    private val fresh="cf733e40-2b79-42fb-a499-6de76a897d53"
    private val sourceRoot get()=File(temporary.root,"library")
    private val queueRoot get()=File(temporary.root,"outbox")
    private fun source(lazy:Boolean=false)=EncryptedRecordingStore(sourceRoot,key,recoverOpenSessionsOnStartup=false,lazyStartup=lazy)
    private fun queue(archive:OutboxRetention,defer:Boolean=false,limit:Long=1024L*1024)=
        DiskOutbox(queueRoot,key,retention=archive,deferExistingRetention=defer,synchronousFinalAckBytes=limit)
    private fun session(id:String)=SessionInfo(id,"synthetic-device",1000)
    private fun frame(text:String,n:Long)=AudioFrame(n,1000+n,text.toByteArray())
    private fun hash(file:File)=MessageDigest.getInstance("SHA-256").digest(file.readBytes()).toList()
    private fun ack(q:DiskOutbox,b:DiskOutbox.Batch)=q.acknowledge(b,b.endOffset,b.final,responseBody=
        JSONObject().put("next_offset",b.endOffset).put("finalized",b.final).toString())
    private fun freshRoundTrip(q:DiskOutbox,s:EncryptedRecordingStore) {
        q.start(session(fresh));q.append(fresh,frame("new-audio",10));q.finish(fresh,"muted")
        val b=q.nextBatch()!!;assertEquals(fresh,b.id);assertTrue(b.final);ack(q,b)
        assertTrue(s.metadata(fresh).allSavedAudioReceived)
    }

    @Test fun blockedOldImportDoesNotBlockNewCaptureOrDeliveryAndFrozenRetryIsExact() {
        val original=source();val q=queue(RetainedOutboxArchive(original))
        q.start(session(old));q.append(old,frame("one",1));val frozen=q.nextBatch()!!
        q.append(old,frame("two",2))
        val flight=File(queueRoot,"$old/flight.enc");val saved=hash(flight)
        val s=source(lazy=true);val adapter=RetainedOutboxArchive(s)
        assertTrue(s.metadata(old).verificationPending)
        val entered=CountDownLatch(1);val release=CountDownLatch(1)
        val delayed=object:OutboxRetention by adapter {
            override fun start(meta:JSONObject,retainedFromOffset:Long) {
                if(meta.getString("id")==old) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
                adapter.start(meta,retainedFromOffset)
            }
        }
        val recovered=queue(delayed,true)
        assertEquals(1,recovered.recoveryPendingSessions());assertNull(recovered.nextBatch())
        val worker=thread(isDaemon=true) {recovered.recoverDeferredRetentions()}
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        try {
            freshRoundTrip(recovered,s)
            assertEquals(saved,hash(flight));assertTrue(File(queueRoot,"$old/0000000000000000.frame.enc").exists())
            assertFalse(s.metadata(old).allSavedAudioReceived)
        } finally {release.countDown();worker.join(5000)}
        assertFalse(worker.isAlive);assertEquals(0,recovered.recoveryPendingSessions());assertEquals(0,recovered.recoveryFailedSessions())
        assertEquals("collector_restarted",s.metadata(old).end!!.reason);assertTrue(s.metadata(old).interrupted)
        val replay=recovered.nextBatch()!!;assertEquals(frozen.encodedBody,replay.encodedBody);ack(recovered,replay)
        val final=recovered.nextBatch()!!;assertTrue(final.final);ack(recovered,final)
        assertTrue(s.metadata(old).allSavedAudioReceived)
        assertEquals(2,s.readFrames(s.openCursor(old)).frames.size)
    }

    @Test fun failedOldVerificationPreservesItsSourceAndFlightButNotGlobalCaptureFailure() {
        val s=source();val adapter=RetainedOutboxArchive(s);val q=queue(adapter)
        q.start(session(old));q.append(old,frame("one",1));val b=q.nextBatch()!!
        val flight=File(queueRoot,"$old/flight.enc");val saved=hash(flight)
        val broken=object:OutboxRetention by adapter {
            override fun start(meta:JSONObject,retainedFromOffset:Long) {
                if(meta.getString("id")==old)throw IOException("synthetic old-source authentication failure")
                adapter.start(meta,retainedFromOffset)
            }
        }
        val recovered=queue(broken,true);recovered.recoverDeferredRetentions()
        assertEquals(1,recovered.recoveryFailedSessions());assertEquals(saved,hash(flight))
        assertThrows(IllegalStateException::class.java) {ack(recovered,b)}
        assertTrue(File(queueRoot,"$old/0000000000000000.frame.enc").exists())
        freshRoundTrip(recovered,s)
        assertNull(recovered.nextBatch());assertEquals(1,recovered.queuedSessions())
    }

    @Test fun deletionDuringDeferredVerificationCannotRepublishOrReplayOldAudio() {
        val s=source();val adapter=RetainedOutboxArchive(s);val q=queue(adapter)
        q.start(session(old));q.append(old,frame("one",1));q.nextBatch()
        val entered=CountDownLatch(1);val release=CountDownLatch(1)
        val delayed=object:OutboxRetention by adapter {
            override fun start(meta:JSONObject,retainedFromOffset:Long) {
                if(meta.getString("id")==old) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
                adapter.start(meta,retainedFromOffset)
            }
        }
        val recovered=queue(delayed,true);val worker=thread(isDaemon=true) {recovered.recoverDeferredRetentions()}
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        try {recovered.ownerDelete(old)} finally {release.countDown();worker.join(5000)}
        assertFalse(worker.isAlive);assertFalse(File(queueRoot,old).exists())
        assertThrows(RecordingUnavailable::class.java) {s.openCursor(old)}
        assertNull(recovered.nextBatch());freshRoundTrip(recovered,s)
    }

    @Test fun oldFinalAcknowledgementAuthenticationDoesNotHoldTheCaptureQueueMonitor() {
        val s=source();val adapter=RetainedOutboxArchive(s)
        val entered=CountDownLatch(1);val release=CountDownLatch(1)
        val delayed=object:OutboxRetention by adapter {
            override fun acknowledged(batch:DiskOutbox.Batch,next:Long,finalized:Boolean,deleted:Boolean,responseBody:String) {
                if(batch.id==old && finalized) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
                adapter.acknowledged(batch,next,finalized,deleted,responseBody)
            }
        }
        val q=queue(delayed);q.start(session(old));q.append(old,frame("one",1));q.finish(old,"muted")
        val b=q.nextBatch()!!;val worker=thread(isDaemon=true) {ack(q,b)}
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        try {
            q.start(session(fresh));q.append(fresh,frame("new-audio",10));q.finish(fresh,"muted")
            assertEquals(2,q.queuedSessions());assertFalse(s.metadata(old).allSavedAudioReceived)
        } finally {release.countDown();worker.join(5000)}
        assertFalse(worker.isAlive);assertTrue(s.metadata(old).allSavedAudioReceived)
        val next=q.nextBatch()!!;assertEquals(fresh,next.id);ack(q,next)
        assertTrue(s.metadata(fresh).allSavedAudioReceived)
    }

    @Test fun slowFinalReceiptLaneLetsNewSmallRecordingReachCompleteReceipt()=slowFinalReceipt(true)
    @Test fun finalFlightWithUnconfirmedMarkerAlsoUsesTheSlowReceiptLane()=slowFinalReceipt(false)
    private fun slowFinalReceipt(finalized:Boolean) {
        val s=source();val adapter=RetainedOutboxArchive(s)
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val complete=CountDownLatch(1)
        val delayed=object:OutboxRetention by adapter {
            override fun acknowledged(batch:DiskOutbox.Batch,next:Long,finalized:Boolean,deleted:Boolean,responseBody:String) {
                if(batch.id==old) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
                adapter.acknowledged(batch,next,finalized,deleted,responseBody)
            }
        }
        val q=queue(delayed,limit=8);q.start(session(old));q.append(old,frame("old-long-audio",1));q.finish(old,"muted")
        val b=q.nextBatch()!!
        assertTrue(q.acknowledgeInBackgroundIfLarge(b,b.endOffset,finalized,false,
            JSONObject().put("next_offset",b.endOffset).put("finalized",finalized).toString()) {ok,_->assertTrue(ok);complete.countDown()})
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        try {
            q.start(session(fresh));q.append(fresh,frame("new",10));q.finish(fresh,"muted")
            val small=q.nextBatch()!!;assertEquals(fresh,small.id);ack(q,small)
            assertTrue(s.metadata(fresh).allSavedAudioReceived);assertFalse(s.metadata(old).allSavedAudioReceived)
        } finally {release.countDown()}
        assertTrue(complete.await(5,TimeUnit.SECONDS));assertEquals(finalized,s.metadata(old).allSavedAudioReceived)
        if(!finalized) {
            val retry=q.nextBatch()!!;assertEquals(b.encodedBody,retry.encodedBody);ack(q,retry)
            assertTrue(s.metadata(old).allSavedAudioReceived)
        }
    }
}
