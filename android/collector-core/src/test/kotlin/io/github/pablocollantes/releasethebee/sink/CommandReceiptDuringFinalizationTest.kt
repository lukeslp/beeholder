package io.github.pablocollantes.releasethebee.sink

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.KeyGenerator
import kotlin.concurrent.thread

class CommandReceiptDuringFinalizationTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun commandReplayLookupAndDurableReceiptDoNotWaitForSourceFinalization() {
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val commandsDone=CountDownLatch(1)
        val failure=AtomicReference<Throwable?>()
        val retention=object:OutboxRetention {
            override fun start(meta:JSONObject,retainedFromOffset:Long)=Unit
            override fun frame(id:String,offset:Long,sequence:Long,capturedAtMs:Long,bytes:ByteArray)=Unit
            override fun finish(id:String,reason:String,discard:Boolean) {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
            override fun legacyAcknowledgement(id:String,offset:Long,batchSha256:String?,finalized:Boolean)=Unit
            override fun frozen(batch:DiskOutbox.Batch)=Unit
            override fun acknowledged(batch:DiskOutbox.Batch,next:Long,finalized:Boolean,deleted:Boolean,responseBody:String)=Unit
        }
        val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
        val q=DiskOutbox(temporary.newFolder(),key,retention=retention)
        q.saveCommand("previous",JSONObject().put("action","mute").put("state","acknowledged"))
        q.start(SessionInfo("sample","synthetic",1));q.append("sample",AudioFrame(1,2,byteArrayOf(7)))
        val finalizer=thread(isDaemon=true) {try {q.finish("sample","muted")} catch(e:Throwable) {failure.set(e)}}
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        val commands=thread(isDaemon=true) {
            try {
                assertEquals("acknowledged",q.command("previous")!!.getString("state"))
                q.saveCommand("new-mute",JSONObject().put("action","mute").put("state","requested"))
                q.saveCommand("new-mute",JSONObject().put("action","mute").put("state","acknowledged"))
                assertEquals("acknowledged",q.command("new-mute")!!.getString("state"))
                commandsDone.countDown()
            } catch(e:Throwable) {failure.set(e)}
        }
        try {assertTrue("Command receipt waited behind bulk source finalization",commandsDone.await(2,TimeUnit.SECONDS))}
        finally {release.countDown();commands.join(5000);finalizer.join(5000)}
        failure.get()?.let {throw AssertionError(it)}
        assertFalse(commands.isAlive);assertFalse(finalizer.isAlive)
    }
}
