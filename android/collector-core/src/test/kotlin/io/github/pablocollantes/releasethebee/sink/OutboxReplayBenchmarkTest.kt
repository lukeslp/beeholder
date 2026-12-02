package io.github.pablocollantes.releasethebee.sink

import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import javax.crypto.KeyGenerator

/** Synthetic frame files and real authenticated disk IO; no network or device.
 * Directory fsync is disabled only here to measure replay/index work reproducibly.
 * Other outbox tests exercise the production fsync path and injected failures. */
class OutboxReplayBenchmarkTest {
    @get:Rule val temp=TemporaryFolder()
    @Test fun `23784 frame restart and replay performs one frame directory scan`() {
        val root=temp.newFolder();val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
        val frame=ByteArray(491) {(it%251).toByte()};val count=23784
        val created=DiskOutbox(root,key,syncDirectory={})
        created.start(SessionInfo("replay","synthetic-device",1))
        repeat(count) {created.append("replay",AudioFrame(it.toLong(),it.toLong()*128,frame))}
        created.finish("replay","muted");assertEquals(0,created.frameDirectoryScans())
        val start=System.nanoTime();val q=DiskOutbox(root,key,syncDirectory={})
        assertEquals(1,q.frameDirectoryScans());var offset=0L;var frames=0;var batches=0
        while(true) {
            val batch=q.nextBatch() ?: break
            assertEquals(offset,batch.body.getLong("offset"))
            val data=batch.body.getJSONArray("frames")
            for(i in 0 until data.length()) {
                val row=data.getJSONObject(i);assertEquals(frames.toLong(),row.getLong("seq"))
                assertArrayEquals(frame,java.util.Base64.getDecoder().decode(row.getString("data")))
                frames++
            }
            offset=batch.endOffset;q.acknowledge(batch,offset,batch.final);batches++
        }
        val elapsed=(System.nanoTime()-start)/1_000_000
        assertEquals(count,frames);assertEquals(count*491L,offset);assertEquals(496,batches)
        assertEquals(1,q.frameDirectoryScans());assertEquals(0,q.queuedSessions())
        println("synthetic_replay frames=$frames bytes=$offset batches=$batches frame_directory_scans=${q.frameDirectoryScans()} restart_and_replay_ms=$elapsed")
    }
}
