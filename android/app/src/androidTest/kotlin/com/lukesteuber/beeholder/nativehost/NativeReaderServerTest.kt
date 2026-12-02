package com.lukesteuber.beeholder.nativehost

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.security.MessageDigest
import java.util.UUID
import javax.crypto.spec.SecretKeySpec

/** Optional explicit cross-language fixture, on an explicitly selected emulator only.
 * The file contains a synthetic server enrollment, never owner/collector authority.
 * No device/microphone/model access, implicit discovery or public network fallback. */
@RunWith(AndroidJUnit4::class)
class NativeReaderServerTest {
    @Test fun pythonServerCatalogueTranscriptRangesAndEncryptedRestart() {
        val context=ApplicationProvider.getApplicationContext<Context>()
        val input=File(context.cacheDir,"synthetic-native-reader.json")
        assumeTrue("Explicit synthetic Python fixture not supplied",input.isFile)
        val enrollment=input.inputStream().use {NativeEnrollment.parse(it,true)}
        require(enrollment.origin.startsWith("http://127.0.0.1:"))
        val root=File(context.cacheDir,"synthetic-native-server-${UUID.randomUUID()}").apply {mkdirs()}
        val key=SecretKeySpec(ByteArray(32){56},"AES")
        val authority=NativeAuthorityStore(File(root,"authority"),key)
        val audio=EncryptedHostAudioStore(File(root,"audio"),key,authority)
        val library=NativeLibrary(authority,audio)
        try {
            library.enroll(enrollment);library.refresh()
            assertEquals(listOf("synthetic-native-1"),library.entries().map {it.recording.id})
            library.open("synthetic-native-1")
            assertEquals("This is a synthetic implementation fixture.",library.entries().single().recording.summary!!.text)
            assertEquals(0.0,library.entries().single().transcript.single().startSeconds,0.0)
            library.download("synthetic-native-1")
            val ready=library.entries().single().ready!!
            assertTrue(ready.manifest.source.byteLength>44)
            val digest=MessageDigest.getInstance("SHA-256")
            audio.openReader(ready.manifest.source).use {reader ->
                val buffer=ByteArray(32768);var position=0L
                while(position<reader.byteLength) {
                    val n=reader.readAt(position,buffer,0,minOf(buffer.size.toLong(),reader.byteLength-position).toInt())
                    assertTrue(n>0);digest.update(buffer,0,n);position+=n
                }
            }
            assertEquals(ready.wavSha256,digest.digest().joinToString(""){"%02x".format(it)})
            val restarted=NativeLibrary(authority,EncryptedHostAudioStore(File(root,"audio"),key,authority))
            assertEquals(ready,restarted.entries().single().ready)
            assertTrue(restarted.entries().single().transcript.isEmpty())
            val guard=audio.openReader(ready.manifest.source)
            restarted.removeAccess()
            assertTrue(restarted.entries().isEmpty())
            assertThrows(NativeReadUnavailable::class.java) {guard.readAt(0,ByteArray(0),0,0)}
            guard.close()
        } finally {authority.revoke();root.walkBottomUp().forEach {it.delete()}}
    }
}
