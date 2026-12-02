package com.lukesteuber.beeholder.playback

import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.media3.common.util.UnstableApi
import com.lukesteuber.beeholder.recordings.EncryptedRecordingStore
import com.lukesteuber.beeholder.recordings.RecordingDurability
import com.lukesteuber.beeholder.recordings.RecordingStart
import io.github.pablocollantes.releasethebee.sink.AndroidOutbox
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.io.FileOutputStream
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.crypto.spec.SecretKeySpec

@RunWith(AndroidJUnit4::class)
@UnstableApi
class PlaybackCancellationTest {
    @Test fun pauseWhilePreparingPreventsLatePlayback() {
        val context=ApplicationProvider.getApplicationContext<android.content.Context>()
        val root=File(context.cacheDir,"synthetic-playback-${UUID.randomUUID()}").apply {mkdirs()}
        val key=SecretKeySpec(ByteArray(32){42},"AES")
        val durability=object:RecordingDurability {
            override fun syncFile(output:FileOutputStream)=output.fd.sync()
            override fun syncDirectory(directory:File)=AndroidOutbox.sync(directory)
        }
        val source=EncryptedRecordingStore(File(root,"source"),key,durability)
        val id=UUID.randomUUID().toString();source.beginSession(RecordingStart(id,"synthetic",1000))
        source.retainFrame(id,0,0,1000,byteArrayOf(0xff.toByte(),0xf1.toByte(),0x60,0x40,1,0x1f,0xfc.toByte(),1))
        source.finishSession(id,"muted",2000)
        val entered=CountDownLatch(1);val resume=CountDownLatch(1)
        val cache=EncryptedPcmCache(File(root,"cache"),source,key,{
            object:PacketDecoder {
                override fun decode(packet:AdtsPacket,sampleOffset:Long):ByteArray {entered.countDown();check(resume.await(5,TimeUnit.SECONDS));return ByteArray(2048){1}}
                override fun close()=Unit
            }
        },AndroidOutbox::sync,{"fake-pcm-v1"})
        val backend=PlaybackBackend(context,cache)
        try {
            backend.play(id);assertTrue(entered.await(5,TimeUnit.SECONDS));backend.pause()
            val pausedDeadline=System.nanoTime()+5_000_000_000L
            while(backend.state.value.phase!=PlaybackPhase.PAUSED && System.nanoTime()<pausedDeadline)Thread.sleep(10)
            assertEquals(PlaybackPhase.PAUSED,backend.state.value.phase)
            resume.countDown();Thread.sleep(400)
            assertEquals(PlaybackPhase.PAUSED,backend.state.value.phase)
            assertEquals(id,backend.state.value.id)
        } finally {resume.countDown();backend.stop();root.walkBottomUp().forEach {it.delete()}}
    }
}
