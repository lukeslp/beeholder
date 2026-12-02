package io.github.pablocollantes.releasethebee.sink

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.crypto.KeyGenerator
import kotlin.concurrent.thread

class CommandIdentityIndexTest {
    @get:Rule val temp=TemporaryFolder()
    private val key=KeyGenerator.getInstance("AES").apply {init(256)}.generateKey()
    private fun receipt()=JSONObject().put("id","earlier").put("action","mute").put("state","acknowledged")

    @Test fun knownIdsSurviveRestartButAnUnauthenticatedFileNeverBecomesCommandAuthority() {
        val dir=temp.newFolder();val q=DiskOutbox(dir,key);q.saveCommand("earlier",receipt())
        val restarted=DiskOutbox(dir,key)
        assertTrue(restarted.isKnownCommand("earlier"));assertFalse(restarted.isKnownCommand("new-owner-intent"))
        assertEquals("acknowledged",restarted.command("earlier")!!.getString("state"))
        File(dir,"commands/earlier.enc").writeBytes(byteArrayOf(1,2,3))
        val corrupt=DiskOutbox(dir,key);assertTrue(corrupt.isKnownCommand("earlier"))
        assertThrows(Exception::class.java) {corrupt.command("earlier")}
    }

    @Test fun memoryIdentityFenceRemainsAvailableWhileCaptureQueueDiskWriteIsBlocked() {
        val entered=CountDownLatch(1);val release=CountDownLatch(1);val checked=CountDownLatch(1)
        var armed=false
        val q=DiskOutbox(temp.newFolder(),key,syncDirectory={dir ->
            if(armed && dir.name=="sample") {entered.countDown();check(release.await(10,TimeUnit.SECONDS))}
        })
        q.saveCommand("earlier",receipt());q.start(SessionInfo("sample","synthetic",1));armed=true
        val writer=thread(isDaemon=true) {q.append("sample",AudioFrame(1,2,byteArrayOf(1)))}
        assertTrue(entered.await(2,TimeUnit.SECONDS))
        val reader=thread(isDaemon=true) {assertTrue(q.isKnownCommand("earlier"));assertFalse(q.isKnownCommand("new-owner-intent"));checked.countDown()}
        try {assertTrue(checked.await(2,TimeUnit.SECONDS))} finally {release.countDown();writer.join(5000);reader.join(5000)}
        assertFalse(writer.isAlive);assertFalse(reader.isAlive)
    }
}
