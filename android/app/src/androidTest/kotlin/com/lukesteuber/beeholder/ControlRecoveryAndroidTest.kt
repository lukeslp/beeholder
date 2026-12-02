package com.lukesteuber.beeholder

import android.os.Handler
import android.os.Looper
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.recordings.*
import io.github.pablocollantes.releasethebee.sink.*
import org.junit.Assert.*
import org.junit.Test
import java.io.File
import java.io.FileOutputStream
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/** Synthetic emulator only: real Android Keystore and main Looper, never BLE. */
class ControlRecoveryAndroidTest {
    @Test fun legacyHardwareKeyLibraryStartsWithOnlyAuthenticatedHeaderReads() {
        val ctx=InstrumentationRegistry.getInstrumentation().targetContext
        val root=File(ctx.cacheDir,"synthetic-recovery-"+UUID.randomUUID()).apply {mkdirs()}
        val key=AndroidOutbox.key();val id=UUID.randomUUID().toString()
        val noSync=object:RecordingDurability {
            override fun syncFile(output:FileOutputStream)=Unit
            override fun syncDirectory(directory:File)=Unit
        }
        try {
            val original=EncryptedRecordingStore(root,key,noSync)
            original.beginSession(RecordingStart(id,"synthetic-device",1000))
            repeat(256) {original.retainFrame(id,it*4L,it.toLong(),1000+it*64L,byteArrayOf(1,2,3,4))}
            original.finishSession(id,"muted")
            val lazy=EncryptedRecordingStore(root,key,noSync,recoverOpenSessionsOnStartup=false,lazyStartup=true)
            assertTrue(lazy.encryptedReadCount()<=3);assertTrue(lazy.metadata(id).verificationPending)
            assertFalse(lazy.metadata(id).allSavedAudioReceived)
            val fresh=UUID.randomUUID().toString();lazy.beginSession(RecordingStart(fresh,"synthetic-device",2000))
            lazy.retainFrame(fresh,0,1,2001,byteArrayOf(7,8,9));lazy.finishSession(fresh,"muted")
            assertTrue(lazy.metadata(id).verificationPending)
            assertArrayEquals(byteArrayOf(7,8,9),lazy.readFrames(lazy.openCursor(fresh)).frames.single().bytes)
            assertEquals(256L,lazy.verifyRecording(id).frameCount)
        } finally {root.deleteRecursively()}
    }

    @Test fun blockedStorageFinalityLeavesAndroidMainLooperResponsive() {
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val sentinel=CountDownLatch(1);val finalized=CountDownLatch(1)
        val delegate=object:AudioSink {
            override fun open()=Unit
            override fun sessionStart(s:SessionInfo)=Unit
            override fun audio(f:AudioFrame)=Unit
            override fun sessionEnd(s:SessionInfo,reason:String,discard:Boolean) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
            override fun close()=Unit
        }
        val sink=OrderedAudioSink(delegate,{},{});val main=Handler(Looper.getMainLooper())
        try {
            main.post {sink.sessionEnd(SessionInfo(UUID.randomUUID().toString(),"synthetic",1000),"muted",false);sink.awaitFinalized {if(it)finalized.countDown()};main.post {sentinel.countDown()}}
            assertTrue(entered.await(2,TimeUnit.SECONDS));assertTrue(sentinel.await(2,TimeUnit.SECONDS))
            assertEquals(1L,finalized.count)
        } finally {release.countDown()}
        assertTrue(finalized.await(5,TimeUnit.SECONDS));val closed=CountDownLatch(1);sink.closeWhenComplete {closed.countDown()}
        assertTrue(closed.await(5,TimeUnit.SECONDS))
    }
}
