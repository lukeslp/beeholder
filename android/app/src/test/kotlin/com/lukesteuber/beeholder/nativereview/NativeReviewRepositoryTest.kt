package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.RecordedRequest
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

class NativeReviewRepositoryTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun refreshAndDetailNeverOverwriteDurableDraftAndChangedSourceMakesExplicitConflict() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            val draft=ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"Synthetic local edit\",\"edit_version\":7}",f.now)
            repo.saveDraft(draft);f.server.enqueue(f.json(f.detail()));repo.open(f.recordId)
            assertEquals("Synthetic local edit",JSONObject(repo.drafts().single().document).getString("title"));assertEquals(7,JSONObject(repo.drafts().single().document).getInt("edit_version"))
            val newer="7".repeat(64);f.server.enqueue(f.json(f.catalogue().put("recordings",org.json.JSONArray().put(f.row(r=newer)))));repo.refresh()
            assertEquals(newer,repo.entry(f.recordId)!!.source.revision);assertEquals(f.revision,repo.drafts().single().source.revision)
            assertThrows(ReviewSourceUnavailable::class.java){repo.requireCurrent(draft.source)}
        }
    }
    @Test fun knownSourceDenialFencesDraftPresentationAndLateCatalogueCannotReviveIt() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            repo.saveDraft(ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"Synthetic draft\"}",f.now))
            val entered=CountDownLatch(1);val release=CountDownLatch(1)
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse =
                if(request.path!!.contains("/catalog")) {entered.countDown();check(release.await(5,TimeUnit.SECONDS));f.json(f.catalogue())} else f.error(403,"native_review_source_unavailable")}
            val pool=Executors.newSingleThreadExecutor()
            try {
                val late=pool.submit {repo.refresh()};assertTrue(entered.await(2,TimeUnit.SECONDS))
                assertThrows(ReviewSourceUnavailable::class.java){repo.open(f.recordId)}
                assertTrue(repo.entries().isEmpty());assertTrue(repo.drafts().isEmpty());assertEquals(1,f.local().drafts().size)
                release.countDown();late.get(3,TimeUnit.SECONDS);assertTrue(repo.entries().isEmpty())
            } finally {release.countDown();pool.shutdownNow()}
        }
    }
    @Test fun staleApprovalNeverSendsAndUncertainMutationSurvivesRestartWithoutResend() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            val id=UUID.randomUUID().toString()
            assertThrows(IllegalArgumentException::class.java){repo.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic edit"),id,false)}
            assertEquals(1,f.server.requestCount);assertTrue(f.local().receipts().isEmpty())
            f.server.enqueue(f.error(409,"native_review_uncertain"))
            assertThrows(ReviewMutationUncertain::class.java){repo.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic edit"),id,true)}
            assertTrue(repo.entries().isEmpty());assertEquals(ReviewOutcome.UNCERTAIN,f.local().receipts().single().outcome)
            assertThrows(ReviewSourceUnavailable::class.java){repo.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic edit"),id,true)}
            assertEquals(2,f.server.requestCount)
            val restarted=f.repo();f.server.enqueue(f.json(f.catalogue()));restarted.refresh()
            assertThrows(ReviewSourceUnavailable::class.java){restarted.submitCorrection(f.source,ReviewCorrectionChanges(title="Synthetic edit"),id,true)}
            assertEquals(3,f.server.requestCount)
        }
    }
    @Test fun ownSourceAdvanceAndCallbackFenceOldTextBeforeReceiptFsyncCanBlock() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val writes=AtomicInteger();val changed=mutableListOf<Pair<ReviewSource,ReviewSource?>>()
            val local=f.local(sync={dir ->if(writes.incrementAndGet()==2){entered.countDown();check(release.await(5,TimeUnit.SECONDS))};FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}})
            val repo=f.repo(local) {old,new ->synchronized(changed){changed.add(old to new)}}
            f.server.enqueue(f.json(f.catalogue()));repo.refresh();val old=f.source;val id=UUID.randomUUID().toString();val newer="8".repeat(64)
            f.server.enqueue(f.json(f.mutation(id,newer)));val pool=Executors.newSingleThreadExecutor()
            try {
                val mutation=pool.submit {repo.submitCorrection(old,ReviewCorrectionChanges(title="Synthetic edit"),id,true)}
                assertTrue(entered.await(2,TimeUnit.SECONDS))
                assertEquals(newer,repo.entry(f.recordId)!!.source.revision);assertNull(repo.entry(f.recordId)!!.recording.title)
                assertThrows(ReviewSourceUnavailable::class.java){repo.requireCurrent(old)}
                assertEquals(newer,synchronized(changed){changed.single().second!!.revision})
                release.countDown();mutation.get(3,TimeUnit.SECONDS);assertEquals(ReviewOutcome.CONFIRMED,local.receipts().single().outcome)
            } finally {release.countDown();pool.shutdownNow()}
        }
    }
    @Test fun lateDetailAfterReplacementCannotPublishAndOldDraftIsHidden() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh()
            repo.saveDraft(ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"Synthetic edit\"}",f.now))
            val entered=CountDownLatch(1);val release=CountDownLatch(1);val pool=Executors.newSingleThreadExecutor()
            f.server.dispatcher=object:Dispatcher() {override fun dispatch(request:RecordedRequest):MockResponse {entered.countDown();check(release.await(5,TimeUnit.SECONDS));return f.json(f.detail())}}
            try {
                val late=pool.submit {assertThrows(NativeReadUnavailable::class.java){repo.open(f.recordId)}}
                assertTrue(entered.await(2,TimeUnit.SECONDS));f.authority.enroll(f.enrollment());assertTrue(repo.entries().isEmpty());assertTrue(repo.drafts().isEmpty())
                release.countDown();late.get(3,TimeUnit.SECONDS);assertTrue(repo.entries().isEmpty())
            } finally {release.countDown();pool.shutdownNow()}
        }
    }
    @Test fun taskChangeNeedsTheLoadedExactTaskEpochAndConflictPreservesDraft() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();f.server.enqueue(f.json(f.catalogue()));repo.refresh();val id=UUID.randomUUID().toString()
            assertThrows(IllegalArgumentException::class.java){repo.reviewTask(f.source,"synthetic-task","3".repeat(64),ReviewTaskChanges.Dismiss(true),id,true)}
            f.server.enqueue(f.json(f.tasks()));repo.loadTasks(f.recordId)
            assertThrows(IllegalArgumentException::class.java){repo.reviewTask(f.source,"synthetic-task","4".repeat(64),ReviewTaskChanges.Dismiss(true),id,true)}
            repo.saveDraft(ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"Synthetic correction retained\"}",f.now))
            f.server.enqueue(f.error(409,"native_review_conflict"))
            assertThrows(ReviewConflict::class.java){repo.reviewTask(f.source,"synthetic-task","3".repeat(64),ReviewTaskChanges.Dismiss(true),id,true)}
            assertEquals(ReviewOutcome.REJECTED,f.local().receipts().single().outcome)
            f.server.enqueue(f.json(f.catalogue()));repo.refresh();assertEquals(1,repo.drafts().size)
            assertEquals(4,f.server.requestCount)
        }
    }
}
