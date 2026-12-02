package io.github.pablocollantes.releasethebee.service

import io.github.pablocollantes.releasethebee.rtb.RtbLink
import io.github.pablocollantes.releasethebee.sink.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import javax.crypto.KeyGenerator

/** Actual Recorder -> DurableSink -> DiskOutbox, with the production coordinator. */
class FinalizationOwnershipTest {
    @get:Rule val temp=TemporaryFolder()
    private inner class Fixture {
        var rejectEnds=false
        var ids=0;var time=1000L;var created=0;var epoch=0L
        val tasks=ArrayDeque<()->Unit>()
        val outcomes=ArrayList<LinkLifecycle.Outcome>()
        val queue=DiskOutbox(temp.newFolder(),KeyGenerator.getInstance("AES").apply{init(256)}.generateKey(),syncDirectory={dir ->
            if(rejectEnds && File(dir,"end.enc").exists()) {
                // Simulate the end rename not becoming durable: the original
                // audio files remain, but no successful end commit exists.
                check(File(dir,"end.enc").delete())
                throw java.io.IOException("synthetic end persistence failure")
            }
        })
        val sink=DurableSink(null,null,queue,{JSONObject()},{},{},{},{})
        val recorder=Recorder({Recorder.Config(minCommandMs=0)},object:Recorder.Output {
            override fun sessionStart(s:SessionInfo)=sink.sessionStart(s)
            override fun audio(f:AudioFrame)=sink.audio(f)
            override fun sessionEnd(s:SessionInfo,reason:String,discard:Boolean)=sink.sessionEnd(s,reason,discard)
            override fun setRecording(on:Boolean,temporary:Boolean) {}
            override fun commandFeedback(start:Boolean,ledShows:Boolean) {}
            override fun schedule(ms:Long,f:()->Unit):()->Unit = {}
            override fun log(line:String) {}
        },{time++},{"synthetic-${++ids}"})
        fun finalize(reason:String) {recorder.streamEnded(reason);sink.requireFinalized()}
        val life=LinkLifecycle<Long>(
            post={tasks.addLast(it)},later={_,_->},
            create={next ->created++;epoch=next;next},start={},stop={_,done ->done()},release={_,done ->done(true)},
            finalizeStream={finalize(it)},activeChanged={},problem={},
        )
        fun drain() {while(tasks.isNotEmpty())tasks.removeFirst().invoke()}
        fun start() {life.connect();drain();life.streamStarted(epoch){recorder.streamStarted("synthetic")}}
    }

    @Test fun `retirement rejects CLOSED and replacement when real end persistence fails but retains retry`() {
        val f=Fixture();f.start();f.recorder.audio(AudioFrame(31,1,byteArrayOf(1,2)))
        f.rejectEnds=true;f.life.disconnect {f.outcomes+=it};f.drain()
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),f.outcomes)
        assertEquals(1,f.sink.pendingFinalizations());assertEquals(2,f.queue.queuedBytes())
        assertFalse(f.life.connect());f.drain();assertEquals(1,f.created)
        assertEquals(0,f.life.ownedLinks())
        f.rejectEnds=false;f.sink.requireFinalized()
        assertEquals(0,f.sink.pendingFinalizations());val batch=f.queue.nextBatch()!!
        assertTrue(batch.final);assertEquals(1,batch.body.getJSONArray("frames").length())
        f.queue.acknowledge(batch,batch.endOffset,true);assertEquals(0,f.queue.queuedSessions())
        f.sink.close()
    }

    @Test fun `natural nested end failure remains observable on later Stop and all sessions can retry`() {
        val f=Fixture();f.start();f.recorder.audio(AudioFrame(31,1,byteArrayOf(1)))
        f.recorder.button(RtbLink.Button.DOUBLE_PRESS)
        f.recorder.audio(AudioFrame(62,2,byteArrayOf(2)))
        assertEquals(2,f.recorder.live.size)
        f.rejectEnds=true
        assertFalse(f.life.streamEnded(f.epoch){f.finalize("muted")})
        f.drain();assertTrue(f.recorder.live.isEmpty())
        assertEquals(2,f.sink.pendingFinalizations());assertEquals(2,f.queue.queuedSessions())
        f.life.disconnect {f.outcomes+=it};f.drain()
        assertEquals(listOf(LinkLifecycle.Outcome.FAILED),f.outcomes)
        assertFalse(f.life.connect());assertEquals(1,f.created)
        f.rejectEnds=false;f.sink.requireFinalized()
        assertEquals(0,f.sink.pendingFinalizations())
        val parent=f.queue.nextBatch()!!;assertTrue(parent.final)
        f.queue.acknowledge(parent,parent.endOffset,true)
        val child=f.queue.nextBatch()!!;assertTrue(child.final)
        assertEquals(parent.id,child.body.getJSONObject("session").getString("parent"))
        f.queue.acknowledge(child,child.endOffset,true)
        assertEquals(0,f.queue.queuedSessions());f.sink.close()
    }
}
