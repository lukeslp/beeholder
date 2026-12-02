package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class ReviewProtocolTest {
    @get:Rule val temporary=TemporaryFolder()
    private fun history(f:ReviewFixture,kind:String="transcript",version:String=UUID.randomUUID().toString())=JSONObject().put("version_id",version).put("recording_id",f.recordId)
        .put("kind",kind).put("subject_id",f.recordId).put("created_at",f.now).put("actor","owner").put("reason","changed").put("source_revision",f.rawRevision)
        .put("parent_version_id",JSONObject.NULL).put("payload_digest","5".repeat(64))
    private fun contextPreview(f:ReviewFixture,digest:String)=f.envelope().put("preview",JSONObject().put("recording_id",f.recordId).put("revision",f.revision)
        .put("preview_digest",digest).put("expires_in_seconds",60).put("context",JSONObject().put("observations",JSONArray().put(JSONObject().put("status","unknown")))))
    @Test fun historyIsReadOnlyTypedAndCapabilityKindsCannotLeakAcrossSelection() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val version=history(f)
            f.server.enqueue(f.json(f.envelope().put("versions",JSONArray().put(version)).put("next_cursor",JSONObject.NULL)))
            assertEquals(f.now,client.history(f.source).versions.single().createdAtMs)
            f.server.enqueue(f.json(f.envelope().put("version",JSONObject(version.toString()).put("payload",JSONObject().put("transcript",JSONObject().put("segments",JSONArray().put(JSONObject().put("start",0).put("end",1).put("text","Synthetic historical quote"))))))))
            assertTrue(client.historyVersion(f.source,version.getString("version_id")).payload.json.contains("Synthetic historical quote"))
            repeat(2){assertEquals("GET",f.server.takeRequest().method)}
            f.authority.enroll(f.enrollment(setOf("history")))
            f.server.enqueue(f.json(f.envelope().put("versions",JSONArray().put(history(f,"task"))).put("next_cursor",JSONObject.NULL)))
            assertThrows(IllegalArgumentException::class.java){client.history(f.source)}
        }
    }
    @Test fun episodeDocumentAndContextMutationsCarryIndependentDocumentRevision() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val meta="6".repeat(64)
            val doc=JSONObject().put("recording_id",f.recordId).put("revision",meta).put("source_revision",f.rawRevision).put("stored_source_revision",f.rawRevision)
                .put("stale",false).put("trip_label","Synthetic assertion").put("episodes",JSONArray().put(JSONObject().put("id","one-range").put("start_s",0).put("end_s",1).put("label","Synthetic range").put("purpose","owner assertion").put("companions","not speaker identity")))
            f.server.enqueue(f.json(f.envelope().put("document",doc)));val episodes=client.episodes(f.source)
            assertEquals(meta,episodes.revision);assertEquals("not speaker identity",episodes.episodes.single().companions)
            val request=UUID.randomUUID().toString();f.server.enqueue(f.json(f.mutation(request,kind="episodes")))
            client.saveEpisodes(f.source,episodes,request,true,true)
            f.server.takeRequest();val body=JSONObject(f.server.takeRequest().body.readUtf8())
            assertEquals(meta,body.getJSONObject("document").getString("expected_revision"));assertTrue(body.getJSONObject("document").getBoolean("reviewed_source"))
            val attachment=JSONObject().put("id","7".repeat(64)).put("recording_id",f.recordId).put("revision",f.revision).put("context",JSONObject().put("observations",JSONArray()))
            f.server.enqueue(f.json(f.envelope().put("contexts",JSONArray().put(attachment)).put("next_cursor",JSONObject.NULL)))
            assertEquals("7".repeat(64),client.contexts(f.source).contexts.single().id)
            val delete=UUID.randomUUID().toString();f.server.enqueue(f.json(f.mutation(delete,kind="context-delete")));client.deleteContext(f.source,"7".repeat(64),delete,true)
            f.server.takeRequest();val deletion=f.server.takeRequest();assertEquals("DELETE",deletion.method);assertEquals(4,JSONObject(deletion.body.readUtf8()).length())
        }
    }
    @Test fun contextAndWatchPreviewsAreExactAndRequireFreshExplicitConfirmation() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val digest="8".repeat(64)
            f.server.enqueue(f.json(contextPreview(f,digest)))
            val context=client.contextPreview(f.source,ReviewDocument.parse("{\"observations\":[{\"status\":\"unknown\"}]}"),listOf(0))
            val previewRequest=f.server.takeRequest();assertEquals(4,JSONObject(previewRequest.body.readUtf8()).length())
            val save=UUID.randomUUID().toString();f.server.enqueue(f.json(f.mutation(save,kind="context-import")));client.saveContext(context,save,true)
            assertEquals(digest,JSONObject(f.server.takeRequest().body.readUtf8()).getString("preview_digest"))
            val intent=ReviewWatchIntent(UUID.randomUUID().toString(),f.recordId,f.revision,0.0,UUID.randomUUID().toString(),17)
            val watch=JSONObject().put("grant_id",intent.grantId).put("recording_id",f.recordId).put("revision",f.revision).put("start",0).put("end",1)
                .put("title","Synthetic watch source").put("text","Synthetic selected quote").put("grant_name","Synthetic excerpt").put("preview_digest",digest).put("expires_in_seconds",60)
            f.server.enqueue(f.json(f.envelope().put("preview",watch)));val shown=client.watchPreview(f.source,intent)
            assertEquals(1.0,shown.endSeconds,0.0);val binding=JSONObject(f.server.takeRequest().body.readUtf8()).getJSONObject("binding");assertEquals(6,binding.length());assertEquals(17,binding.getInt("watch_request_id"))
            assertThrows(IllegalArgumentException::class.java){client.confirmWatch(shown,ReviewWatchAction.OPEN,UUID.randomUUID().toString(),false)}
            val confirm=UUID.randomUUID().toString();f.server.enqueue(f.json(f.mutation(confirm,kind="watch-confirm")));client.confirmWatch(shown,ReviewWatchAction.BOOKMARK,confirm,true)
            val confirmation=JSONObject(f.server.takeRequest().body.readUtf8());assertEquals("bookmark",confirmation.getString("action"));assertTrue(confirmation.getBoolean("reviewed"))
        }
    }
    @Test fun newerPreviewSelectionImmediatelyRemovesOldApprovalAndLateAnswerCannotReplaceIt() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh();val document=ReviewDocument.parse("{\"observations\":[{},{}]}")
            val first="3".repeat(64);f.server.enqueue(f.json(contextPreview(f,first)));val old=repo.contextPreview(f.source,document,listOf(0))
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val count=AtomicInteger();val newest="5".repeat(64)
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {
                return if(count.getAndIncrement()==0) {entered.countDown();check(release.await(5,TimeUnit.SECONDS));f.json(contextPreview(f,"4".repeat(64)))} else f.json(contextPreview(f,newest))
            }}
            val pool=Executors.newSingleThreadExecutor()
            try {
                val delayed=pool.submit {assertThrows(NativeReadUnavailable::class.java){repo.contextPreview(f.source,document,listOf(1))}};assertTrue(entered.await(2,TimeUnit.SECONDS))
                assertNull(repo.entry(f.recordId)!!.contextPreview)
                assertThrows(IllegalArgumentException::class.java){repo.saveContext(old,UUID.randomUUID().toString(),true)}
                repo.contextPreview(f.source,document,listOf(0,1));release.countDown();delayed.get(3,TimeUnit.SECONDS)
                assertEquals(newest,repo.entry(f.recordId)!!.contextPreview!!.previewDigest)
            } finally {release.countDown();pool.shutdownNow()}
        }
    }
    @Test fun operationInspectionResolvesOnlyUncertaintyWithoutInstallingHistoricalRevision() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val local=f.local();val request=UUID.randomUUID().toString();local.beginRequest(request,f.source,ReviewOperation.CORRECTION,"{}")
            val repo=f.repo(local);f.server.enqueue(f.json(f.catalogue()));repo.refresh();assertTrue(repo.entries().isEmpty());assertEquals(1,repo.receipts().size)
            val old="9".repeat(64);val op=f.mutation(request,old).getJSONObject("operation")
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("operation",op)))
            assertEquals(old,repo.inspectOperation(request).operation.revision);assertTrue(repo.entries().isEmpty());assertEquals(ReviewOutcome.CONFIRMED,local.receipts().single().outcome)
            f.server.enqueue(f.json(f.catalogue()));repo.refresh();assertEquals(f.revision,repo.entry(f.recordId)!!.source.revision)
        }
    }
    @Test fun watchOpenedIsSeparateExplicitSourcePresentationWithItsOwnDurableRequest() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            val request=UUID.randomUUID().toString();val receipt=UUID.randomUUID().toString()
            assertThrows(IllegalArgumentException::class.java){repo.markWatchOpened(f.source,receipt,request,false)}
            assertEquals(1,f.server.requestCount)
            val result=f.mutation(request).also {it.getJSONObject("operation").put("kind","watch-opened")}
            result.put("result",JSONObject().put("id",receipt).put("kind","handoff").put("state","opened").put("evidence","reported-by-owner-client"))
            f.server.enqueue(f.json(result));assertEquals("watch-opened",repo.markWatchOpened(f.source,receipt,request,true).operation.kind)
            f.server.takeRequest();val sent=f.server.takeRequest();assertTrue(sent.path!!.endsWith("/watch/opened"))
            val body=JSONObject(sent.body.readUtf8());assertEquals(receipt,body.getString("receipt_id"));assertEquals(5,body.length())
            assertEquals(ReviewOutcome.CONFIRMED,repo.receipts().single().outcome)
        }
    }

    @Test fun completedOperationCannotClearKnownSourceDenialOrRestoreItsText() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val local=f.local();val request=UUID.randomUUID().toString()
            local.beginRequest(request,f.source,ReviewOperation.CORRECTION,"{}");local.finishRequest(request,ReviewOutcome.CONFIRMED)
            val repo=f.repo(local);f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            f.server.enqueue(f.error(403,"native_review_source_unavailable"));assertThrows(ReviewSourceUnavailable::class.java){repo.open(f.recordId)}
            f.server.enqueue(f.json(JSONObject().put("scope",f.scope()).put("operation",f.mutation(request).getJSONObject("operation"))))
            repo.inspectOperation(request)
            f.server.enqueue(f.json(f.catalogue()));repo.refresh();assertTrue(repo.entries().isEmpty());assertTrue(repo.drafts().isEmpty());assertEquals(1,repo.receipts().size)
        }
    }
    @Test fun wrongOperationFamilyAndNonV4RequestsCannotClaimAReviewedSave() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority)
            val v1="00000000-0000-1000-8000-000000000000"
            assertThrows(IllegalArgumentException::class.java){client.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic correction"),v1,true)}
            assertEquals(0,f.server.requestCount)
            val request=UUID.randomUUID().toString();f.server.enqueue(f.json(f.mutation(request,kind="tasks")))
            assertThrows(IllegalArgumentException::class.java){client.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic correction"),request,true)}
            assertEquals(1,f.server.requestCount)
        }
    }

    @Test fun aLateHistoricalSelectionCannotReplaceANewerVersionDetail() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            val older=UUID.randomUUID().toString();val newer=UUID.randomUUID().toString();val entered=CountDownLatch(1);val release=CountDownLatch(1)
            fun response(version:String)=f.json(f.envelope().put("version",history(f,version=version).put("payload",JSONObject().put("transcript",JSONObject().put("segments",JSONArray())))))
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {
                return if(request.path!!.contains(older)) {entered.countDown();check(release.await(5,TimeUnit.SECONDS));response(older)} else response(newer)
            }}
            val pool=Executors.newSingleThreadExecutor()
            try {
                val delayed=pool.submit {assertThrows(NativeReadUnavailable::class.java){repo.openHistory(f.recordId,older)}}
                assertTrue(entered.await(2,TimeUnit.SECONDS));repo.openHistory(f.recordId,newer);release.countDown();delayed.get(3,TimeUnit.SECONDS)
                assertEquals(newer,repo.entry(f.recordId)!!.historyVersion!!.metadata.versionId)
            } finally {release.countDown();pool.shutdownNow()}
        }
    }

}
