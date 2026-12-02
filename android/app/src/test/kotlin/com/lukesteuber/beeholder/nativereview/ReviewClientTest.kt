package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import okhttp3.OkHttpClient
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

class ReviewClientTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun typedCatalogueDetailAndTranscriptUseOnlyFixedReviewerOriginWithoutInheritedLogs() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val spy=AtomicInteger();val http=OkHttpClient.Builder().addInterceptor {spy.incrementAndGet();it.proceed(it.request())}.build()
            val client=ReviewClient(f.authority,http)
            f.server.enqueue(f.json(f.catalogue()));f.server.enqueue(f.json(f.detail()));f.server.enqueue(f.json(f.transcript()))
            assertNull(client.catalogue().recordings.single().startedAtMs);assertEquals("Synthetic saved summary",client.detail(f.recordId,f.revision).summary!!.text)
            val page=client.transcript(f.source);assertEquals("Speaker 1",page.segments.single().speaker)
            repeat(3) {val request=f.server.takeRequest();assertTrue(request.path!!.startsWith("/freebee/native/review/v1/"));assertEquals("Bearer ${f.token}",request.getHeader("Authorization"));assertNull(request.getHeader("Referer"))}
            assertEquals(0,spy.get())
        }
    }
    @Test fun wrongScopeDuplicateKeysAndRedirectCannotYieldReviewText() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority)
            f.server.enqueue(f.json(f.catalogue().put("scope",JSONObject().put("id",UUID.randomUUID().toString()).put("epoch",f.scopeEpoch))))
            assertThrows(IllegalArgumentException::class.java){client.catalogue()}
            f.server.enqueue(MockResponse().addHeader("Content-Type","application/json").setBody("{\"scope\":{},\"scope\":{},\"recordings\":[]}"))
            assertThrows(IllegalArgumentException::class.java){client.catalogue()}
            f.server.enqueue(MockResponse().setResponseCode(302).addHeader("Location","https://outside.invalid/owner"))
            assertThrows(ReviewRejected::class.java){client.catalogue()};assertEquals(3,f.server.requestCount)
        }
    }
    @Test fun reviewApprovalAndCapabilityAreCheckedBeforeAnyMutationRequest() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority)
            assertThrows(IllegalArgumentException::class.java){client.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic edit"),UUID.randomUUID().toString(),false)}
            f.authority.enroll(f.enrollment(setOf("history")))
            assertThrows(IllegalArgumentException::class.java){client.tasks(f.source)}
            assertEquals(0,f.server.requestCount)
        }
    }
    @Test fun staleRevisionWrongSourceAndKnownSource403DoNotDenyOtherEnrolledSources() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val s=f.source
            f.server.enqueue(f.json(f.transcript().put("source_revision","9".repeat(64))))
            assertThrows(IllegalArgumentException::class.java){client.transcript(s)}
            f.server.enqueue(f.error(409,"native_review_conflict"))
            assertThrows(ReviewConflict::class.java){client.tasks(s)}
            f.server.enqueue(f.error(403,"native_review_source_unavailable"))
            assertThrows(ReviewSourceUnavailable::class.java){client.detail(f.recordId,f.revision)}
            f.server.enqueue(f.json(f.detail().put("recording",f.row("another-selected-record"))))
            assertEquals("another-selected-record",client.detail("another-selected-record",f.revision).id);f.authority.requireCurrent(s.binding)
        }
    }
    @Test fun replacementDuringResponseAndLateOld403CannotPublishOrRevokeReplacement() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val count=AtomicInteger()
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {
                entered.countDown();check(release.await(5,TimeUnit.SECONDS));return if(count.getAndIncrement()==0)f.json(f.catalogue()) else f.error(403,"native_review_unavailable")
            }}
            val pool=Executors.newSingleThreadExecutor();val client=ReviewClient(f.authority)
            try {
                val read=pool.submit {assertThrows(NativeReadUnavailable::class.java){client.catalogue()}}
                assertTrue(entered.await(2,TimeUnit.SECONDS));f.authority.enroll(f.enrollment());release.countDown();read.get(3,TimeUnit.SECONDS)
                val before=f.authority.snapshot()!!
                // Delay the old denial with a second request, then replace before it returns.
                val blocked=CountDownLatch(1);val finish=CountDownLatch(1)
                f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {blocked.countDown();check(finish.await(5,TimeUnit.SECONDS));return f.error(403,"native_review_unavailable")}}
                val denial=pool.submit {assertThrows(NativeReadDenied::class.java){client.catalogue()}}
                assertTrue(blocked.await(2,TimeUnit.SECONDS));f.authority.enroll(f.enrollment());val replacement=f.authority.snapshot()!!;finish.countDown();denial.get(3,TimeUnit.SECONDS)
                assertTrue(replacement.binding.localEpoch>before.binding.localEpoch);f.authority.requireCurrent(replacement)
            } finally {release.countDown();pool.shutdownNow()}
        }
    }
    @Test fun mutationEnvelopeAndMetadataOnlyReplayKeepCurrentIdentitySeparateFromOldOperation() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val request=UUID.randomUUID().toString();val newer="8".repeat(64)
            f.server.enqueue(f.json(f.mutation(request,newer)))
            val result=client.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic revised title",segments=listOf(HostTranscriptSegment(0.0,1.0,"Synthetic words","Speaker 1"))),request,true)
            assertEquals(newer,result.currentSource.revision)
            val sent=f.server.takeRequest();assertEquals("POST",sent.method)
            val body=JSONObject(sent.body.readUtf8());assertEquals(request,body.getString("request_id"));assertTrue(body.getBoolean("reviewed"));assertEquals(f.revision,body.getString("revision"));assertEquals(f.rawRevision,body.getString("source_revision"))
            assertEquals(0.0,body.getJSONObject("changes").getJSONArray("segments").getJSONObject(0).getDouble("start"),0.0)
            val replay=f.mutation(request,newer,replayed=true);replay.getJSONObject("operation").put("revision",f.revision)
            f.server.enqueue(f.json(replay))
            val repeated=client.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic revised title"),request,true)
            assertTrue(repeated.replayed);assertNull(repeated.result);assertEquals(f.revision,repeated.operation.revision);assertEquals(newer,repeated.currentSource.revision)
        }
    }
    @Test fun taskEpochAndEpisodeRevisionAreCarriedExactlyAndUncertainWritesNeverAutoRetry() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);val taskRequest=UUID.randomUUID().toString()
            f.server.enqueue(f.json(f.mutation(taskRequest,kind="tasks")));client.reviewTask(f.source,"synthetic-task","3".repeat(64),ReviewTaskChanges.Dismiss(true),taskRequest,true)
            val task=JSONObject(f.server.takeRequest().body.readUtf8());assertEquals("3".repeat(64),task.getString("task_revision"));assertTrue(task.getJSONObject("changes").getBoolean("dismissed"))
            val uncertain=UUID.randomUUID().toString();f.server.enqueue(f.error(409,"native_review_uncertain"))
            assertEquals(uncertain,assertThrows(ReviewMutationUncertain::class.java){client.submitCorrection(f.source,ReviewCorrectionChanges(summary="Synthetic summary"),uncertain,true)}.requestId)
            assertEquals(2,f.server.requestCount)
        }
    }
    @Test fun paginatedCapabilitiesAndPreviewKeepTypedIdentitiesAndNoInference() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val client=ReviewClient(f.authority);f.server.enqueue(f.json(f.tasks()))
            assertEquals("3".repeat(64),client.tasks(f.source).tasks.single().taskRevision)
            val request=f.server.takeRequest();assertTrue(request.path!!.contains("source_revision=${f.rawRevision}"))
            val preview=JSONObject().put("inference_sent",false).put("exact_messages",JSONArray().put("Synthetic evidence only"))
            f.server.enqueue(f.json(f.envelope().put("inference_sent",false).put("preview",preview)))
            assertTrue(client.evidencePreview(f.source,ReviewEvidenceSelection("Synthetic question")).document.json.contains("Synthetic evidence only"))
            f.server.enqueue(f.json(f.envelope().put("inference_sent",false).put("preview",JSONObject(preview.toString()).put("inference_sent",true))))
            assertThrows(IllegalArgumentException::class.java){client.evidencePreview(f.source,ReviewEvidenceSelection("Synthetic question"))}
            f.server.enqueue(f.json(f.envelope().put("inference_sent",true).put("preview",preview)))
            assertThrows(IllegalArgumentException::class.java){client.evidencePreview(f.source,ReviewEvidenceSelection("Synthetic question"))}
        }
    }
}
