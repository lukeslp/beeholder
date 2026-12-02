package io.github.pablocollantes.releasethebee.sink

import io.github.pablocollantes.releasethebee.service.Recorder
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class OrderedAudioSinkTest {
    private class BlockingSink : AudioSink {
        val entered=CountDownLatch(1)
        val release=CountDownLatch(1)
        val events=CopyOnWriteArrayList<String>()
        val audio=CopyOnWriteArrayList<ByteArray>()
        var failFinality=false
        override fun open() {events+="open"}
        override fun sessionStart(s:SessionInfo) {events+="start"}
        override fun audio(f:AudioFrame) {
            entered.countDown();check(release.await(5,TimeUnit.SECONDS))
            audio+=f.adts.copyOf();events+="audio:${f.seq}"
        }
        override fun sessionEnd(s:SessionInfo,reason:String,discard:Boolean) {events+="end:$reason"}
        override fun close() {events+="close"}
        fun finality() {if(failFinality)error("synthetic final marker failure")}
    }
    private fun close(sink:OrderedAudioSink) {
        val done=CountDownLatch(1);sink.closeWhenComplete {done.countDown()}
        assertTrue(done.await(5,TimeUnit.SECONDS))
    }

    @Test fun `accepted audio drains in order and finality never completes ahead of a blocked write`() {
        val disk=BlockingSink();val finalized=CountDownLatch(1);val barriers=CopyOnWriteArrayList<Boolean>()
        val proxy=OrderedAudioSink(disk,disk::finality,{fail("Unexpected source failure")})
        val session=SessionInfo("synthetic","fixture",1000)
        try {
            proxy.open();proxy.sessionStart(session)
            val owner=byteArrayOf(1);proxy.audio(AudioFrame(1,1001,owner));owner[0]=9
            assertTrue(disk.entered.await(5,TimeUnit.SECONDS))
            proxy.audio(AudioFrame(2,1002,byteArrayOf(2)));proxy.sessionEnd(session,"muted",false)
            proxy.awaitFinalized {barriers+=it;finalized.countDown()}
            assertEquals(2,proxy.pendingAudioBytes);assertTrue(proxy.pendingOperations>0)
            assertFalse(finalized.await(100,TimeUnit.MILLISECONDS));assertFalse(disk.events.any {it.startsWith("end:")})
            disk.release.countDown();assertTrue(finalized.await(5,TimeUnit.SECONDS))
            assertEquals(listOf("open","start","audio:1","audio:2","end:muted"),disk.events.toList())
            assertArrayEquals(byteArrayOf(1),disk.audio[0]);assertEquals(listOf(true),barriers.toList())
        } finally {disk.release.countDown();close(proxy)}
    }

    @Test fun `Recorder mute and end remain responsive while storage is blocked`() {
        val disk=BlockingSink();val muted=CountDownLatch(1);val finalized=CountDownLatch(1)
        val proxy=OrderedAudioSink(disk,disk::finality,{})
        val recorder=Recorder({Recorder.Config()},object:Recorder.Output {
            override fun sessionStart(s:SessionInfo)=proxy.sessionStart(s)
            override fun audio(f:AudioFrame)=proxy.audio(f)
            override fun sessionEnd(s:SessionInfo,reason:String,discard:Boolean)=proxy.sessionEnd(s,reason,discard)
            override fun setRecording(on:Boolean,temporary:Boolean) {if(!on)muted.countDown()}
            override fun commandFeedback(start:Boolean,ledShows:Boolean) {}
            override fun schedule(ms:Long,f:()->Unit):()->Unit = {}
            override fun log(line:String) {}
        })
        val ui=Executors.newSingleThreadExecutor()
        try {
            proxy.open();recorder.streamStarted("fixture");recorder.audio(AudioFrame(1,1001,byteArrayOf(1)))
            assertTrue(disk.entered.await(5,TimeUnit.SECONDS))
            ui.submit {recorder.cancelPendingStart();recorder.streamEnded("muted");muted.countDown()}.get(500,TimeUnit.MILLISECONDS)
            assertTrue(muted.await(100,TimeUnit.MILLISECONDS));assertTrue(recorder.live.isEmpty())
            proxy.awaitFinalized {if(it)finalized.countDown()}
            assertFalse(finalized.await(100,TimeUnit.MILLISECONDS))
            disk.release.countDown();assertTrue(finalized.await(5,TimeUnit.SECONDS))
        } finally {disk.release.countDown();close(proxy);ui.shutdownNow()}
    }

    @Test fun `bounded backlog stops admission and preserves its accepted prefix with failed finality`() {
        val disk=BlockingSink();val failures=AtomicInteger();val finality=CountDownLatch(1);var ok=true
        val proxy=OrderedAudioSink(disk,disk::finality,{failures.incrementAndGet()},maxPendingAudioBytes=2)
        val session=SessionInfo("synthetic","fixture",1000)
        try {
            proxy.open();proxy.sessionStart(session);proxy.audio(AudioFrame(1,1001,byteArrayOf(1,2)))
            assertTrue(disk.entered.await(5,TimeUnit.SECONDS))
            proxy.audio(AudioFrame(2,1002,byteArrayOf(3)));proxy.audio(AudioFrame(3,1003,byteArrayOf(4)))
            proxy.sessionEnd(session,"muted",false);proxy.awaitFinalized {ok=it;finality.countDown()}
            assertTrue(proxy.failed);assertEquals(1,failures.get());assertEquals(2,proxy.pendingAudioBytes)
            disk.release.countDown();assertTrue(finality.await(5,TimeUnit.SECONDS));assertFalse(ok)
            assertEquals(listOf("open","start","audio:1","end:storage_unavailable"),disk.events.toList())
            assertEquals(0,proxy.pendingAudioBytes)
        } finally {disk.release.countDown();close(proxy)}
    }

    @Test fun `failed durable end is never published as finalized`() {
        val disk=BlockingSink();disk.release.countDown();disk.failFinality=true
        val afterEnd=AtomicInteger();val failures=AtomicInteger();val finished=CountDownLatch(1);var ok=true
        val proxy=OrderedAudioSink(disk,disk::finality,{failures.incrementAndGet()},{_,_,_ ->afterEnd.incrementAndGet()})
        try {
            proxy.open();proxy.sessionStart(SessionInfo("synthetic","fixture",1000))
            proxy.sessionEnd(SessionInfo("synthetic","fixture",1000),"muted",false)
            proxy.awaitFinalized {ok=it;finished.countDown()}
            assertTrue(finished.await(5,TimeUnit.SECONDS));assertFalse(ok)
            assertEquals(0,afterEnd.get());assertEquals(1,failures.get())
        } finally {close(proxy)}
    }
}
