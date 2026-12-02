package com.lukesteuber.beeholder.playback

import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.recordings.RecordingStart
import com.lukesteuber.beeholder.recordings.RecordingDurability
import com.lukesteuber.beeholder.recordings.RecordingRetentionPolicy
import com.lukesteuber.beeholder.recordings.FrozenRecordingBatch
import com.lukesteuber.beeholder.recordings.MatchedHostReceipt
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID
import javax.crypto.spec.SecretKeySpec
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import kotlin.concurrent.thread

class EncryptedPcmCacheTest {
    @get:Rule val folder=TemporaryFolder()
    private val key=SecretKeySpec(ByteArray(32){17},"AES")
    private fun cache(store:EncryptedRecordingStore,root:File)=EncryptedPcmCache(root,store,key,{FakePacketDecoder()},{dir ->FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}},{"fake-pcm-v1"})
    private fun recording(store:EncryptedRecordingStore,markers:List<Int>):String {
        val id=UUID.randomUUID().toString();store.beginSession(RecordingStart(id,"synthetic",1000))
        markers.forEachIndexed {i,m ->store.retainFrame(id,i*8L,i.toLong(),1000+i*64L,packet(m))}
        store.finishSession(id,"muted",2000);return id
    }
    @Test fun cacheIsEncryptedRestartReadableAndBoundToRawDigest() {
        val store=EncryptedRecordingStore(folder.newFolder("source"),key)
        val root=folder.newFolder("cache");val id=recording(store,listOf(1,0,2))
        val first=cache(store,root);val result=first.prepare(id)
        assertEquals(3072,result.info.totalSamples);assertEquals(1,result.info.gaps.size)
        assertEquals(store.metadata(id).end!!.contentSha256,result.rawDigest)
        assertEquals(6144,first.readChunk(result,0).size)
        root.walkTopDown().filter {it.isFile}.forEach {assertFalse(it.readBytes().toList().windowed(128).any {b ->b.all {v ->v==1.toByte()}})}
        first.savePosition(id,72);val restarted=cache(store,root)
        assertEquals(72,restarted.position(id));assertNotNull(restarted.ready(id))
    }
    @Test fun periodicFailurePresentationDoesNotVerifyLazySourceButExplicitPlayDoes() {
        val sourceRoot=folder.newFolder("lazy-source");val original=EncryptedRecordingStore(sourceRoot,key)
        val id=recording(original,listOf(1,2,3))
        val lazy=EncryptedRecordingStore(sourceRoot,key,recoverOpenSessionsOnStartup=false,lazyStartup=true)
        val pcm=cache(lazy,folder.newFolder("lazy-cache"));val before=lazy.encryptedReadCount()
        repeat(20) {assertNull(pcm.failure(id));assertEquals(0L,pcm.position(id))}
        assertEquals(before,lazy.encryptedReadCount());assertTrue(lazy.metadata(id).verificationPending)
        val decoded=pcm.prepare(id)
        assertEquals(3072,decoded.info.totalSamples);assertFalse(lazy.metadata(id).verificationPending)
    }
    @Test fun sourceDeletionFencesAlreadyPreparedCacheAndResume() {
        val store=EncryptedRecordingStore(folder.newFolder("source"),key);val root=folder.newFolder("cache");val id=recording(store,listOf(1))
        val cache=cache(store,root);val prepared=cache.prepare(id);cache.savePosition(id,20)
        store.deleteRecording(id,store.metadata(id).generation)
        assertNull(cache.ready(id));assertEquals(0,cache.position(id))
        try {cache.readChunk(prepared,0);fail("deleted source remained playable")} catch(_:Exception) {}
    }
    @Test fun allCorruptBuildNeverCommitsPlayableManifest() {
        val store=EncryptedRecordingStore(folder.newFolder("source"),key);val root=folder.newFolder("cache");val id=recording(store,listOf(0,0))
        val cache=cache(store,root)
        try {cache.prepare(id);fail("corrupt source published")} catch(_:PlaybackUnavailable) {}
        assertNull(cache.ready(id));assertFalse(root.walkTopDown().any {it.name=="manifest.box"});assertEquals(16,store.metadata(id).retainedBytes)
        val recovered=cache(store,root).failure(id)!!;assertEquals("no_decodable_audio",recovered.code);assertEquals(2,recovered.info.rejectedPackets)
    }
    @Test fun tamperedChunkFailsClosedAndRebuildsFromUntouchedSource() {
        val store=EncryptedRecordingStore(folder.newFolder("source"),key);val root=folder.newFolder("cache");val id=recording(store,listOf(3))
        val cache=cache(store,root);val prepared=cache.prepare(id)
        val file=root.walkTopDown().first {it.name=="0.box"};file.writeBytes(file.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
        try {cache.readChunk(prepared,0);fail("tampered PCM accepted")} catch(_:Exception) {}
        val rebuilt=cache.prepare(id);assertNotEquals(prepared.build,rebuilt.build);assertEquals(2048,cache.readChunk(rebuilt,0).size)
    }
    @Test fun mainPermitForUnrelatedSourceNeverWaitsForCleanupTombstoneFsync()=blockedCleanup(false)
    @Test fun uncertainCleanupFsyncFencesPreparedAndBufferedSourceBeforeDiskCompletes()=blockedCleanup(true)
    @Test fun invalidationFencesAnOldBuildBeforeWaitingForAnInProgressDecoder() {
        val store=EncryptedRecordingStore(folder.newFolder("decoding-source"),key)
        val root=folder.newFolder("decoding-cache");val id=recording(store,listOf(1));val other=recording(store,listOf(2))
        val entered=CountDownLatch(1);val release=CountDownLatch(1);var block=false
        val cache=EncryptedPcmCache(root,store,key,{
            object:PacketDecoder {
                override fun decode(packet:AdtsPacket,sampleOffset:Long):ByteArray {
                    if(block) {entered.countDown();check(release.await(5,TimeUnit.SECONDS))}
                    return ByteArray(2048){1}
                }
                override fun close()=Unit
            }
        },{dir ->FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}},{"fake-pcm-v1"})
        val old=cache.prepare(id);val unrelated=cache.prepare(other)
        // Force a rebuild while retaining an old, formerly playable identity.
        File(File(root,sha256(id.toByteArray())),old.build+"/0.box").writeBytes(byteArrayOf(1))
        block=true;val buildFailure=AtomicReference<Throwable?>()
        val builder=thread(name="synthetic-decoder") {try {cache.prepare(id)} catch(e:Throwable) {buildFailure.set(e)}}
        val invalidated=CountDownLatch(1);var invalidator:Thread?=null
        try {
            assertTrue(entered.await(3,TimeUnit.SECONDS))
            invalidator=thread(name="synthetic-invalidation") {cache.invalidate(id);invalidated.countDown()}
            val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(1)
            while(runCatching {cache.requireCurrent(old)}.isSuccess && System.nanoTime()<until)Thread.yield()
            assertTrue(runCatching {cache.requireCurrent(old)}.isFailure)
            cache.requireCurrent(unrelated)
            assertEquals("Invalidation should still be waiting for the decoder",1,invalidated.count)
        } finally {release.countDown();builder.join(5000);invalidator?.join(5000)}
        assertNotNull(buildFailure.get());assertEquals(0,invalidated.count)
        assertNull(cache.ready(id))
        val rebuilt=cache.prepare(id);cache.requireCurrent(rebuilt)
        assertTrue(runCatching {cache.requireCurrent(old)}.isFailure)
    }

    private fun blockedCleanup(fail:Boolean) {
        val entered=CountDownLatch(1);val release=CountDownLatch(1);var block=false
        val durability=object:RecordingDurability {
            override fun syncFile(output:java.io.FileOutputStream)=RecordingDurability.JVM.syncFile(output)
            override fun syncDirectory(directory:File) {
                if(block && directory.name=="tombstones") {
                    entered.countDown();check(release.await(5,TimeUnit.SECONDS))
                    if(fail)throw java.io.IOException("Synthetic tombstone directory fsync failure")
                }
                RecordingDurability.JVM.syncDirectory(directory)
            }
        }
        val store=EncryptedRecordingStore(folder.newFolder("blocked-source"),key,durability)
        val id=recording(store,listOf(1));val other=recording(store,listOf(2))
        val cache=cache(store,folder.newFolder("blocked-cache"))
        val retired=cache.prepare(id);val unrelated=cache.prepare(other)
        val buffered=cache.readChunk(retired,0)
        val batch=FrozenRecordingBatch(id,id,sha256("synthetic-flight".toByteArray()),0,8,true)
        store.registerFrozenBatch(batch);store.commitMatchedReceipt(batch,MatchedHostReceipt(id,batch.batchSha256,8,true,1,"{\"next_offset\":8,\"finalized\":true}"))
        store.configureRetention(RecordingRetentionPolicy(0));val proof=store.previewAcknowledgedCleanup {false}
        val error=AtomicReference<Throwable?>();block=true
        val cleanup=thread(name="synthetic-cleanup-io") {try {store.removeReviewedAcknowledgedCopies(proof.id) {false}} catch(e:Throwable) {error.set(e)}}
        val main=Executors.newSingleThreadExecutor {Thread(it,"synthetic-main-permit")}
        try {
            assertTrue(entered.await(3,TimeUnit.SECONDS))
            main.submit {cache.requireCurrent(unrelated)}.get(1,TimeUnit.SECONDS)
            assertTrue(main.submit<Boolean> {runCatching {cache.requireCurrent(retired)}.isFailure}.get(1,TimeUnit.SECONDS))
            assertTrue(main.submit<Boolean> {runCatching {cache.readChunk(retired,0)}.isFailure}.get(1,TimeUnit.SECONDS))
            assertEquals(2048,buffered.size) // Already buffered audio still needs the same retired permit.
            synchronized(cache) {main.submit {cache.requireCurrent(unrelated)}.get(1,TimeUnit.SECONDS)}
        } finally {buffered.fill(0);release.countDown();cleanup.join(5000);main.shutdownNow()}
        assertFalse(cleanup.isAlive)
        assertEquals(fail,error.get()!=null)
        assertNull(cache.ready(id));assertEquals(0,cache.position(id))
        cache.requireCurrent(unrelated)
    }
}
