package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.ui.ReviewSource
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Test
import java.nio.file.Files
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Exercises the same latest-intent, editor-lease and serialized-write fences used in production. */
class ReviewConcurrencyTest {
    @Test fun slowImportCannotReviveAuthorityAfterExplicitRemove() = runBlocking {
        val fence=ReviewAuthorityFence();var authority:String?="original"
        val parsed=CompletableDeferred<Unit>()
        val old=fence.incrementAndGet()
        val importing=async {parsed.await();fence.commit(old) {authority="older-import"}}
        val remove=fence.incrementAndGet();fence.commit(remove) {authority=null}
        parsed.complete(Unit)
        replaced {importing.await()}
        assertNull(authority)
    }

    @Test fun reversedImportCompletionInstallsOnlyTheLatestIntent() = runBlocking {
        val fence=ReviewAuthorityFence();var authority:String?=null;var obsoleteWrites=0
        val first=fence.incrementAndGet();val second=fence.incrementAndGet()
        fence.commit(second) {authority="second"}
        replaced {fence.commit(first) {obsoleteWrites++;authority="first"}}
        assertEquals("second",authority);assertEquals(0,obsoleteWrites)
    }

    @Test fun removeWaitsForInFlightCommitAndOldCompletionCannotPublish() = runBlocking {
        val fence=ReviewAuthorityFence();var authority:String?="original";val publications=mutableListOf<String>()
        val entered=CompletableDeferred<Unit>();val release=CompletableDeferred<Unit>()
        val first=fence.incrementAndGet()
        val old=async(start=CoroutineStart.UNDISPATCHED) {fence.commit(first) {entered.complete(Unit);release.await();authority="old"};publications+="old"}
        entered.await()
        val second=fence.incrementAndGet()
        val removal=async(start=CoroutineStart.UNDISPATCHED) {fence.commit(second) {authority=null};publications+="removed"}
        assertFalse(removal.isCompleted)
        release.complete(Unit);replaced {old.await()};removal.await()
        assertNull(authority);assertEquals(listOf("removed"),publications)
    }

    @Test fun editorAndSelectionAreFrozenBeforeTheDraftFlushCanSuspend() = runBlocking {
        val gate=ReviewEditorGate();val lease=gate.begin(1,source(),"synthetic-request")
        val flush=CompletableDeferred<Unit>()
        val saving=async {flush.await();assertTrue(gate.owns(lease))}
        assertTrue(gate.busy)
        assertThrows(IllegalStateException::class.java) {gate.begin(1,source().copy(recordingId="other"))}
        flush.complete(Unit);saving.await()
        assertTrue(gate.end(lease));assertFalse(gate.busy)
    }

    @Test fun anOldFinallyCannotReleaseAReplacementAuthoritysEditor() {
        val gate=ReviewEditorGate();val old=gate.begin(1,source(),"old-request")
        gate.reset();val replacement=gate.begin(2,source(),"new-request")
        assertFalse(gate.end(old));assertTrue(gate.busy);assertTrue(gate.owns(replacement))
        assertTrue(gate.end(replacement))
    }

    @Test fun supersededDraftsAreSkippedBeforeTheirFullDocumentIsEncoded() = runBlocking {
        val writes=ReviewDraftWrites();val old=writes.track("draft",2);val current=writes.track("draft",3)
        val encoded=mutableListOf<String>()
        Executors.newSingleThreadExecutor {r ->Thread(r,"synthetic-review-io")}.asCoroutineDispatcher().use {worker ->
            withContext(worker) {
                assertFalse(writes.write(old) {encoded+="obsolete"})
                assertTrue(writes.write(current) {encoded+=Thread.currentThread().name})
            }
        }
        assertEquals(1,encoded.size);assertTrue(encoded.single().startsWith("synthetic-review-io"))
    }

    @Test fun discardWaitsForInFlightWriteAndQueuedOldSaveCannotResurrectTheFile() = runBlocking {
        val root=Files.createTempDirectory("synthetic-review-draft").toFile();val file=root.resolve("synthetic-draft")
        val writes=ReviewDraftWrites();val version=writes.track("draft",2)
        val entered=CountDownLatch(1);val release=CountDownLatch(1)
        try {
            val writer=async(Dispatchers.IO) {writes.write(version) {entered.countDown();check(release.await(5,TimeUnit.SECONDS));file.writeText("synthetic old draft")}}
            assertTrue(withContext(Dispatchers.IO) {entered.await(5,TimeUnit.SECONDS)})
            writes.invalidate("draft") // Same ordering as coordinator discard: invalidate BEFORE waiting.
            val remove=async(Dispatchers.IO) {writes.remove {if(file.exists())check(file.delete())}}
            val queued=async(Dispatchers.IO) {writes.write(version) {file.writeText("must never return")}}
            release.countDown();writer.await();remove.await();assertFalse(queued.await())
            assertFalse(file.exists())
        } finally {release.countDown();root.deleteRecursively()}
    }

    @Test fun reloadOfTheSameEpisodeIdDoesNotRevalidateAnOlderQueuedVersion() = runBlocking {
        val writes=ReviewDraftWrites();val former=writes.track("stable-episode-id",1)
        val saved=mutableMapOf("stable-episode-id" to "dirty assertion draft")
        writes.invalidate(former.id);writes.remove {saved.remove(former.id)}
        assertTrue(saved.isEmpty()) // Restoring after the serialized delete cannot find the old draft.
        val fresh=writes.track(former.id,1)
        assertFalse(writes.write(former) {saved[former.id]="old dirty draft"})
        assertTrue(writes.write(fresh) {saved[fresh.id]="fresh current document"})
        assertEquals("fresh current document",saved[former.id])
    }

    @Test fun aFixedActionTicketCannotAdoptTheNextAuthorityAfterAnAwait() = runBlocking {
        val fence=ReviewAuthorityFence();val original=fence.incrementAndGet()
        val waiting=CompletableDeferred<Unit>();var published=false
        val action=async(ReviewWorkTicket(original)) {waiting.await();fence.requireCurrent(coroutineContext[ReviewWorkTicket]!!.generation);published=true}
        fence.incrementAndGet();waiting.complete(Unit);replaced {action.await()}
        assertFalse(published)
    }

    private suspend fun replaced(block:suspend ()->Unit) {
        try {withTimeout(5000) {block()};fail("Obsolete review work must be cancelled")} catch(_:ReviewWorkReplaced) { }
    }
    private fun source()=ReviewSource("synthetic", "a".repeat(64), "b".repeat(64))
}
