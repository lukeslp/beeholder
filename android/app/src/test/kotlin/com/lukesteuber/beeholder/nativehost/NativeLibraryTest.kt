package com.lukesteuber.beeholder.nativehost

import okhttp3.mockwebserver.MockResponse
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder

class NativeLibraryTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun catalogueDoesNotFetchTextOrAudioAndPartialRefreshKeepsExistingRows() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val library=NativeLibrary(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            assertEquals(1,f.server.requestCount);assertNull(library.entries().single().recording.summary)
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray().put(f.recording().put("id","other"))).put("next_cursor","page2")))
            f.server.enqueue(MockResponse().setResponseCode(503))
            assertThrows(NativeReadUnavailable::class.java) {library.refresh()}
            assertEquals(f.recordId,library.entries().single().recording.id)
        }
    }
    @Test fun repeatedCatalogueCursorCannotPublishPartialRows() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val library=NativeLibrary(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray()).put("next_cursor","loop")))
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray()).put("next_cursor","loop")))
            assertThrows(IllegalArgumentException::class.java) {library.refresh()}
            assertEquals(f.recordId,library.entries().single().recording.id)
        }
    }
    @Test fun detailAndTranscriptAreDeliberateAndTranscriptPagesPreserveSourceTimes() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val library=NativeLibrary(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording",f.recording().put("summary","Synthetic summary").put("summary_method","extractive"))))
            fun transcript(start:Int,next:Int?)=JSONObject().put("scope",f.scope()).put("recording_id",f.recordId).put("revision",f.revision).put("source_revision",f.sourceRevision)
                .put("segments",JSONArray().put(JSONObject().put("start",start).put("end",start+1).put("text","Synthetic segment $start"))).put("next_cursor",next ?: JSONObject.NULL)
            f.server.enqueue(f.json(transcript(0,1)));library.open(f.recordId)
            assertEquals(3,f.server.requestCount);assertEquals(1L,library.entry(f.recordId)!!.nextTranscript)
            f.server.enqueue(f.json(transcript(8,null)));library.loadTranscript(f.recordId)
            assertEquals(listOf(0.0,8.0),library.entry(f.recordId)!!.transcript.map {it.startSeconds})
            library.loadTranscript(f.recordId);assertEquals(4,f.server.requestCount)
        }
    }
    @Test fun committedDownloadSurvivesRestartWithoutFabricatingCaptureOrText() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val audio=f.store();val wav=f.wav(1000);val manifest=f.manifest(wav)
            audio.download(manifest,{offset,n ->wav.copyOfRange(offset.toInt(),offset.toInt()+n)})
            val restarted=NativeLibrary(f.authority,f.store())
            val saved=restarted.entries().single()
            assertEquals(f.recordId,saved.recording.id);assertNull(saved.recording.startedAtMs)
            assertNull(saved.recording.summary);assertTrue(saved.transcript.isEmpty());assertEquals(f.sha(wav),saved.ready!!.wavSha256)
            assertEquals(0,f.server.requestCount)
            val reader=audio.openReader(manifest.source)
            restarted.removeAccess();assertTrue(restarted.entries().isEmpty())
            assertThrows(NativeReadUnavailable::class.java) {reader.readAt(0,ByteArray(0),0,0)}
            reader.close()
        }
    }
    @Test fun removingCopyAllowsSameSourceRedownloadWithoutRevokingReadAccess() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val audio=f.store();val wav=f.wav(1000);val m=f.manifest(wav)
            audio.download(m,{offset,n ->wav.copyOfRange(offset.toInt(),offset.toInt()+n)})
            val library=NativeLibrary(f.authority,audio)
            library.removeCopy(f.recordId)
            assertNull(library.entry(f.recordId)!!.ready);assertNotNull(f.authority.snapshot());assertNull(audio.ready(m.source))
            f.server.enqueue(f.json(f.manifestJson(wav)));f.server.enqueue(f.range(wav,0,wav.size-1L))
            library.download(f.recordId)
            assertEquals(f.sha(wav),library.entry(f.recordId)!!.ready!!.wavSha256)
            assertFalse(library.entry(f.recordId)!!.downloading)
        }
    }
    @Test fun expiredAndReplacedAccessCannotDisplayOldCachedTextOrDownloads() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val library=NativeLibrary(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            f.now+=601000;assertTrue(library.entries().isEmpty())
            library.enroll(f.enrollment("synthetic-replacement-reader-token-0002"))
            assertTrue(library.entries().isEmpty());assertEquals(1,f.server.requestCount)
        }
    }
    @Test fun observedAudioExpiryClearsReadyCopyEvenWhenRecordingRevisionIsUnchanged() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val audio=f.store();val wav=f.wav(1000);val manifest=f.manifest(wav)
            audio.download(manifest,{offset,n ->wav.copyOfRange(offset.toInt(),offset.toInt()+n)})
            val library=NativeLibrary(f.authority,audio);val reader=audio.openReader(manifest.source)
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording",f.recording().put("summary","Synthetic summary").put("summary_method","extractive"))))
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording_id",f.recordId).put("revision",f.revision).put("source_revision",f.sourceRevision).put("segments",JSONArray()).put("next_cursor",JSONObject.NULL)))
            library.open(f.recordId)
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray().put(f.recording().put("audio_available",false)))))
            library.refresh()
            val row=library.entry(f.recordId)!!
            assertFalse(row.recording.audioAvailable);assertNull(row.ready);assertNull(row.progress)
            assertEquals("Synthetic summary",row.recording.summary!!.text)
            assertThrows(HostSourceChanged::class.java) {reader.readAt(0,ByteArray(0),0,0)}
            reader.close()
        }
    }
    @Test fun deniedLaterTranscriptPageClearsAlreadyDisplayedTextOnlyForThatSource() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val library=NativeLibrary(f.authority,f.store())
            f.server.enqueue(f.json(f.catalogue()));library.refresh()
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording",f.recording())))
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("recording_id",f.recordId).put("revision",f.revision).put("source_revision",f.sourceRevision)
                .put("segments",JSONArray().put(JSONObject().put("start",0).put("end",1).put("text","Synthetic first page"))).put("next_cursor",1)))
            library.open(f.recordId)
            assertEquals(1,library.entry(f.recordId)!!.transcript.size)
            f.server.enqueue(f.json(JSONObject().put("code","native_source_unavailable")).setResponseCode(403))
            assertThrows(HostSourceChanged::class.java) {library.loadTranscript(f.recordId)}
            assertNull(library.entry(f.recordId));assertNotNull(f.authority.snapshot())
        }
    }
    @Test fun explicitRepairReplacesTamperedCompletedDerivation() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            val audio=f.store();val wav=f.wav(1000);val manifest=f.manifest(wav)
            audio.download(manifest,{offset,n ->wav.copyOfRange(offset.toInt(),offset.toInt()+n)})
            val library=NativeLibrary(f.authority,audio)
            val chunk=f.cacheRoot.walkTopDown().first {it.name=="0.enc"}
            chunk.writeBytes(chunk.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
            f.server.enqueue(f.json(f.manifestJson(wav)));f.server.enqueue(f.range(wav,0,wav.size-1L))
            library.download(f.recordId)
            val ready=library.entry(f.recordId)!!.ready!!
            assertEquals(f.sha(wav),ready.wavSha256)
            audio.openReader(ready.manifest.source).use {reader ->
                val header=ByteArray(44);assertEquals(44,reader.readAt(0,header,0,44));assertEquals("RIFF",header.copyOf(4).toString(Charsets.US_ASCII))
            }
        }
    }
    @Test fun failedSourceInvalidationCommitStillClearsDeniedPresentationInMemory() {
        NativeHostFixture(temporary.newFolder()).use {f ->
            var fail=false
            val audio=EncryptedHostAudioStore(f.cacheRoot,f.key,f.authority,syncDirectory={if(fail)throw java.io.IOException("Synthetic fsync failure")})
            val wav=f.wav(1000);val manifest=f.manifest(wav)
            audio.download(manifest,{offset,n ->wav.copyOfRange(offset.toInt(),offset.toInt()+n)})
            val library=NativeLibrary(f.authority,audio);val before=library.displayEpoch
            fail=true;f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray())))
            assertThrows(java.io.IOException::class.java) {library.refresh()}
            assertTrue(library.entries().isEmpty());assertTrue(library.displayEpoch>before)
        }
    }
}
