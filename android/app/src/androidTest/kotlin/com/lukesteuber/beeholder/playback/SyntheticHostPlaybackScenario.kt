package com.lukesteuber.beeholder.playback

import android.content.Context
import androidx.media3.common.util.UnstableApi
import com.lukesteuber.beeholder.nativehost.*
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.UUID
import javax.crypto.spec.SecretKeySpec
import kotlin.math.PI
import kotlin.math.sin

/** Runs inside the existing real local-Media3 fixture so Runtime has one local store.
 * Only synthetic WAV/credential files are opened; no host/network/microphone is used. */
@UnstableApi
internal object SyntheticHostPlaybackScenario {
    private fun waitFor(predicate:()->Boolean) {
        val deadline=System.nanoTime()+10_000_000_000L
        while(!predicate() && System.nanoTime()<deadline)Thread.sleep(10)
        assertTrue("Synthetic HOST playback did not settle",predicate())
    }
    /** Saving is asynchronous. Start the unchanged-write check only after the
     * current paused position is durable; a prior existing file is not that ACK. */
    fun assertPausedResumeStable(backend:PlaybackBackend,file:File,minimumPosition:Long,readPosition:()->Long) {
        var previousPosition:Long?=null
        var previousStamp=0L
        var stableSince=0L
        waitFor {
            assertEquals(PlaybackPhase.PAUSED,backend.state.value.phase)
            val before=file.lastModified()
            val saved=readPosition()
            val stamp=file.lastModified()
            if(!file.isFile || before!=stamp || saved<minimumPosition || saved!=backend.state.value.positionMs)false
            else {
                if(previousPosition!=saved) {
                    previousPosition=saved;previousStamp=stamp;stableSince=System.nanoTime()
                } else assertEquals("Paused playback rewrote unchanged committed resume metadata",previousStamp,stamp)
                System.nanoTime()-stableSince>=1_100_000_000L
            }
        }
    }
    fun run(context:Context,backend:PlaybackBackend,parent:File,localId:String) {
        val root=File(parent,"synthetic-host").apply {mkdirs()};val key=SecretKeySpec(ByteArray(32){57},"AES")
        val clock={System.currentTimeMillis()};val authRoot=File(root,"authority");val cacheRoot=File(root,"audio")
        val authority=NativeAuthorityStore(authRoot,key,clock,AndroidOutbox::sync)
        val credential=JSONObject().put("version",1).put("kind","beeholder-native-reader").put("id",UUID.randomUUID().toString()).put("epoch",UUID.randomUUID().toString())
            .put("token","synthetic-host-playback-reader-token-0001").put("base_url","https://synthetic-host.invalid/")
            .put("expires_at",clock()/1000+600).put("fields",JSONArray()).put("audio",true)
        authority.enroll(NativeEnrollment.parse(credential.toString().byteInputStream()))
        val store=EncryptedHostAudioStore(cacheRoot,key,authority,availableBytes={Long.MAX_VALUE/4},syncDirectory=AndroidOutbox::sync)
        val samples=16000*12
        val pcm=ByteBuffer.allocate(samples*2).order(ByteOrder.LITTLE_ENDIAN)
        repeat(samples) {i ->val gap=i in 16000 until 17024 || i in 48000 until 49024;pcm.putShort(if(gap)0 else (sin(2*PI*440*i/16000)*6000).toInt().toShort())}
        val wav=wavHeader(samples.toLong())+pcm.array()
        val ref=HostSourceRef(authority.snapshot()!!.binding,"legacy-host-id","1".repeat(64),"2".repeat(64),"3".repeat(64),"\"${"3".repeat(64)}\"",wav.size.toLong(),"4".repeat(64),"synthetic-host-pcm-v1")
        val info=HostAudioDiagnostics(true,7,2,2,listOf(HostAudioGap(1.0,1.064,"undecodable_packet")),true)
        val manifest=HostAudioManifest(ref,16000,1,samples.toLong(),12000,info,"/freebee/native/v1/recordings/legacy-host-id/playback.wav?revision=${ref.revision}&audio_source=${ref.audioSource}")
        store.download(manifest,{offset,count->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
        val ready=store.ready(ref)!!;val presentation="host-$localId"
        PlaybackRuntime.attachHostStore(store)
        try {
            backend.playHost(ready,presentation)
            waitFor {backend.state.value.id==presentation && backend.state.value.phase in setOf(PlaybackPhase.PLAYING,PlaybackPhase.FAILED)}
            assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase)
            assertEquals(presentation,backend.state.value.id);assertEquals(ref,backend.state.value.hostSource)
            assertEquals(12000,backend.state.value.durationMs);assertTrue(backend.state.value.unknownLoss);assertTrue(backend.state.value.gapDetailsTruncated)
            assertEquals(AudioGap(16000,17024,"undecodable_packet"),backend.state.value.gaps.single())
            backend.pause();waitFor {backend.state.value.phase==PlaybackPhase.PAUSED}
            backend.seek(9000);waitFor {backend.state.value.positionMs in 8990..9100}
            backend.playHost(ready,presentation);waitFor {backend.state.value.phase==PlaybackPhase.PLAYING}
            backend.pause();waitFor {backend.state.value.phase==PlaybackPhase.PAUSED}
            val resume=File(context.filesDir,"encrypted-host-resume-v1/${hostPlaybackKey(ref)}.enc")
            val positions=HostResumePositions(resume.parentFile!!,AndroidOutbox.key(),AndroidOutbox::sync)
            store.openReader(ref).use {guard ->assertPausedResumeStable(backend,resume,8990) {positions.read(ref,guard)}}
            backend.stop();waitFor {backend.state.value.phase==PlaybackPhase.IDLE};Thread.sleep(250)
            val restoredAuthority=NativeAuthorityStore(authRoot,key,clock,AndroidOutbox::sync)
            val restored=EncryptedHostAudioStore(cacheRoot,key,restoredAuthority,availableBytes={Long.MAX_VALUE/4},syncDirectory=AndroidOutbox::sync)
            PlaybackRuntime.attachHostStore(restored)
            backend.playHost(restored.completed().single(),presentation)
            waitFor {backend.state.value.id==presentation && backend.state.value.phase in setOf(PlaybackPhase.PLAYING,PlaybackPhase.FAILED)}
            assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase);assertTrue(backend.state.value.positionMs>=8990)
            // ExoPlayer may hold the entire short WAV. The independent guard must still stop it.
            restoredAuthority.revoke()
            waitFor {backend.state.value.phase==PlaybackPhase.FAILED}
            assertTrue(backend.state.value.error!!.contains("read access"))
            PlaybackRuntime.attachHostStore(null)
            backend.play(localId,512)
            waitFor {backend.state.value.id==localId && backend.state.value.phase in setOf(PlaybackPhase.PLAYING,PlaybackPhase.FAILED)}
            assertEquals(backend.state.value.error,PlaybackPhase.PLAYING,backend.state.value.phase);assertNull(backend.state.value.hostSource)
        } catch(error:Throwable) {backend.stop();throw error}
        finally {PlaybackRuntime.attachHostStore(null)}
    }
}
