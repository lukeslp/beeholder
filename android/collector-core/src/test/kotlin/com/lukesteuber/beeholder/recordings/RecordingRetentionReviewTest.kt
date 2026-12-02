package com.lukesteuber.beeholder.recordings

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread
import javax.crypto.KeyGenerator

class RecordingRetentionReviewTest {
    @get:Rule val temp=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private var now=10_000L
    private fun store(root:File=temp.newFolder(),sync:RecordingDurability=RecordingDurability.JVM)=EncryptedRecordingStore(root,key,sync,{now})
    private fun add(s:EncryptedRecordingStore,id:String=UUID.randomUUID().toString(),received:Boolean=true,ended:Boolean=true,pin:Boolean=false,interrupted:Boolean=false,prefix:Long=0):String {
        s.beginSession(RecordingStart(id,"synthetic-device",1000,retainedFromOffset=prefix))
        s.retainFrame(id,prefix,1,1000,"abc".toByteArray())
        if(ended)s.finishSession(id,"synthetic-finished",now,interrupted)
        if(received) {
            val batch=FrozenRecordingBatch(id,id,hash(id),prefix,prefix+3,ended)
            s.registerFrozenBatch(batch)
            s.commitMatchedReceipt(batch,MatchedHostReceipt(id,batch.batchSha256,prefix+3,ended,now,"{\"next_offset\":${prefix+3},\"finalized\":$ended}"))
        }
        if(pin)s.setPinned(id,1,true)
        return id
    }
    @Test fun noExpiryIsTheDefaultAndSavingAnAgeRuleNeverCleans() {
        val s=store();val id=add(s)
        assertNull(s.retentionState().policy.acknowledgedAudioRetentionMs)
        assertTrue(s.previewAcknowledgedCleanup {false}.items.isEmpty())
        val before=s.retentionState();s.configureReviewedRetention(before.revision,RecordingRetentionPolicy(0))
        assertFalse(s.metadata(id).deleted)
        assertEquals(1,s.previewAcknowledgedCleanup {false}.items.size)
    }
    @Test fun previewIncludesOnlyAcknowledgedCompleteUnpinnedCopiesOutsideTheQueue() {
        val s=store();val eligible=add(s);val queued=add(s)
        add(s,pin=true);add(s,received=false);add(s,ended=false);add(s,interrupted=true);add(s,prefix=5)
        s.configureRetention(RecordingRetentionPolicy(0))
        val preview=s.previewAcknowledgedCleanup {it==queued}
        assertEquals(listOf(eligible),preview.items.map {it.recordingId});assertEquals(3,preview.bytes)
        assertFalse(s.metadata(eligible).deleted)
        assertEquals(listOf(eligible),s.removeReviewedAcknowledgedCopies(preview.id) {it==queued})
        assertTrue(s.metadata(eligible).deleted);assertFalse(s.metadata(queued).deleted)
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {false}}
    }
    @Test fun pinThenUnpinCannotReviveTheEarlierPreview() {
        val s=store();val id=add(s);s.configureRetention(RecordingRetentionPolicy(0))
        val preview=s.previewAcknowledgedCleanup {false}
        s.setPinned(id,1,true);s.setPinned(id,1,false)
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {false}}
        assertFalse(s.metadata(id).deleted)
    }
    @Test fun aNewCaptureOrPolicyChangeInvalidatesBeforeAnyCopyIsRemoved() {
        val s=store();val id=add(s);s.configureRetention(RecordingRetentionPolicy(0))
        val old=s.previewAcknowledgedCleanup {false};add(s,received=false,ended=false)
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(old.id) {false}}
        val next=s.previewAcknowledgedCleanup {false};s.configureRetention(RecordingRetentionPolicy())
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(next.id) {false}}
        assertFalse(s.metadata(id).deleted)
    }
    @Test fun deliveryExclusionAppearingAfterPreviewDeniesAllRemoval() {
        val s=store();val first=add(s);val second=add(s);s.configureRetention(RecordingRetentionPolicy(0))
        val preview=s.previewAcknowledgedCleanup {false}
        assertThrows(IllegalArgumentException::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {it==second}}
        assertFalse(s.metadata(first).deleted);assertFalse(s.metadata(second).deleted)
    }
    @Test fun ageUsesTheReviewedReceiptClockAndNeverAddsNewlyOldEnoughCopies() {
        val s=store();val first=add(s);s.configureRetention(RecordingRetentionPolicy(1000))
        now+=1000;val second=add(s);val preview=s.previewAcknowledgedCleanup {false}
        assertEquals(listOf(first),preview.items.map {it.recordingId})
        now+=1000
        assertEquals(listOf(first),s.removeReviewedAcknowledgedCopies(preview.id) {false})
        assertFalse(s.metadata(second).deleted)
    }
    @Test fun expiredRolledBackAndRestartedPreviewsCannotAuthorizeDeletion() {
        val root=temp.newFolder();val s=store(root);val id=add(s);s.configureRetention(RecordingRetentionPolicy(0))
        val expired=s.previewAcknowledgedCleanup {false};now+=60_001
        assertThrows(IllegalArgumentException::class.java){s.removeReviewedAcknowledgedCopies(expired.id) {false}}
        val rolled=s.previewAcknowledgedCleanup {false};now--
        assertThrows(IllegalArgumentException::class.java){s.removeReviewedAcknowledgedCopies(rolled.id) {false}}
        val old=s.previewAcknowledgedCleanup {false};val restarted=store(root)
        assertThrows(RecordingUnavailable::class.java){restarted.removeReviewedAcknowledgedCopies(old.id) {false}}
        assertFalse(restarted.metadata(id).deleted)
    }
    @Test fun hostDeletionReceiptAfterPreviewProtectsTheRemainingPhoneSource() {
        val s=store();val id=add(s);s.configureRetention(RecordingRetentionPolicy(0));val preview=s.previewAcknowledgedCleanup {false}
        val batch=FrozenRecordingBatch(id,id,hash(id),0,3,true)
        s.commitMatchedReceipt(batch,MatchedHostReceipt(id,batch.batchSha256,0,true,now,"{\"deleted\":true}",HostDisposition.DELETED))
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {false}}
        assertTrue(s.previewAcknowledgedCleanup {false}.items.isEmpty());assertFalse(s.metadata(id).deleted)
    }
    @Test fun policyRevisionRejectsAnOldReviewEvenWhenTheRuleReturnsToTheSameValue() {
        val s=store();val state=s.retentionState()
        s.configureRetention(RecordingRetentionPolicy(500));s.configureRetention(RecordingRetentionPolicy())
        assertThrows(IllegalArgumentException::class.java){s.configureReviewedRetention(state.revision,RecordingRetentionPolicy(100))}
        assertNull(s.retentionPolicy().acknowledgedAudioRetentionMs)
    }
    @Test fun cleanupFailureStopsTheBatchAndNeverRetriesTheConsumedReview() {
        val root=temp.newFolder();var fail=false
        val first="00000000-0000-0000-0000-000000000001"
        val second="00000000-0000-0000-0000-000000000002"
        val third="00000000-0000-0000-0000-000000000003"
        val durability=object:RecordingDurability {
            override fun syncFile(output:java.io.FileOutputStream)=RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory:File) {
                if(fail && directory.name=="tombstones" && File(directory,"$second.enc").exists())throw IOException("synthetic interrupted cleanup")
                RecordingDurability.JVM.syncDirectory(directory)
            }
        }
        val s=store(root,durability);listOf(first,second,third).forEach {add(s,it)}
        s.configureRetention(RecordingRetentionPolicy(0));val preview=s.previewAcknowledgedCleanup {false};fail=true
        assertThrows(IOException::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {false}}
        assertTrue(s.metadata(first).deleted)
        assertTrue(File(root,"$second/0000000000000000.frame.enc").exists())
        assertFalse(s.metadata(third).deleted)
        assertThrows(RecordingUnavailable::class.java){s.removeReviewedAcknowledgedCopies(preview.id) {false}}
    }
    @Test fun newCaptureCanAppendDuringPurgeAndInvalidatesEveryRemainingReviewedCopy()=captureDuringPurge(false)
    @Test fun rootSyncFailureAfterNewCapturePreservesTheRemainingReviewedCopies()=captureDuringPurge(true)

    private fun captureDuringPurge(failPurge:Boolean) {
        val root=temp.newFolder();val entered=CountDownLatch(1);val release=CountDownLatch(1);var block=false
        val first="00000000-0000-0000-0000-000000000001";val second="00000000-0000-0000-0000-000000000002"
        val durability=object:RecordingDurability {
            override fun syncFile(output:java.io.FileOutputStream)=RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory:File) {
                if(block && directory==root && Thread.currentThread().name=="synthetic-purge") {
                    entered.countDown();check(release.await(5,TimeUnit.SECONDS))
                    if(failPurge)throw IOException("Synthetic purge root fsync failure")
                }
                RecordingDurability.JVM.syncDirectory(directory)
            }
        }
        val s=store(root,durability);add(s,first);add(s,second)
        s.configureRetention(RecordingRetentionPolicy(0));val preview=s.previewAcknowledgedCleanup {false}
        block=true;val failure=AtomicReference<Throwable?>()
        val cleanup=thread(name="synthetic-purge") {try {s.removeReviewedAcknowledgedCopies(preview.id) {false}} catch(e:Throwable) {failure.set(e)}}
        val captured=CountDownLatch(1);val captureFailure=AtomicReference<Throwable?>()
        val id=UUID.randomUUID().toString()
        try {
            assertTrue(entered.await(3,TimeUnit.SECONDS))
            val capture=thread(name="synthetic-ble-capture") {try {
                s.beginSession(RecordingStart(id,"synthetic-new-capture",now))
                s.retainFrame(id,0,1,now,"new-source".toByteArray());captured.countDown()
            } catch(e:Throwable) {captureFailure.set(e)}}
            assertTrue("Capture waited for bulk purge/root sync",captured.await(1,TimeUnit.SECONDS))
            capture.join(2000);assertNull(captureFailure.get())
        } finally {release.countDown();cleanup.join(5000)}
        assertTrue(if(failPurge)failure.get() is IOException else failure.get() is IllegalArgumentException)
        assertTrue(s.metadata(first).deleted);assertFalse(s.metadata(second).deleted)
        assertEquals("new-source",s.readFrames(s.openCursor(id)).frames.single().bytes.toString(Charsets.UTF_8))
        assertThrows(RecordingUnavailable::class.java) {s.removeReviewedAcknowledgedCopies(preview.id) {false}}
    }
    @Test fun pinAndPolicyAbasDuringPurgeCannotBeAbsorbedIntoTheCleanupRevision() {
        for(changePolicy in listOf(false,true)) {
            val root=temp.newFolder();val entered=CountDownLatch(1);val release=CountDownLatch(1);var block=false
            val first="00000000-0000-0000-0000-000000000001";val second="00000000-0000-0000-0000-000000000002"
            val durability=object:RecordingDurability {
                override fun syncFile(output:java.io.FileOutputStream)=RecordingDurability.JVM.syncFile(output)
                override fun syncDirectory(directory:File) {
                    if(block && directory==root && Thread.currentThread().name=="synthetic-purge") {
                        entered.countDown();check(release.await(5,TimeUnit.SECONDS))
                    }
                    RecordingDurability.JVM.syncDirectory(directory)
                }
            }
            val s=store(root,durability);add(s,first);add(s,second)
            s.configureRetention(RecordingRetentionPolicy(0));val preview=s.previewAcknowledgedCleanup {false}
            val failure=AtomicReference<Throwable?>();block=true
            val cleanup=thread(name="synthetic-purge") {try {s.removeReviewedAcknowledgedCopies(preview.id) {false}} catch(e:Throwable) {failure.set(e)}}
            try {
                assertTrue(entered.await(3,TimeUnit.SECONDS))
                if(changePolicy) {s.configureRetention(RecordingRetentionPolicy());s.configureRetention(RecordingRetentionPolicy(0))}
                else {s.setPinned(second,1,true);s.setPinned(second,1,false)}
            } finally {release.countDown();cleanup.join(5000)}
            assertTrue(failure.get() is IllegalArgumentException)
            assertTrue(s.metadata(first).deleted);assertFalse(s.metadata(second).deleted)
        }
    }
    private fun hash(value:String)=MessageDigest.getInstance("SHA-256").digest(value.toByteArray()).joinToString("") {"%02x".format(it)}
}
