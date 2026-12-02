package com.lukesteuber.beeholder.playback

import android.app.Activity
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DataSpec
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken
import androidx.test.core.app.ActivityScenario
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.collector.RetainedOutboxArchive
import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.recordings.RecordingDurability
import com.lukesteuber.beeholder.recordings.RecordingStart
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import io.github.pablocollantes.releasethebee.sink.AudioFrame
import io.github.pablocollantes.releasethebee.sink.DiskOutbox
import io.github.pablocollantes.releasethebee.sink.SessionInfo
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.io.FileOutputStream
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.spec.SecretKeySpec
import kotlin.concurrent.thread

/** Real Media3/extractor/service read against only synthetic retained source.
 * No receiver/socket is configured; final exact ACK retires outbox bytes before Play. */
@RunWith(AndroidJUnit4::class)
@UnstableApi
class OfflineMedia3PlaybackTest {
    private fun waitFor(timeoutMs:Long=10000,predicate:()->Boolean) {
        val deadline=System.nanoTime()+timeoutMs*1_000_000
        while(!predicate() && System.nanoTime()<deadline)Thread.sleep(10)
        assertTrue("Playback state did not settle",predicate())
    }
    @Test fun finalAckDrainKeepsOfflinePlaySeekPauseResumeAndDeletionFence() {
        val context=ApplicationProvider.getApplicationContext<Context>()
        val root=File(context.cacheDir,"synthetic-offline-media3-${UUID.randomUUID()}").apply {mkdirs()}
        val key=SecretKeySpec(ByteArray(32){11},"AES")
        val tombstoneGate=AtomicReference<Pair<CountDownLatch,CountDownLatch>?>()
        val durability=object:RecordingDurability {
            override fun syncFile(output:FileOutputStream)=output.fd.sync()
            override fun syncDirectory(directory:File) {
                if(directory.name=="tombstones")tombstoneGate.get()?.let {(entered,release) ->
                    entered.countDown();check(release.await(5,TimeUnit.SECONDS))
                }
                AndroidOutbox.sync(directory)
            }
        }
        val store=EncryptedRecordingStore(File(root,"retained"),key,durability)
        val outbox=DiskOutbox(File(root,"outbox"),key,syncDirectory=AndroidOutbox::sync,retention=RetainedOutboxArchive(store))
        val id=UUID.randomUUID().toString();val packets=AndroidAacDecoderTest().encodedSine(48,48)
        outbox.start(SessionInfo(id,"synthetic-device",1000))
        var sequence=0L
        packets.forEachIndexed {i,packet ->outbox.append(id,AudioFrame(sequence,1000+i*64L,packet));sequence+=(packet.size+15)/16}
        outbox.finish(id,"muted")
        while(true) {
            val batch=outbox.nextBatch() ?: break
            outbox.acknowledge(batch,batch.endOffset,batch.final,responseBody="{\"session_id\":\"$id\",\"next_offset\":${batch.endOffset},\"finalized\":${batch.final}}")
        }
        assertEquals(0,outbox.queuedSessions());assertEquals(0,outbox.queuedBytes())
        assertTrue(store.metadata(id).allSavedAudioReceived);assertTrue(store.metadata(id).retainedBytes>0)
        val intent=Intent().setComponent(ComponentName(context,"com.lukesteuber.beeholder.ui.debug.BeeholderFixtureActivity"))
        ActivityScenario.launch<Activity>(intent).use {
            val backend=PlaybackRuntime.install(context,store)
            backend.play(id,0)
            waitFor {backend.state.value.phase==PlaybackPhase.PLAYING || backend.state.value.phase==PlaybackPhase.FAILED}
            assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase)
            assertEquals(packets.size*64L,backend.state.value.durationMs)
            backend.pause();waitFor {backend.state.value.phase==PlaybackPhase.PAUSED}
            backend.seek(512);waitFor {backend.state.value.positionMs in 500..600}
            backend.play(id,512);waitFor {backend.state.value.phase==PlaybackPhase.PLAYING}
            backend.pause();waitFor {backend.state.value.phase==PlaybackPhase.PAUSED}
            waitFor {backend.resumePosition(id)>=500}
            val resumeFile=File(File(context.filesDir,"encrypted-pcm-cache-v1"),sha256(id.toByteArray())+"/resume.box")
            SyntheticHostPlaybackScenario.assertPausedResumeStable(backend,resumeFile,500) {backend.resumePosition(id)}
            backend.stop();waitFor {backend.state.value.phase==PlaybackPhase.IDLE};Thread.sleep(250)
            backend.play(id);waitFor {backend.state.value.phase==PlaybackPhase.PLAYING || backend.state.value.phase==PlaybackPhase.FAILED}
            assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase)
            assertTrue(backend.state.value.positionMs>=500)
            SyntheticHostPlaybackScenario.run(context,backend,root,id)
            store.deleteRecording(id,store.metadata(id).generation)
            waitFor {backend.state.value.phase==PlaybackPhase.FAILED}
            assertTrue(backend.state.value.error!!.contains("no longer retained"))
            verifyRawPermitsAndPausedSystemResume(context,backend,store,packets,tombstoneGate)
            backend.stop()
        }
        root.walkBottomUp().forEach {it.delete()}
    }
    private fun verifyRawPermitsAndPausedSystemResume(context:Context,backend:PlaybackBackend,store:EncryptedRecordingStore,
        packets:List<ByteArray>,gate:AtomicReference<Pair<CountDownLatch,CountDownLatch>?>) {
        fun source():String {
            val id=UUID.randomUUID().toString();store.beginSession(RecordingStart(id,"synthetic-permit",1000))
            var offset=0L
            packets.forEachIndexed {i,packet ->store.retainFrame(id,offset,i.toLong(),1000+i*64L,packet);offset+=packet.size}
            store.finishSession(id,"muted",5000);return id
        }
        val unrelated=source();val victim=source()
        backend.play(unrelated,0);waitFor {backend.state.value.id==unrelated && backend.state.value.phase in setOf(PlaybackPhase.PLAYING,PlaybackPhase.FAILED)}
        assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase)
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val failure=AtomicReference<Throwable?>()
        gate.set(entered to release)
        val cleanup=thread(name="synthetic-retirement-io") {try {store.deleteRecording(victim,1)} catch(error:Throwable) {failure.set(error)}}
        try {
            assertTrue(entered.await(3,TimeUnit.SECONDS))
            val mainRan=CountDownLatch(1);val permitted=AtomicReference(false)
            Handler(Looper.getMainLooper()).post {permitted.set(backend.currentPlaybackPermitted());mainRan.countDown()}
            assertTrue("Main waited for an unrelated source tombstone fsync",mainRan.await(1,TimeUnit.SECONDS))
            assertTrue(permitted.get())
        } finally {gate.set(null);release.countDown();cleanup.join(5000)}
        assertNull(failure.get());assertFalse(cleanup.isAlive)
        backend.pause();waitFor {backend.state.value.phase==PlaybackPhase.PAUSED}
        val raw=EncryptedWavDataSource(PlaybackRuntime.cache)
        raw.open(DataSpec(android.net.Uri.parse("beeholder://recording/$unrelated")))
        val buffer=ByteArray(44);assertEquals(44,raw.read(buffer,0,44));assertEquals(1,raw.read(buffer,0,1))
        var future:com.google.common.util.concurrent.ListenableFuture<MediaController>?=null
        val instrumentation=InstrumentationRegistry.getInstrumentation()
        instrumentation.runOnMainSync {future=MediaController.Builder(context,SessionToken(context,ComponentName(context,PlaybackService::class.java))).buildAsync()}
        val system=future!!.get(5,TimeUnit.SECONDS)
        try {
            store.deleteRecording(unrelated,store.metadata(unrelated).generation)
            assertTrue("Buffered PCM survived its retired source",runCatching {raw.read(buffer,0,1)}.isFailure)
            instrumentation.runOnMainSync {system.play()}
            waitFor {backend.state.value.phase==PlaybackPhase.FAILED}
            waitFor {
                var stopped=false
                instrumentation.runOnMainSync {stopped=!system.isPlaying && system.mediaItemCount==0}
                stopped
            }
        } finally {raw.close();instrumentation.runOnMainSync {system.release()}}
    }
}
