package io.github.pablocollantes.releasethebee.sink
import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import java.io.File
import javax.crypto.KeyGenerator

class DiskOutboxTest {
    @get:Rule val temp=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private fun queue(root:File,limit:Long=1024*1024)=DiskOutbox(root,key,limit)
    private fun session(id:String="sample")=SessionInfo(id,"synthetic-device",1000)
    private val speech="synthetic-private-audio-sentinel".toByteArray()
    private fun frame(seq:Long=31)=AudioFrame(seq,1234,speech)

    @Test fun `restarts retain exact encrypted bytes and finalize interrupted capture`() {
        val dir=temp.newFolder();val a=queue(dir);a.start(session());a.append("sample",frame())
        assertFalse(dir.walkTopDown().filter{it.isFile}.any{String(it.readBytes()).contains(String(speech))})
        val b=queue(dir);val batch=b.nextBatch()!!
        assertEquals(0,batch.body.getLong("offset"));assertTrue(batch.final)
        val saved=batch.body.getJSONArray("frames").getJSONObject(0)
        assertArrayEquals(speech,java.util.Base64.getDecoder().decode(saved.getString("data")))
        assertEquals(1234,saved.getLong("captured_at_ms"))
        b.acknowledge(batch,batch.endOffset,true)
        assertEquals(0,b.queuedBytes());assertNull(queue(dir).nextBatch())
    }
    @Test fun `bad acknowledgements leave pending data and retry has same identity`() {
        val a=queue(temp.newFolder());a.start(session());a.append("sample",frame());a.finish("sample","muted")
        val batch=a.nextBatch()!!
        assertThrows(IllegalArgumentException::class.java){a.acknowledge(batch,batch.endOffset+1,true)}
        assertEquals(speech.size.toLong(),a.queuedBytes())
        assertEquals(batch.body.toString(),a.nextBatch()!!.body.toString())
        a.acknowledge(batch,batch.endOffset,true);assertNull(a.nextBatch())
    }
    @Test fun `tombstones survive restarts and late frames cannot resurrect deleted data`() {
        val dir=temp.newFolder();val a=queue(dir);a.start(session());a.append("sample",frame())
        a.tombstone("sample");val b=queue(dir);b.start(session());b.append("sample",frame())
        assertEquals(0,b.queuedBytes());assertNull(b.nextBatch())
    }
    @Test fun `incomplete temporary frame is ignored and committed tampering fails closed`() {
        val dir=temp.newFolder();val a=queue(dir);a.start(session());a.append("sample",frame())
        File(dir,"sample/000000000000ffff.frame.enc.tmp").writeBytes(byteArrayOf(1,2))
        assertEquals(speech.size.toLong(),queue(dir).queuedBytes())
        val file=File(dir,"sample/0000000000000000.frame.enc");val b=file.readBytes();b[b.lastIndex]=(b.last().toInt() xor 1).toByte();file.writeBytes(b)
        assertThrows(Exception::class.java){queue(dir)}
        assertTrue(file.exists())
    }
    @Test fun `full queues keep old audio while reserved metadata permits finish and ack`() {
        val dir=temp.newFolder();val a=queue(dir,500);a.start(session())
        var saved=0
        try {while(true){a.append("sample",frame());saved++}} catch(_:DiskOutbox.Full) {}
        assertTrue(saved>0);a.finish("sample","storage_full")
        val batch=a.nextBatch()!!;assertEquals(saved*speech.size.toLong(),a.queuedBytes())
        a.acknowledge(batch,batch.endOffset,batch.final);assertEquals(0,a.queuedBytes())
    }
    @Test fun `empty sessions and nested recordings stay separate`() {
        val a=queue(temp.newFolder());a.start(session("parent"));a.start(SessionInfo("child","synthetic-device",1001,parentId="parent"))
        a.append("child",frame());a.finish("child","muted");a.finish("parent","muted")
        val first=a.nextBatch()!!;assertEquals("parent",first.id);assertEquals(0,first.endOffset);a.acknowledge(first,0,true)
        val child=a.nextBatch()!!;assertEquals("parent",child.body.getJSONObject("session").getString("parent"))
    }
    @Test fun `durable tombstone completes cleanup after interrupted unlink`() {
        val dir=temp.newFolder();val a=queue(dir);a.start(session());a.append("sample",frame())
        val saved=File(dir,"sample").listFiles()!!.associate {it.name to it.readBytes()}
        a.tombstone("sample")
        // Simulate a crash after committing the tombstone and before unlinking data.
        File(dir,"sample").mkdir();saved.forEach {(name,bytes)->File(dir,"sample/$name").writeBytes(bytes)}
        val b=queue(dir)
        assertNull(b.nextBatch());assertEquals(0,b.queuedBytes());assertFalse(File(dir,"sample").exists())
    }

    @Test fun `persisted finalized acknowledgement completes cleanup after interrupted tombstone`() {
        val dir=temp.newFolder();var interrupt=true
        val a=DiskOutbox(dir,key,syncDirectory={ changed ->
            if(interrupt && File(changed,"ack.enc").exists()) {
                interrupt=false
                throw java.io.IOException("simulated interruption after final acknowledgement commit")
            }
        })
        a.start(session());a.append("sample",frame());a.finish("sample","muted")
        val batch=a.nextBatch()!!
        assertThrows(java.io.IOException::class.java){a.acknowledge(batch,batch.endOffset,true)}
        assertTrue(File(dir,"sample/ack.enc").exists())
        assertFalse(File(dir,"tombstones.enc").exists())
        val b=queue(dir)
        assertNull(b.nextBatch());assertEquals(0,b.queuedSessions());assertEquals(0,b.queuedBytes())
        assertFalse(File(dir,"sample").exists());assertTrue(File(dir,"tombstones.enc").exists())
    }

    @Test fun `lost ack retries freeze exact request while new audio and end arrive`() {
        val a=queue(temp.newFolder());a.start(session());a.append("sample",frame(31))
        val first=a.nextBatch()!!;assertFalse(first.final)
        a.append("sample",frame(62));a.finish("sample","muted")
        assertEquals(first.encodedBody,a.nextBatch()!!.encodedBody)
        assertEquals(speech.size.toLong(),a.acknowledge(first,first.endOffset,false))
        val last=a.nextBatch()!!;assertTrue(last.final)
        assertEquals(speech.size.toLong(),last.body.getLong("offset"))
        assertEquals(1,last.body.getJSONArray("frames").length())
        // A duplicate response must neither count twice nor clear a newer flight.
        assertEquals(0,a.acknowledge(first,first.endOffset,false))
        assertEquals(last.encodedBody,a.nextBatch()!!.encodedBody)
        assertEquals(speech.size.toLong(),a.acknowledge(last,last.endOffset,true))
        assertEquals(0,a.acknowledge(last,last.endOffset,true));assertNull(a.nextBatch())
    }
    @Test fun `restart replays frozen nonfinal request before later frames and restart marker`() {
        val dir=temp.newFolder();val a=queue(dir);a.start(session());a.append("sample",frame(31))
        val first=a.nextBatch()!!;a.append("sample",frame(62))
        val sealed=File(dir,"sample/flight.enc").readBytes()
        assertFalse(String(sealed).contains(first.encodedBody))
        val b=queue(dir)
        assertEquals(first.encodedBody,b.nextBatch()!!.encodedBody);assertFalse(b.nextBatch()!!.final)
        assertEquals(speech.size.toLong(),b.acknowledge(b.nextBatch()!!,first.endOffset,false))
        val last=b.nextBatch()!!
        assertTrue(last.final);assertEquals("collector_restarted",last.body.getString("reason"))
        assertEquals(speech.size.toLong(),last.body.getLong("offset"))
        assertEquals(62,last.body.getJSONArray("frames").getJSONObject(0).getLong("seq"))
        b.acknowledge(last,last.endOffset,true);assertNull(b.nextBatch())
    }
    @Test fun `discard supersedes frozen audio and late audio acknowledgements cannot undo it`() {
        val a=queue(temp.newFolder());a.start(session());a.append("sample",frame())
        val audio=a.nextBatch()!!
        a.finish("sample","deleted",true);a.finish("sample","collector_stopped")
        val discard=a.nextBatch()!!
        assertTrue(discard.discard);assertTrue(discard.final);assertEquals(0,discard.body.getJSONArray("frames").length())
        assertEquals(0,a.queuedBytes())
        assertEquals(0,a.acknowledge(audio,audio.endOffset,false))
        assertEquals(discard.encodedBody,a.nextBatch()!!.encodedBody)
        assertThrows(IllegalArgumentException::class.java){a.acknowledge(discard,discard.endOffset,true)}
        assertEquals(0,a.acknowledge(discard,0,true,true));assertNull(a.nextBatch())
    }
    @Test fun `discard committed before interruption suppresses old frozen audio after restart`() {
        val dir=temp.newFolder();var interrupt=true
        val a=DiskOutbox(dir,key,syncDirectory={ changed ->
            if(interrupt && File(changed,"end.enc").exists()) {interrupt=false;throw java.io.IOException("simulated discard interruption")}
        })
        a.start(session());a.append("sample",frame());val old=a.nextBatch()!!
        assertThrows(java.io.IOException::class.java){a.finish("sample","deleted",true)}
        // Even before restart an uncertain discard write cannot replay old audio.
        assertTrue(a.nextBatch()!!.discard)
        val b=queue(dir);val pending=b.nextBatch()!!
        assertTrue(pending.discard);assertEquals(0,pending.body.getJSONArray("frames").length())
        assertFalse(File(dir,"sample").listFiles()!!.any {it.name.endsWith(".frame.enc")})
        assertNotEquals(old.encodedBody,pending.encodedBody)
        b.acknowledge(pending,0,true,true);assertNull(b.nextBatch())
    }
    @Test fun `uncommitted discard blocks live replay but restart recovers only the persisted audio intent`() {
        val dir=temp.newFolder();val a=queue(dir)
        a.start(session());a.append("sample",frame());val original=a.nextBatch()!!
        val flightFile=File(dir,"sample/flight.enc");val frameFile=File(dir,"sample/0000000000000000.frame.enc")
        val frozen=flightFile.readBytes();val encryptedAudio=frameFile.readBytes()
        // Block the temporary file open, before any end marker or directory fsync exists.
        val blocked=File(dir,"sample/end.enc.tmp");assertTrue(blocked.mkdir())
        assertThrows(java.io.IOException::class.java){a.finish("sample","owner_deleted",true)}
        assertFalse(File(dir,"sample/end.enc").exists())
        // Pending RAM discard must suppress the old flight without deleting its only durable bytes.
        assertThrows(java.io.IOException::class.java){a.nextBatch()}
        assertArrayEquals(frozen,flightFile.readBytes());assertArrayEquals(encryptedAudio,frameFile.readBytes())
        assertFalse(File(dir,"sample/end.enc").exists());assertFalse(File(dir,"sample/ack.enc").exists())
        assertTrue(blocked.delete())

        // Simulate process loss BEFORE a successful retry. An unwritten intent cannot be recovered.
        val restarted=queue(dir);val recovered=restarted.nextBatch()!!
        assertEquals(original.encodedBody,recovered.encodedBody);assertFalse(recovered.discard);assertFalse(recovered.final)
        assertArrayEquals(speech,java.util.Base64.getDecoder().decode(recovered.body.getJSONArray("frames").getJSONObject(0).getString("data")))
        assertEquals(speech.size.toLong(),restarted.acknowledge(recovered,recovered.endOffset,false))
        val end=restarted.nextBatch()!!
        assertTrue(end.final);assertFalse(end.discard);assertEquals("collector_restarted",end.body.getString("reason"))
        restarted.acknowledge(end,end.endOffset,true);assertNull(restarted.nextBatch())
    }
    @Test fun `successful retry persists the original pending discard before cleanup and survives restart`() {
        val dir=temp.newFolder();val a=queue(dir)
        a.start(session());a.append("sample",frame());val original=a.nextBatch()!!
        val blocked=File(dir,"sample/end.enc.tmp");assertTrue(blocked.mkdir())
        assertThrows(java.io.IOException::class.java){a.finish("sample","owner_deleted",true)}
        // A normal service retirement cannot replace the still-owned failed discard.
        assertThrows(java.io.IOException::class.java){a.finish("sample","collector_stopped",false)}
        assertFalse(File(dir,"sample/end.enc").exists())
        assertTrue(blocked.delete());a.reconcileInterruptedSessions()
        assertTrue(File(dir,"sample/end.enc").isFile)
        assertFalse(File(dir,"sample/flight.enc").exists())
        assertFalse(File(dir,"sample").listFiles()!!.any {it.name.endsWith(".frame.enc")})
        val restarted=queue(dir);val discard=restarted.nextBatch()!!
        assertTrue(discard.discard);assertTrue(discard.final);assertEquals("owner_deleted",discard.body.getString("reason"))
        assertEquals(0,discard.body.getJSONArray("frames").length());assertNotEquals(original.encodedBody,discard.encodedBody)
        restarted.acknowledge(discard,0,true,true);assertNull(restarted.nextBatch())
    }
    @Test fun `nonfinal ack committed before interruption retires flight on restart`() {
        val dir=temp.newFolder();var interrupt=true
        val a=DiskOutbox(dir,key,syncDirectory={ changed ->
            if(interrupt && File(changed,"ack.enc").exists()) {interrupt=false;throw java.io.IOException("simulated acknowledgement interruption")}
        })
        a.start(session());a.append("sample",frame(31));val first=a.nextBatch()!!;a.append("sample",frame(62))
        assertThrows(java.io.IOException::class.java){a.acknowledge(first,first.endOffset,false)}
        val b=queue(dir);val remaining=b.nextBatch()!!
        assertEquals(first.endOffset,remaining.body.getLong("offset"));assertTrue(remaining.final)
        assertEquals(62,remaining.body.getJSONArray("frames").getJSONObject(0).getLong("seq"))
    }
    @Test fun `final request stays frozen until receiver confirms final marker`() {
        val a=queue(temp.newFolder());a.start(session());a.append("sample",frame());a.finish("sample","muted")
        val final=a.nextBatch()!!
        assertEquals(speech.size.toLong(),a.acknowledge(final,final.endOffset,false))
        assertEquals(final.encodedBody,a.nextBatch()!!.encodedBody)
        assertEquals(0,a.acknowledge(final,final.endOffset,true));assertNull(a.nextBatch())
    }

    @Test fun `parked owner deletion metadata survives restart and reconnect makes it eligible again`() {
        val dir=temp.newFolder();var time=100L
        val a=DiskOutbox(dir,key,clock={time})
        a.start(session());a.append("sample",frame());a.finish("sample","deleted",true)
        val discard=a.nextBatch()!!;a.parkOwnerDeletion(discard)
        assertEquals(1,a.ownerDeleteRequiredCount());assertNull(a.nextBatch())
        a.start(SessionInfo("other","synthetic-device",1001));a.append("other",frame())
        assertEquals("other",a.nextBatch()!!.id)
        a.retryParkedOnReconnect();assertEquals(discard.encodedBody,a.nextBatch()!!.encodedBody)
        a.parkOwnerDeletion(discard)
        val b=DiskOutbox(dir,key,clock={time})
        assertEquals(1,b.ownerDeleteRequiredCount());assertEquals(discard.encodedBody,b.nextBatch()!!.encodedBody)
        b.acknowledge(b.nextBatch()!!,0,true,true)
        assertEquals(0,b.ownerDeleteRequiredCount())
    }

}
