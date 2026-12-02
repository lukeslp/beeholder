package com.lukesteuber.beeholder.retention

import com.lukesteuber.beeholder.recordings.*
import com.lukesteuber.beeholder.ui.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.first
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.Executors

class RetentionCoordinatorTest {
    @Test fun constructingLoadingReviewingAndSavingNeverInvokesCleanup()=runBlocking {
        harness {h ->
            assertEquals(0,h.backend.calls)
            h.act(RetentionAction.Load);h.act(RetentionAction.ReviewPolicy())
            assertNull(h.backend.policy.acknowledgedAudioRetentionMs)
            h.act(RetentionAction.SavePolicy(h.ui.value.policyPreview!!.id))
            assertNull(h.ui.value.policyPreview)
            assertEquals(0,h.backend.removes);assertNull(h.backend.policy.acknowledgedAudioRetentionMs)
            h.act(RetentionAction.ReviewPolicy(48));h.act(RetentionAction.SavePolicy(h.ui.value.policyPreview!!.id))
            assertEquals(48*3_600_000L,h.backend.policy.acknowledgedAudioRetentionMs);assertEquals(0,h.backend.removes)
        }
    }
    @Test fun cleanupIsSeparateAndRechecksCaptureBeforeCallingTheBackend()=runBlocking {
        harness {h ->
            h.act(RetentionAction.Load);h.act(RetentionAction.PreviewCleanup)
            assertEquals(0,h.backend.removes)
            val id=h.ui.value.cleanupPreview!!.id;h.safe=false
            h.act(RetentionAction.ConfirmCleanup(id))
            assertEquals(0,h.backend.removes);assertTrue(h.ui.value.error!=null)
        }
    }
    @Test fun cancelAndExpiredPolicyReviewsCannotSaveOrRemoveAnything()=runBlocking {
        harness {h ->
            h.act(RetentionAction.ReviewPolicy(12));val cancelled=h.ui.value.policyPreview!!.id
            h.act(RetentionAction.CancelPreview);h.act(RetentionAction.SavePolicy(cancelled))
            assertEquals(0,h.backend.saves)
            h.act(RetentionAction.ReviewPolicy(12));val expired=h.ui.value.policyPreview!!.id;h.now+=60_001
            h.act(RetentionAction.SavePolicy(expired));assertEquals(0,h.backend.saves);assertEquals(0,h.backend.removes)
        }
    }
    @Test fun wrongCleanupPreviewDoesNotRemoveAndAnExplicitMatchingConfirmationDoes()=runBlocking {
        harness {h ->
            h.act(RetentionAction.PreviewCleanup);h.act(RetentionAction.ConfirmCleanup("wrong"));assertEquals(0,h.backend.removes)
            h.act(RetentionAction.PreviewCleanup);val id=h.ui.value.cleanupPreview!!.id
            h.act(RetentionAction.ConfirmCleanup(id));assertEquals(1,h.backend.removes);assertEquals(listOf("synthetic"),h.removed)
        }
    }
    @Test fun policyChangedAfterReviewRejectsSaveWithoutCallingCleanup()=runBlocking {
        harness {h ->
            h.act(RetentionAction.ReviewPolicy(12));val id=h.ui.value.policyPreview!!.id
            h.backend.revision++
            h.act(RetentionAction.SavePolicy(id))
            assertEquals(0,h.backend.saves);assertNull(h.backend.policy.acknowledgedAudioRetentionMs)
            assertEquals(0,h.backend.removes);assertNotNull(h.ui.value.error)
        }
    }
    @Test fun queueGuardTreatsExistingAndDanglingPathsAsProtectedWithoutTakingAnOutboxLock() {
        val root=java.nio.file.Files.createTempDirectory("synthetic-retention-queue").toFile()
        val id="00000000-0000-0000-0000-000000000001"
        try {
            assertFalse(retentionQueueReference(root,id))
            val entry=java.io.File(root,id);assertTrue(entry.mkdir());assertTrue(retentionQueueReference(root,id));assertTrue(entry.delete())
            java.nio.file.Files.createSymbolicLink(entry.toPath(),java.io.File(root,"absent-target").toPath())
            assertTrue(retentionQueueReference(root,id))
        } finally {root.deleteRecursively()}
    }
    private suspend fun harness(block:suspend (Harness)->Unit) {
        Executors.newSingleThreadExecutor {Thread(it,"synthetic-retention-ui")}.asCoroutineDispatcher().use {ui ->
            Executors.newSingleThreadExecutor {Thread(it,"synthetic-retention-io")}.asCoroutineDispatcher().use {io ->
                val h=Harness(ui,io)
                try {block(h);assertTrue(h.backend.threads.all {it.startsWith("synthetic-retention-io")})} finally {h.scope.cancel()}
            }
        }
    }
    private class Harness(uiDispatcher:CoroutineDispatcher,io:CoroutineDispatcher) {
        val scope=CoroutineScope(SupervisorJob()+uiDispatcher)
        val ui=MutableStateFlow(RetentionUiState());val backend=Backend();var safe=true;var now=10_000L;var removed=emptyList<String>()
        private val versions=MutableStateFlow(0)
        private val coordinator=RetentionCoordinator(scope,backend,{safe},removed={removed=it},publish={ui.value=it;versions.value++},ioDispatcher=io,clock={now})
        suspend fun act(action:RetentionAction) {
            val before=versions.value;coordinator.dispatch(action)
            withTimeout(5000) {versions.first {it>before && !ui.value.busy}}
        }
    }
    private class Backend:RetentionBackend {
        var policy=RecordingRetentionPolicy();var revision=0L;var calls=0;var saves=0;var removes=0;val threads=mutableListOf<String>()
        private fun call() {calls++;threads+=Thread.currentThread().name}
        override fun state():RecordingRetentionState {call();return RecordingRetentionState(policy,true,revision)}
        override fun savePolicy(expectedRevision:Long,value:RecordingRetentionPolicy) {call();check(expectedRevision==revision);policy=value;revision++;saves++}
        override fun preview():RecordingCleanupPreview {call();return RecordingCleanupPreview("synthetic-preview",0,60_000,policy,listOf(RecordingCleanupItem("synthetic",1,3,1000,1000,"a".repeat(64),"synthetic-receipt")))}
        override fun remove(previewId:String):List<String> {call();check(previewId=="synthetic-preview");removes++;return listOf("synthetic")}
        override fun cancel() {call()}
    }
}
