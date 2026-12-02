package io.github.pablocollantes.releasethebee.sink

import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import javax.crypto.KeyGenerator

class SharedOutboxRecoveryTest {
    @get:Rule val temporary=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    @Test fun cachedQueueClosesOrphanSourceWithoutChangingFrozenRequest() {
        val q=DiskOutbox(temporary.newFolder(),key)
        q.start(SessionInfo("synthetic","device",1));q.append("synthetic",AudioFrame(0,1,byteArrayOf(1,2)))
        val original=q.nextBatch()!!;assertFalse(original.final)
        q.reconcileInterruptedSessions()
        assertEquals(original.encodedBody,q.nextBatch()!!.encodedBody)
        q.acknowledge(original,original.endOffset,false)
        val final=q.nextBatch()!!;assertTrue(final.final);assertEquals("collector_restarted",final.body.getString("reason"))
    }
    @Test fun failedEndReasonSurvivesSinkReplacementAndSharedQueueRecovery() {
        var reject=false
        val q=DiskOutbox(temporary.newFolder(),key,syncDirectory={dir ->if(reject && File(dir,"end.enc").exists()){File(dir,"end.enc").delete();throw IOException("synthetic persistence failure")}})
        q.start(SessionInfo("synthetic","device",1));q.append("synthetic",AudioFrame(0,1,byteArrayOf(1,2)))
        reject=true;assertThrows(IOException::class.java) {q.finish("synthetic","hardware_muted")}
        reject=false;q.reconcileInterruptedSessions()
        val final=q.nextBatch()!!;assertTrue(final.final);assertEquals("hardware_muted",final.body.getString("reason"))
    }
    @Test fun failedDiscardRemainsDiscardAndNeverReplaysOldFrozenAudio() {
        var reject=false
        val q=DiskOutbox(temporary.newFolder(),key,syncDirectory={dir ->if(reject && File(dir,"end.enc").exists()){File(dir,"end.enc").delete();throw IOException("synthetic persistence failure")}})
        q.start(SessionInfo("synthetic","device",1));q.append("synthetic",AudioFrame(0,1,byteArrayOf(1,2)))
        val original=q.nextBatch()!!;assertFalse(original.discard)
        reject=true;assertThrows(IOException::class.java) {q.finish("synthetic","owner_deleted",true)}
        reject=false;q.reconcileInterruptedSessions()
        val removed=q.nextBatch()!!;assertTrue(removed.discard);assertEquals(0,removed.body.getJSONArray("frames").length())
        assertEquals("owner_deleted",removed.body.getString("reason"))
    }    @Test fun uncertainRenamedFrameIsRetainedBeforeCloseOrStartupRecovery() {
        for(recovery in listOf(false,true)) {
            val id=java.util.UUID.randomUUID().toString();var reject=false
            val source=com.lukesteuber.beeholder.recordings.EncryptedRecordingStore(temporary.newFolder(),key)
            val q=DiskOutbox(temporary.newFolder(),key,syncDirectory={dir ->
                if(reject && dir.listFiles().orEmpty().any {it.name.endsWith(".frame.enc")})throw IOException("synthetic rename committed before fsync failure")
            },retention=com.lukesteuber.beeholder.collector.RetainedOutboxArchive(source))
            q.start(SessionInfo(id,"synthetic-device",1));reject=true
            assertThrows(IOException::class.java) {q.append(id,AudioFrame(0,1,byteArrayOf(1,2,3)))}
            reject=false
            if(recovery)q.reconcileInterruptedSessions() else q.finish(id,"muted")
            val row=source.metadata(id)
            assertEquals(3,row.retainedBytes);assertEquals(3,row.end!!.retainedEndOffset)
            assertEquals(1,source.readFrames(source.openCursor(id)).frames.size)
            val flight=q.nextBatch()!!;assertTrue(flight.final);assertEquals(3,flight.endOffset)
        }
    }

}
