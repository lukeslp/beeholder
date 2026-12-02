package io.github.pablocollantes.releasethebee.sink

import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import javax.crypto.KeyGenerator

class ConflictParkingTest {
    @get:Rule val temp=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private fun queue(root:File)=DiskOutbox(root,key)
    private fun record(q:DiskOutbox,id:String="parked",started:Long=1) {
        q.start(SessionInfo(id,"synthetic-device",started))
        q.append(id,AudioFrame(1,1,byteArrayOf(1,2,3)));q.finish(id,"muted")
    }
    private fun conflict(q:DiskOutbox)=q.conflicts().getJSONObject(0).getString("conflict_id")

    @Test fun `permanent conflicts retain encrypted frozen flight across restart while other sessions drain`() {
        for(reason in listOf("session_conflict","offset_conflict")) {
            val root=temp.newFolder();val q=queue(root);record(q)
            val frozen=q.nextBatch()!!;q.parkConflict(frozen,reason);val token=conflict(q)
            assertEquals(3,q.queuedBytes());assertNull(q.nextBatch())
            assertFalse(String(File(root,"parked/conflict.enc").readBytes()).contains(reason))
            record(q,"other",2);val other=q.nextBatch()!!;assertEquals("other",other.id)
            q.acknowledge(other,other.endOffset,true)
            val restarted=queue(root);restarted.retryParkedOnReconnect()
            assertEquals(1,restarted.parkedSessions());assertNull(restarted.nextBatch())
            assertEquals(token,conflict(restarted));assertFalse(restarted.retryConflict("parked","stale"))
            assertTrue(restarted.retryConflict("parked",token));assertTrue(restarted.retryConflict("parked",token))
            assertEquals(frozen.encodedBody,restarted.nextBatch()!!.encodedBody)
            restarted.parkConflict(frozen,reason)
            assertNotEquals(token,conflict(restarted));assertFalse(restarted.retryConflict("parked",token))
            assertNull(restarted.nextBatch());assertTrue(restarted.retryConflict("parked",conflict(restarted)))
            restarted.acknowledge(restarted.nextBatch()!!,frozen.endOffset,true)
            assertNull(queue(root).nextBatch());assertEquals(0,restarted.parkedSessions())
        }
    }

    @Test fun `only allowlisted conflicts park and owner tombstone keeps existing deletion semantics`() {
        val root=temp.newFolder();val q=queue(root);record(q);val frozen=q.nextBatch()!!
        assertThrows(IllegalArgumentException::class.java) {q.parkConflict(frozen,"authentication")}
        assertEquals(frozen.encodedBody,q.nextBatch()!!.encodedBody)
        q.parkConflict(frozen,"offset_conflict");q.tombstone("parked")
        val restarted=queue(root);record(restarted)
        assertNull(restarted.nextBatch());assertEquals(0,restarted.queuedBytes());assertEquals(0,restarted.parkedSessions())
    }

    @Test fun `uncertain parking and retry commits recover durable intent without changing frozen audio`() {
        val root=temp.newFolder();var fail=false
        val q=DiskOutbox(root,key,syncDirectory={dir ->
            if(fail && File(dir,"conflict.enc").exists()) {fail=false;throw IOException("fixture directory sync interruption")}
        })
        record(q);val frozen=q.nextBatch()!!;fail=true
        assertThrows(IOException::class.java) {q.parkConflict(frozen,"offset_conflict")}
        assertNull(q.nextBatch());val restarted=queue(root)
        assertNull(restarted.nextBatch());assertEquals(1,restarted.parkedSessions())
        val token=conflict(q);fail=true
        assertThrows(IOException::class.java) {q.retryConflict("parked",token)}
        assertNull(q.nextBatch()) // Same-process uncertainty remains conservatively parked.
        val retryRestart=queue(root)
        assertEquals(frozen.encodedBody,retryRestart.nextBatch()!!.encodedBody)
        assertTrue(retryRestart.retryConflict("parked",token)) // Receipt replay after restart.
    }

    @Test fun `discard committed during parking retires conflict and preserves deletion request`() {
        val root=temp.newFolder();val q=queue(root);record(q);q.parkConflict(q.nextBatch()!!,"session_conflict")
        q.finish("parked","deleted",true)
        val restarted=queue(root);assertEquals(0,restarted.parkedSessions())
        val pending=restarted.nextBatch()!!;assertTrue(pending.discard);assertEquals(0,restarted.queuedBytes())
        restarted.acknowledge(pending,0,true,true);assertNull(queue(root).nextBatch())
    }

    @Test fun `bounded conflict evidence never hides total pending count`() {
        val q=queue(temp.newFolder())
        for(i in 0 until 18) {record(q,"recording_$i",i.toLong());q.parkConflict(q.nextBatch()!!,"session_conflict")}
        assertEquals(18,q.parkedSessions());assertEquals(16,q.conflicts().length());assertEquals(54,q.queuedBytes())
        assertNull(q.nextBatch())
    }

    @Test fun `uncertain durable append rebuilds index once and never overwrites committed frame`() {
        val root=temp.newFolder();var fail=true
        val q=DiskOutbox(root,key,syncDirectory={dir ->
            if(fail && File(dir,"0000000000000000.frame.enc").exists()) {fail=false;throw IOException("fixture append sync interruption")}
        })
        q.start(SessionInfo("sample","synthetic-device",1))
        assertThrows(IOException::class.java) {q.append("sample",AudioFrame(1,1,byteArrayOf(1,2,3)))}
        q.append("sample",AudioFrame(2,2,byteArrayOf(4,5)))
        assertEquals(1,q.frameDirectoryScans());assertEquals(5,q.queuedBytes())
        q.finish("sample","muted");val batch=q.nextBatch()!!
        assertEquals(2,batch.body.getJSONArray("frames").length());assertEquals(5,batch.endOffset)
        q.acknowledge(batch,5,true);assertEquals(1,q.frameDirectoryScans())
    }

    @Test fun `prune interruption maintains index and restart retires saved acknowledgement`() {
        val root=temp.newFolder();var fail=false
        val q=DiskOutbox(root,key,syncDirectory={dir ->
            if(fail && File(dir,"ack.enc").exists() && !File(dir,"0000000000000000.frame.enc").exists()) {
                fail=false;throw IOException("fixture unlink sync interruption")
            }
        })
        q.start(SessionInfo("sample","synthetic-device",1));q.append("sample",AudioFrame(1,1,byteArrayOf(1)))
        val first=q.nextBatch()!!;q.append("sample",AudioFrame(2,2,byteArrayOf(2)));fail=true
        assertThrows(IOException::class.java) {q.acknowledge(first,1,false)}
        val next=q.nextBatch()!!;assertEquals(1,next.body.getLong("offset"));assertEquals(0,q.frameDirectoryScans())
        val restarted=queue(root);assertEquals(next.encodedBody,restarted.nextBatch()!!.encodedBody)
        assertEquals(1,restarted.frameDirectoryScans())
    }
}
