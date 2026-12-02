package com.lukesteuber.beeholder.nativereview

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.lukesteuber.beeholder.nativehost.HostTranscriptSegment
import com.lukesteuber.beeholder.nativehost.NativeAuthorityProfile
import com.lukesteuber.beeholder.nativehost.NativeAuthorityStore
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith
import java.io.File
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID
import javax.crypto.spec.SecretKeySpec

/** Opt-in Python-to-Android protocol fixture. The parent supplies both files and an
 * explicit emulator adb-reverse route. This test never discovers devices/servers,
 * starts a server, opens a microphone, touches collector storage or follows URLs.
 * watch/opened below exercises client-reported protocol evidence, not visible UI
 * presentation or physical watch delivery acceptance. */
@RunWith(AndroidJUnit4::class)
class NativeReviewServerTest {
    private fun requestId()=UUID.randomUUID().toString()
    private fun sync(directory:File) {FileChannel.open(directory.toPath(),StandardOpenOption.READ).use {it.force(true)}}
    private fun source(repository:NativeReviewRepository,id:String)=requireNotNull(repository.entry(id)).source
    private fun segments(client:ReviewClient,source:ReviewSource):List<HostTranscriptSegment> {
        val collected=mutableListOf<HostTranscriptSegment>();var cursor=0L;var pages=0
        do {
            val page=client.transcript(source,cursor,1)
            assertEquals(source.binding,page.binding);assertEquals(source.revision,page.revision);assertEquals(source.sourceRevision,page.sourceRevision)
            assertEquals(1,page.segments.size);collected.addAll(page.segments)
            require(++pages<=10)
            val next=page.nextCursor ?: break
            assertTrue(next>cursor);cursor=next
        } while(true)
        assertEquals(3,pages);assertEquals(listOf(0.0,2.0,4.0),collected.map {it.startSeconds})
        assertEquals(listOf(2.0,4.0,6.0),collected.map {it.endSeconds})
        return collected
    }
    private fun jsonSegments(values:List<HostTranscriptSegment>)=JSONArray().also {array ->values.forEach {segment ->
        array.put(JSONObject().put("start",segment.startSeconds).put("end",segment.endSeconds).put("text",segment.text)
            .also {value ->segment.speaker?.let {value.put("speaker",it)}})
    }}
    private fun historicSegments(payload:ReviewDocument):List<HostTranscriptSegment> {
        val rows=JSONObject(payload.json).getJSONObject("transcript").optJSONArray("segments") ?: return emptyList()
        return (0 until rows.length()).map {index ->val row=rows.getJSONObject(index)
            HostTranscriptSegment(row.getDouble("start"),row.getDouble("end"),row.getString("text"),
                if(row.isNull("speaker"))null else row.getString("speaker"))}
    }
    private fun assertReceipt(result:ReviewMutationResult,expected:ReviewSource,request:String,kind:String) {
        assertEquals(expected.binding,result.binding);assertEquals(request,result.operation.requestId)
        assertEquals(expected.recordingId,result.operation.recordingId);assertEquals(kind,result.operation.kind)
        assertEquals("complete",result.operation.state);assertFalse(result.replayed);assertNotNull(result.result)
        assertEquals(expected.binding,result.currentSource.binding)
        assertEquals(expected.recordingId,result.currentSource.recordingId)
        assertEquals(result.currentSource.revision,result.operation.revision)
        assertEquals(result.currentSource.sourceRevision,result.operation.sourceRevision)
    }
    private fun assertMetadataOnly(client:ReviewClient,source:ReviewSource,request:String,kind:String) {
        val status=client.operation(request)
        assertEquals(source.binding,status.binding);assertEquals(request,status.operation.requestId)
        assertEquals(source.recordingId,status.operation.recordingId);assertEquals(kind,status.operation.kind)
        assertEquals("complete",status.operation.state)
        val value=JSONObject(status.document.json)
        assertEquals(setOf("scope","operation"),value.keys().asSequence().toSet())
        assertEquals(source.binding.readerId,value.getJSONObject("scope").getString("id"))
        assertEquals(source.binding.readerEpoch,value.getJSONObject("scope").getString("epoch"))
        assertFalse(value.has("result"));assertFalse(value.has("recording"));assertFalse(value.has("transcript"))
    }
    private fun watchIntent(file:File,expected:ReviewSource):ReviewWatchIntent {
        val value=file.inputStream().use {JSONObject(ReviewDocument.read(it).json)}
        assertEquals(setOf("grant_id","recording_id","revision","start","request_id","watch_request_id"),value.keys().asSequence().toSet())
        fun uuid(name:String)=value.getString(name).also {raw ->val parsed=UUID.fromString(raw);require(parsed.toString()==raw && parsed.version()==4)}
        val start=value.get("start") as Number;val watch=value.get("watch_request_id") as Number
        require(watch.toDouble()==watch.toInt().toDouble())
        return ReviewWatchIntent(uuid("grant_id"),value.getString("recording_id"),value.getString("revision"),start.toDouble(),uuid("request_id"),watch.toInt()).also {
            assertEquals(expected.recordingId,it.recordingId);assertEquals(expected.revision,it.revision)
            assertEquals(2.0,it.startSeconds,0.0);assertEquals(42,it.watchRequestId)
        }
    }
    private fun nativeReviewDocumentSignalRecord(startedAtMs:Long?)=ReviewDocument.parse(JSONObject()
        .put("id","synthetic-android-signal-record").put("createdAt",startedAtMs ?: 1000)
        .put("question","Synthetic private question must stay outside imported observations")
        .put("answer","Synthetic private answer must stay outside imported observations")
        .put("observations",JSONArray()
            .put(JSONObject().put("key","weather.conditions").put("source","Synthetic fixture weather").put("value","Synthetic rain")
                .put("collectedAt",(startedAtMs ?: 1000)+1000).put("measuredAt",startedAtMs?.plus(1000) ?: JSONObject.NULL).put("status","observed"))
            .put(JSONObject().put("key","device.mode").put("source","Synthetic fixture device").put("value","Unselected synthetic observation")
                .put("collectedAt",(startedAtMs ?: 1000)+1000).put("measuredAt",JSONObject.NULL).put("status","unknown")))
        .put("coverage",JSONArray().put(JSONObject().put("key","weather.conditions").put("status","partial").put("observed",2).put("retained",1).put("omitted",1)))
        .toString())

    @Test fun pythonReviewerCorrectionsHistoryTasksContextAndWatchUseTypedScopedProtocol() {
        val context=ApplicationProvider.getApplicationContext<Context>()
        val enrollmentFile=File(context.cacheDir,"synthetic-native-reviewer.json")
        val watchFile=File(context.cacheDir,"synthetic-review-watch.json")
        assumeTrue("Explicit synthetic Python reviewer/watch fixtures not supplied",enrollmentFile.isFile && watchFile.isFile)
        val enrollment=enrollmentFile.inputStream().use {NativeReviewerEnrollment.parse(it,true)}
        val origin=enrollment.origin.toHttpUrl()
        require(enrollment.origin.startsWith("http://127.0.0.1:") && origin.scheme=="http" && origin.host=="127.0.0.1" && origin.encodedPath=="/")
        assertEquals(NativeAuthorityProfile.REVIEWER,enrollment.profile);assertFalse(enrollment.audio)
        assertEquals(setOf("title","summary","transcript"),enrollment.fields)
        assertEquals(setOf("corrections","tasks","history","context","watch"),enrollment.capabilities)
        val root=File(context.cacheDir,"synthetic-native-review-protocol-${requestId()}").apply {check(mkdirs())}
        val key=SecretKeySpec(ByteArray(32){85},"AES")
        val authorityRoot=File(root,"authority");val localRoot=File(root,"drafts")
        var authority=NativeAuthorityStore.reviewer(authorityRoot,key,syncDirectory=::sync)
        try {
            var local=ReviewLocalStore(localRoot,key,authority,syncDirectory=::sync)
            var client=ReviewClient(authority)
            var repository=NativeReviewRepository(authority,local,client)
            repository.enroll(enrollment);repository.refresh()
            assertEquals(setOf("review-correct","review-context","review-watch"),repository.entries().map {it.recording.id}.toSet())
            assertTrue(repository.entries().all {!it.recording.audioAvailable && it.recording.binding.kind==NativeAuthorityProfile.REVIEWER.kind})
            repository.open("review-correct")
            var current=source(repository,"review-correct");val initialSource=current
            val original=segments(client,current)
            assertEquals("extractive",repository.entry("review-correct")!!.recording.summary!!.method)
            repository.loadTranscript("review-correct",true)
            assertEquals(original,repository.entry("review-correct")!!.transcript)
            val draftId=requestId();val draftText="Synthetic unsaved Android review draft"
            val draftDocument=JSONObject().put("title",draftText).put("summary","Synthetic draft summary").put("edit_version",7).put("segments",jsonSegments(original)).toString()
            repository.saveDraft(ReviewDraft(draftId,current,ReviewOperation.CORRECTION,draftDocument,System.currentTimeMillis()))
            // Reconstruct only synthetic authority/draft/repository objects; no app restart or Keystore claim.
            authority=NativeAuthorityStore.reviewer(authorityRoot,key,syncDirectory=::sync)
            local=ReviewLocalStore(localRoot,key,authority,syncDirectory=::sync);client=ReviewClient(authority)
            val changes=mutableListOf<Pair<ReviewSource,ReviewSource?>>()
            repository=NativeReviewRepository(authority,local,client,onSourceChanged={old,new ->changes.add(old to new)})
            repository.refresh();repository.open("review-correct")
            val recovered=repository.drafts().single {it.id==draftId}
            assertEquals(draftText,JSONObject(recovered.document).getString("title"));assertEquals(7,JSONObject(recovered.document).getInt("edit_version"))
            assertTrue(root.walkTopDown().filter {it.isFile}.all {!it.readBytes().toString(Charsets.ISO_8859_1).contains(draftText)})
            current=source(repository,"review-correct");assertEquals(initialSource,current)
            val corrected=original.mapIndexed {index,segment ->if(index==0)segment.copy(text="Synthetic Android corrected words.") else segment}
            val correctionChanges=ReviewCorrectionChanges(title="Synthetic Android reviewed title",summary="Synthetic Android reviewed summary",segments=corrected)
            val correctionRequest=requestId();val correction=repository.submitCorrection(current,correctionChanges,correctionRequest,true)
            assertReceipt(correction,current,correctionRequest,"corrections")
            assertNotEquals(current.revision,correction.currentSource.revision);assertNotEquals(current.sourceRevision,correction.currentSource.sourceRevision)
            assertEquals(current,changes.single().first);assertEquals(correction.currentSource,changes.single().second)
            repository.open("review-correct");assertEquals(corrected,segments(client,correction.currentSource))
            repository.loadHistory("review-correct",true,kind="transcript")
            while(repository.entry("review-correct")!!.nextHistory!=null)repository.loadHistory("review-correct",kind="transcript")
            val historical=repository.entry("review-correct")!!.history.map {metadata ->client.historyVersion(correction.currentSource,metadata.versionId)}
                .first {historicSegments(it.payload)==original}
            assertEquals("transcript",historical.metadata.kind);assertEquals(original,historicSegments(historical.payload))
            assertFalse(JSONObject(historical.payload.json).has("audio"));assertFalse(JSONObject(historical.payload.json).has("summary_inference"))
            // Copy history into the ordinary current editor; there is no history restore mutation.
            val copyRequest=requestId();val copied=repository.submitCorrection(correction.currentSource,ReviewCorrectionChanges(segments=historicSegments(historical.payload)),copyRequest,true)
            assertReceipt(copied,correction.currentSource,copyRequest,"corrections")
            assertNotEquals(initialSource.sourceRevision,copied.currentSource.sourceRevision)
            assertEquals(original,segments(client,copied.currentSource))
            val replay=client.submitCorrection(initialSource,correctionChanges,correctionRequest,true)
            assertTrue(replay.replayed);assertNull(replay.result);assertEquals(copied.currentSource,replay.currentSource)
            assertEquals(correction.currentSource.revision,replay.operation.revision)
            assertEquals(copied.currentSource,source(repository,"review-correct"))
            assertMetadataOnly(client,copied.currentSource,correctionRequest,"corrections")
            repository.loadTasks("review-correct",true)
            var task=repository.entry("review-correct")!!.tasks.first {it.text=="Bring seeds."}
            val taskRequest=requestId();val approved=repository.reviewTask(copied.currentSource,task.id,task.taskRevision,ReviewTaskChanges.Review("Bring seeds.",true),taskRequest,true)
            assertReceipt(approved,copied.currentSource,taskRequest,"tasks");repository.loadTasks("review-correct",true)
            task=repository.entry("review-correct")!!.tasks.first {it.id==task.id};assertTrue(task.approved);assertFalse(task.dismissed)
            val dismissRequest=requestId();repository.reviewTask(copied.currentSource,task.id,task.taskRevision,ReviewTaskChanges.Dismiss(true),dismissRequest,true)
            repository.loadTasks("review-correct",true);task=repository.entry("review-correct")!!.tasks.first {it.id==task.id};assertTrue(task.dismissed)
            val undoRequest=requestId();repository.reviewTask(copied.currentSource,task.id,task.taskRevision,ReviewTaskChanges.Dismiss(false),undoRequest,true)
            repository.loadTasks("review-correct",true);task=repository.entry("review-correct")!!.tasks.first {it.id==task.id};assertFalse(task.dismissed);assertTrue(task.approved)
            assertMetadataOnly(client,copied.currentSource,undoRequest,"tasks")

            repository.open("review-context");val contextSource=source(repository,"review-context")
            repository.loadEpisodes("review-context")
            val document=repository.entry("review-context")!!.episodes!!.copy(tripLabel="Synthetic owner assertion",
                episodes=listOf(ReviewEpisodeRange("synthetic-range",0.0,4.0,"Synthetic range","Synthetic purpose assertion","Synthetic companion assertion")))
            val episodeRequest=requestId();assertReceipt(repository.saveEpisodes(contextSource,document,episodeRequest,true),contextSource,episodeRequest,"episodes")
            repository.loadEpisodes("review-context");assertEquals("Synthetic owner assertion",repository.entry("review-context")!!.episodes!!.tripLabel)
            val signal=nativeReviewDocumentSignalRecord(repository.entry("review-context")!!.recording.startedAtMs)
            val preview=repository.contextPreview(contextSource,signal,listOf(0));val selected=JSONObject(preview.document.json).getJSONObject("context")
            assertEquals(1,selected.getJSONArray("observations").length());assertEquals(0,selected.getJSONObject("selection").getJSONArray("indices").getInt(0))
            assertFalse(preview.document.json.contains("Synthetic private question"));assertFalse(preview.document.json.contains("Synthetic private answer"));assertFalse(preview.document.json.contains("Unselected synthetic observation"))
            val importRequest=requestId();val imported=repository.saveContext(preview,importRequest,true);assertReceipt(imported,contextSource,importRequest,"context-import")
            val contextId=JSONObject(imported.result!!.json).getString("id")
            repository.loadContexts("review-context",true);assertTrue(repository.entry("review-context")!!.contexts.any {it.id==contextId})
            val evidence=repository.evidencePreview(contextSource,ReviewEvidenceSelection("What did the synthetic speaker say?",listOf("synthetic-range"),listOf(contextId),true))
            val exact=JSONObject(evidence.document.json);assertFalse(exact.getBoolean("inference_sent"));assertEquals("none",exact.getJSONObject("profile").getString("backend"))
            assertTrue(evidence.document.json.contains("Synthetic owner assertion"));assertFalse(evidence.document.json.contains("Synthetic private answer"))
            val deleteRequest=requestId();assertReceipt(repository.deleteContext(contextSource,contextId,deleteRequest,true),contextSource,deleteRequest,"context-delete")
            repository.loadContexts("review-context",true);assertFalse(repository.entry("review-context")!!.contexts.any {it.id==contextId})

            repository.open("review-watch");val watchSource=source(repository,"review-watch");val intent=watchIntent(watchFile,watchSource)
            val watchSegments=segments(client,watchSource);val watchPreview=repository.watchPreview(watchSource,intent)
            assertEquals(2.0,watchPreview.startSeconds,0.0);assertEquals(4.0,watchPreview.endSeconds,0.0);assertEquals(watchSegments[1].text,watchPreview.text)
            val openRequest=requestId();val openedPreparation=repository.confirmWatch(watchPreview,ReviewWatchAction.OPEN,openRequest,true)
            assertReceipt(openedPreparation,watchSource,openRequest,"watch-confirm")
            val preparation=JSONObject(openedPreparation.result!!.json);assertEquals("open",preparation.getString("action"));val handoff=preparation.getJSONObject("receipt")
            assertEquals("handoff",handoff.getString("kind"));assertEquals("prepared",handoff.getString("state"));assertEquals(watchSource.recordingId,handoff.getString("recording_id"));assertEquals(watchSource.revision,handoff.getString("revision"))
            assertEquals(42,handoff.getJSONObject("watch_reply").getInt("id"));assertFalse(handoff.has("opened_at"))
            // Protocol-only client evidence: this is deliberately not a visible-source UI assertion.
            val visibleRequest=requestId();val visible=repository.markWatchOpened(watchSource,handoff.getString("id"),visibleRequest,true)
            assertReceipt(visible,watchSource,visibleRequest,"watch-opened")
            val openedReceipt=JSONObject(visible.result!!.json);assertEquals(handoff.getString("id"),openedReceipt.getString("id"))
            assertEquals("opened",openedReceipt.getString("state"));assertEquals("reported-by-owner-client",openedReceipt.getString("evidence"));assertTrue(openedReceipt.getDouble("opened_at")>0)
            assertEquals(42,openedReceipt.getJSONObject("watch_reply").getInt("id"));assertEquals(watchSource.revision,openedReceipt.getString("revision"))
            val bookmarkPreview=repository.watchPreview(watchSource,intent.copy(requestId=requestId()))
            val bookmarkRequest=requestId();val bookmarked=repository.confirmWatch(bookmarkPreview,ReviewWatchAction.BOOKMARK,bookmarkRequest,true)
            assertReceipt(bookmarked,watchSource,bookmarkRequest,"watch-confirm")
            val bookmark=JSONObject(bookmarked.result!!.json);assertEquals("bookmark",bookmark.getString("action"));assertEquals("saved",bookmark.getJSONObject("receipt").getString("state"));assertEquals("bookmark",bookmark.getJSONObject("receipt").getString("kind"))
            assertEquals(watchSource.revision,bookmark.getJSONObject("receipt").getString("revision"))
            assertMetadataOnly(client,watchSource,openRequest,"watch-confirm");assertMetadataOnly(client,watchSource,visibleRequest,"watch-opened")
            assertMetadataOnly(client,watchSource,bookmarkRequest,"watch-confirm")
            assertTrue(repository.receipts().all {it.outcome==ReviewOutcome.CONFIRMED})
        } finally {
            runCatching {authority.revoke()}
            root.walkBottomUp().forEach {it.delete()}
        }
    }
}
