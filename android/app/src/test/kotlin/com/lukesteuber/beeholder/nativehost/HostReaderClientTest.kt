package com.lukesteuber.beeholder.nativehost

import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class HostReaderClientTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun typedCatalogueDetailAndTranscriptUseOnlyEnrolledReader() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val client=HostReaderClient(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()))
            val row=client.catalogue().recordings.single();assertEquals(f.recordId,row.id);assertEquals("ready",row.transcriptState)
            val detail=f.recording().put("summary","Synthetic extractive summary").put("summary_method","extractive").put("summary_source_revision",f.sourceRevision)
                .put("transcript",JSONObject().put("segment_count",1).put("language","en"))
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording",detail)))
            assertEquals("extractive",client.detail(f.recordId,f.revision).summary!!.method)
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording_id",f.recordId).put("revision",f.revision).put("source_revision",f.sourceRevision)
                .put("segments",JSONArray().put(JSONObject().put("start",0).put("end",1.25).put("text","Synthetic spoken fixture"))).put("next_cursor",JSONObject.NULL)))
            assertEquals("Synthetic spoken fixture",client.transcript(f.recordId,f.revision).segments.single().text)
            repeat(3) {val request=f.server.takeRequest(2,TimeUnit.SECONDS)!!;assertEquals("Bearer ${f.token}",request.getHeader("Authorization"));assertEquals("GET",request.method);assertTrue(request.path!!.startsWith("/freebee/native/v1/"))}
        }
    }
    @Test fun redirectsNeverForwardReaderCredentialToOtherOrigin() {
        NativeHostFixture(temporary.newFolder()).use {f ->MockWebServer().use {outside ->outside.start()
            f.server.enqueue(MockResponse().setResponseCode(302).addHeader("Location",outside.url("/stolen")))
            assertThrows(NativeReadUnavailable::class.java) {HostReaderClient(f.authority,f.store()).catalogue()}
            assertEquals(0,outside.requestCount)
        }}
    }
    @Test fun responseScopeMismatchAndUnexpectedContentCannotPublish() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val client=HostReaderClient(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue().put("scope",JSONObject().put("id",f.id).put("epoch",java.util.UUID.randomUUID().toString()))))
            assertThrows(IllegalArgumentException::class.java) {client.catalogue()}
            f.server.enqueue(MockResponse().setBody("<html>Login</html>").addHeader("Content-Type","text/html"))
            assertThrows(IllegalArgumentException::class.java) {client.catalogue()}
            assertNotNull(f.authority.snapshot())
        }
    }
    @Test fun replacingCredentialDuringRequestFencesLateResponse() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val executor=Executors.newSingleThreadExecutor()
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {entered.countDown();check(release.await(3,TimeUnit.SECONDS));return f.json(f.catalogue())}}
            try {
                val future=executor.submit<HostCataloguePage> {HostReaderClient(f.authority,f.store()).catalogue()}
                assertTrue(entered.await(3,TimeUnit.SECONDS))
                f.authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"));release.countDown()
                val error=assertThrows(java.util.concurrent.ExecutionException::class.java) {future.get(3,TimeUnit.SECONDS)}
                assertTrue(error.cause is NativeReadUnavailable)
            } finally {release.countDown();executor.shutdownNow()}
        }
    }
    @Test fun observedRevocationFencesExistingHostCacheWithoutOtherAuthority() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav();val store=f.store();val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            val reader=store.openReader(manifest.source)
            f.server.enqueue(MockResponse().setResponseCode(403))
            assertThrows(NativeReadDenied::class.java) {HostReaderClient(f.authority,store).catalogue()}
            assertNull(f.authority.snapshot())
            assertThrows(NativeReadUnavailable::class.java) {reader.readAt(0,ByteArray(44),0,44)}
            assertTrue(NativeAuthorityStore(f.authRoot,f.key,{f.now}).epoch>manifest.source.binding.localEpoch)
            reader.close()
        }
    }
    @Test fun oldDeniedResponseCannotRevokeReplacementReader() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val executor=Executors.newSingleThreadExecutor()
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {entered.countDown();check(release.await(3,TimeUnit.SECONDS));return MockResponse().setResponseCode(403)}}
            try {
                val future=executor.submit<HostCataloguePage> {HostReaderClient(f.authority,f.store()).catalogue()}
                assertTrue(entered.await(3,TimeUnit.SECONDS));val replacement=f.authority.enroll(f.enrollment("synthetic-native-reader-token-for-tests-0002"));release.countDown()
                assertThrows(java.util.concurrent.ExecutionException::class.java) {future.get(3,TimeUnit.SECONDS)}
                assertEquals(replacement.binding,f.authority.snapshot()!!.binding)
            } finally {release.countDown();executor.shutdownNow()}
        }
    }
    @Test fun manifestCannotIntroduceOtherOriginOrLieAboutWaveShape() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val client=HostReaderClient(f.authority,f.store())
            f.server.enqueue(f.json(f.manifestJson().put("download_path","https://other.invalid/download")))
            assertThrows(IllegalArgumentException::class.java) {client.audioManifest(f.recordId,f.revision)}
            f.server.enqueue(f.json(f.manifestJson().put("byte_length",777)))
            assertThrows(IllegalArgumentException::class.java) {client.audioManifest(f.recordId,f.revision)}
            assertEquals(2,f.server.requestCount)
        }
    }    @Test fun staleRevision409InvalidatesOnlyMatchingHostDownload() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val manifest=f.manifest(wav)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            f.server.enqueue(f.json(JSONObject().put("code","native_source_changed")).setResponseCode(409))
            assertThrows(HostSourceChanged::class.java) {HostReaderClient(f.authority,store).detail(f.recordId,f.revision)}
            assertThrows(HostSourceChanged::class.java) {store.ready(manifest.source)}
            assertNotNull(f.authority.snapshot())
        }
    }
    @Test fun suppliedLoggingOrRewritingInterceptorsCannotBypassOriginPolicy() {
        NativeHostFixture(temporary.newFolder()).use {f ->MockWebServer().use {outside ->outside.start()
            var intercepted=false
            val unsafe=okhttp3.OkHttpClient.Builder().addInterceptor {chain ->intercepted=true;chain.proceed(chain.request().newBuilder().url(outside.url("/unexpected")).build())}.build()
            f.server.enqueue(f.json(f.catalogue()))
            assertEquals(1,HostReaderClient(f.authority,f.store(),unsafe).catalogue().recordings.size)
            assertFalse(intercepted);assertEquals(0,outside.requestCount)
        }}
    }
    @Test fun sourceSpecific403DropsOnlyThatRecordingAndKeepsOtherReaderAccess() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val wav=f.wav(1000);val store=f.store();val manifest=f.manifest(wav);val client=HostReaderClient(f.authority,store)
            store.download(manifest,{offset,count ->wav.copyOfRange(offset.toInt(),offset.toInt()+count)})
            val binding=f.authority.snapshot()!!.binding
            f.server.enqueue(f.json(JSONObject().put("code","native_source_unavailable")).setResponseCode(403))
            assertThrows(HostSourceChanged::class.java) {client.detail(f.recordId,f.revision)}
            assertThrows(HostSourceChanged::class.java) {store.ready(manifest.source)}
            assertEquals(binding,f.authority.snapshot()!!.binding)
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording",f.recording().put("id","other-recording"))))
            assertEquals("other-recording",client.detail("other-recording",f.revision).id)
        }
    }
    @Test fun legacyUnknownTimestampDoesNotRejectOtherCatalogueRows() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val legacy=f.recording().put("id","legacy-non-uuid").put("started_at",JSONObject.NULL)
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray().put(legacy).put(f.recording()))))
            val rows=HostReaderClient(f.authority,f.store()).catalogue().recordings
            assertEquals(2,rows.size);assertNull(rows.first().startedAtMs);assertEquals(1000L,rows.last().startedAtMs)
        }
    }

}
