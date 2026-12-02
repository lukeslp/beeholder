package com.lukesteuber.beeholder.nativehost

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.SocketPolicy
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit

class EncryptedHostAudioStoreTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun interruptedDownloadResumesExactIfMatchRangeAfterRestart() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav();val store=f.store();val client=HostReaderClient(f.authority,store)
            f.server.enqueue(f.json(f.manifestJson(wav)));val manifest=client.audioManifest(f.recordId,f.revision)
            f.server.enqueue(f.range(wav,0,EncryptedHostAudioStore.CHUNK_BYTES-1L))
            f.server.enqueue(f.range(wav,EncryptedHostAudioStore.CHUNK_BYTES.toLong(),wav.lastIndex.toLong()).setSocketPolicy(SocketPolicy.DISCONNECT_DURING_RESPONSE_BODY))
            assertThrows(IOException::class.java) {client.downloadAudio(manifest)}
            assertEquals(EncryptedHostAudioStore.CHUNK_BYTES.toLong(),store.progress(manifest.source)!!.savedBytes);assertNull(store.ready(manifest.source))
            val authority=NativeAuthorityStore(f.authRoot,f.key,{f.now});val restarted=f.store(authority);val resumed=HostReaderClient(authority,restarted)
            f.server.enqueue(f.range(wav,EncryptedHostAudioStore.CHUNK_BYTES.toLong(),wav.lastIndex.toLong()))
            val done=resumed.downloadAudio(manifest);assertTrue(done.complete);assertEquals(f.sha(wav),done.wavSha256);assertNotEquals(f.rawDigest,done.wavSha256)
            val requests=(0..3).map {f.server.takeRequest(2,TimeUnit.SECONDS)!!}
            assertEquals("bytes=${EncryptedHostAudioStore.CHUNK_BYTES}-${wav.lastIndex}",requests.last().getHeader("Range"))
            requests.drop(1).forEach {assertEquals(manifest.source.etag,it.getHeader("If-Match"))}
            assertEquals(f.sha(wav),restarted.ready(manifest.source)!!.wavSha256)
            restarted.openReader(manifest.source).use {reader ->val out=ByteArray(40);assertEquals(40,reader.readAt(EncryptedHostAudioStore.CHUNK_BYTES-20L,out,0,out.size));assertArrayEquals(wav.copyOfRange(EncryptedHostAudioStore.CHUNK_BYTES-20,EncryptedHostAudioStore.CHUNK_BYTES+20),out)}
            assertFalse(f.cacheRoot.walkTopDown().any {it.extension in setOf("wav","aac","pcm")})
            assertFalse(f.cacheRoot.walkTopDown().filter {it.isFile}.any {it.readBytes().toString(Charsets.ISO_8859_1).contains("RIFF")})
        }
    }
    @Test fun changedSource412PermanentlyDropsOnlyDerivedHostAudio() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val phone=File(temporary.root,"synthetic-phone-source").apply {writeText("capture sentinel")}
            val wav=f.wav();val store=f.store();val client=HostReaderClient(f.authority,store);val manifest=f.manifest(wav)
            f.server.enqueue(f.range(wav,0,EncryptedHostAudioStore.CHUNK_BYTES-1L));f.server.enqueue(MockResponse().setResponseCode(412))
            assertThrows(HostSourceChanged::class.java) {client.downloadAudio(manifest)}
            assertThrows(HostSourceChanged::class.java) {store.progress(manifest.source)}
            assertThrows(HostSourceChanged::class.java) {f.store().openReader(manifest.source)}
            assertNotNull(f.authority.snapshot());assertEquals("capture sentinel",phone.readText())
        }
    }
    @Test fun changedIdentityHeadersCannotCompleteDownload() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val client=HostReaderClient(f.authority,store);val manifest=f.manifest(wav)
            f.server.enqueue(f.range(wav,0,wav.lastIndex.toLong()).setHeader("X-Freebee-Audio-Source","9".repeat(64)))
            assertThrows(HostSourceChanged::class.java) {client.downloadAudio(manifest)}
            assertThrows(HostSourceChanged::class.java) {store.ready(manifest.source)}
        }
    }
    @Test fun tamperedChunkCannotPlayOrResumeAsVerifiedAudio() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav();val store=f.store();val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            val chunk=f.cacheRoot.walkTopDown().first {it.name=="0.enc"};chunk.writeBytes(chunk.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
            store.openReader(manifest.source).use {reader ->assertThrows(NativeReadUnavailable::class.java) {reader.readAt(0,ByteArray(44),0,44)}}
            var fetched=false
            assertThrows(NativeReadUnavailable::class.java) {store.download(manifest,{_,_->fetched=true;error("must not fetch after cache integrity failure")})}
            assertFalse(fetched)
        }
    }
    @Test fun replacementExpiryAndRevisionChangeFenceAlreadyOpenReaders() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            val reader=store.openReader(manifest.source);reader.readAt(0,ByteArray(44),0,44)
            store.observeRevision(manifest.source.binding,f.recordId,"8".repeat(64))
            assertThrows(HostSourceChanged::class.java) {reader.readAt(44,ByteArray(2),0,2)};reader.close()
            f.authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"))
            assertThrows(NativeReadUnavailable::class.java) {store.ready(manifest.source)}
        }
    }
    @Test fun insufficientFreeSpaceRefusesBeforeAnyFetchAndNeverPrunesCapture() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav();val store=f.store(free={64L*1024*1024});val manifest=f.manifest(wav);var fetches=0
            assertThrows(NativeReadUnavailable::class.java) {store.download(manifest,{_,_->fetches++;ByteArray(0)})}
            assertEquals(0,fetches);assertNull(store.progress(manifest.source));assertNotNull(f.authority.snapshot())
        }
    }
    @Test fun noCompleteManifestPublishesBeforeEveryRangeAndWavValidation() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav();val store=f.store();val manifest=f.manifest(wav)
            assertThrows(IOException::class.java) {store.download(manifest,{offset,count ->if(offset>0)throw IOException("synthetic outage") else wav.copyOfRange(0,count)})}
            assertNull(store.ready(manifest.source));assertFalse(store.progress(manifest.source)!!.complete)
            val broken=wav.copyOf().also {it[0]=0}
            store.discardPartial(manifest.source)
            assertThrows(IllegalArgumentException::class.java) {store.download(manifest,{offset,count ->broken.copyOfRange(offset.toInt(),offset.toInt()+count)})}
            assertNull(store.ready(manifest.source))
        }
    }    @Test fun expiryAndReplacementFencePlaintextChunkAlreadyInReaderMemory() {
        for(change in listOf("expiry","replacement","removal"))NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            store.openReader(manifest.source).use {reader ->
                reader.readAt(0,ByteArray(44),0,44)
                when(change) {"expiry" ->f.now+=601000;"replacement" ->f.authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"));else ->f.authority.revoke()}
                val destination=ByteArray(2){99}
                assertThrows(NativeReadUnavailable::class.java) {reader.readAt(44,destination,0,2)}
                assertArrayEquals(byteArrayOf(99,99),destination)
            }
        }
    }
    @Test fun repairDuringBlockedRangeCannotPublishLateChunkOrPermanentlyInvalidateSource() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val manifest=f.manifest(wav)
            val entered=java.util.concurrent.CountDownLatch(1);val resume=java.util.concurrent.CountDownLatch(1)
            val executor=java.util.concurrent.Executors.newSingleThreadExecutor()
            try {
                val future=executor.submit<HostDownloadProgress> {store.download(manifest,{offset,count ->entered.countDown();check(resume.await(3,TimeUnit.SECONDS));wav.copyOfRange(offset.toInt(),offset.toInt()+count)})}
                assertTrue(entered.await(3,TimeUnit.SECONDS));store.discardPartial(manifest.source);resume.countDown()
                val error=assertThrows(java.util.concurrent.ExecutionException::class.java) {future.get(3,TimeUnit.SECONDS)}
                assertTrue(error.cause is NativeReadUnavailable);assertNull(store.ready(manifest.source))
                assertTrue(store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)}).complete)
            } finally {resume.countDown();executor.shutdownNow()}
        }
    }
    @Test fun duplicateSourceHeadersAreRejectedEvenWhenLastValueMatches() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val client=HostReaderClient(f.authority,store);val manifest=f.manifest(wav)
            f.server.enqueue(f.range(wav,0,wav.lastIndex.toLong()).addHeader("ETag",manifest.source.etag))
            assertThrows(HostSourceChanged::class.java) {client.downloadAudio(manifest)}
        }
    }
    @Test fun completedSourcesAreDiscoverableAfterRestartOnlyForCurrentLiveAuthority() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val manifest=f.manifest(wav);val store=f.store()
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            val restoredAuthority=NativeAuthorityStore(f.authRoot,f.key,{f.now})
            val restored=f.store(restoredAuthority)
            val ready=restored.completed().single();assertEquals(manifest.source,ready.manifest.source);assertEquals(f.sha(wav),ready.wavSha256)
            restoredAuthority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"));assertTrue(restored.completed().isEmpty())
            val later=f.manifest(wav).copy(source=manifest.source.copy(binding=restoredAuthority.snapshot()!!.binding))
            restored.download(later,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            assertEquals(1,restored.completed().size)
            f.now+=601000;assertTrue(restored.completed().isEmpty())
            restoredAuthority.revoke();assertTrue(f.store(NativeAuthorityStore(f.authRoot,f.key,{f.now})).completed().isEmpty())
        }
    }
    @Test fun uncertainInvalidationFsyncIsRetriedBeforeReportingIdempotentSuccess() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            var reject=false;var markerSyncs=0
            val sync:(File)->Unit={directory ->
                if(directory.name=="invalid") {markerSyncs++;if(reject)throw IOException("synthetic invalidation directory fsync failure")}
                java.nio.channels.FileChannel.open(directory.toPath(),java.nio.file.StandardOpenOption.READ).use {it.force(true)}
            }
            val store=EncryptedHostAudioStore(f.cacheRoot,f.key,f.authority,availableBytes={Long.MAX_VALUE/4},syncDirectory=sync)
            val wav=f.wav(1000);val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            reject=true;assertThrows(IOException::class.java) {store.invalidate(manifest.source)}
            assertThrows(HostSourceChanged::class.java) {store.openReader(manifest.source)}
            reject=false;store.invalidateRecording(manifest.source.binding,manifest.source.recordingId)
            assertEquals(2,markerSyncs)
            assertFalse(f.cacheRoot.walkTopDown().any {it.name=="manifest.enc"})
            assertThrows(HostSourceChanged::class.java) {f.store().openReader(manifest.source)}
        }
    }

}
