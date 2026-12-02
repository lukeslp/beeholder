package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

class StoredTaskDraftTest {
    @get:Rule val temporary=TemporaryFolder()
    private fun draft(f:ReviewFixture)=StoredTaskDraft(StoredTaskDraft.id(f.source,"synthetic-task"),f.source,"synthetic-task","3".repeat(64),4,
        "Synthetic entered task retained after restart","2026-11-05T19:00:00Z",true,true)
    private fun load(f:ReviewFixture,repository:NativeReviewRepository) {
        f.server.enqueue(f.json(f.catalogue()));repository.refresh();f.server.enqueue(f.json(f.tasks()));repository.loadTasks(f.recordId)
    }
    @Test fun encryptedTaskInputsReappearOnlyAfterCurrentSelectedTaskLoading() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();load(f,repo);val saved=draft(f);repo.saveTaskDraft(saved)
            assertTrue(f.localRoot.listFiles()!!.all {!it.readBytes().toString(Charsets.ISO_8859_1).contains(saved.text)})
            val authority=NativeAuthorityStore.reviewer(f.authRoot,f.key,{f.now});val local=f.local(authority)
            val restarted=NativeReviewRepository(authority,local,ReviewClient(authority))
            assertThrows(ReviewSourceUnavailable::class.java){restarted.taskDrafts(f.recordId)}
            f.server.enqueue(f.json(f.catalogue()));restarted.refresh()
            assertThrows(IllegalArgumentException::class.java){restarted.taskDrafts(f.recordId)}
            f.server.enqueue(f.json(f.tasks()));restarted.loadTasks(f.recordId)
            assertEquals(saved,restarted.taskDrafts(f.recordId).single())
            assertEquals(4,f.server.requestCount) // Catalogue/task GETs only; no draft caused a mutation.
        }
    }
    @Test fun changedTaskAndSourceKeepOldInputsButCannotReuseOldApproval() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();load(f,repo);val old=draft(f);repo.saveTaskDraft(old)
            val newer="7".repeat(64);val taskEpoch="8".repeat(64)
            f.server.enqueue(f.json(f.catalogue().put("recordings",JSONArray().put(f.row(r=newer)))));repo.refresh()
            f.server.enqueue(f.json(f.tasks().put("revision",newer).put("tasks",JSONArray().put(f.task().put("task_revision",taskEpoch).put("approved",false)))));repo.loadTasks(f.recordId)
            val retained=repo.taskDrafts(f.recordId).single();val current=repo.entry(f.recordId)!!.source
            assertEquals(old.text,retained.text);assertEquals(old.due,retained.due);assertTrue(retained.approved)
            assertFalse(retained.matches(current,taskEpoch))
            val before=f.server.requestCount
            assertThrows(IllegalArgumentException::class.java){repo.reviewTask(current,retained.taskId,retained.taskRevision,ReviewTaskChanges.Review(retained.text,retained.approved),UUID.randomUUID().toString(),true)}
            assertEquals(before,f.server.requestCount)
            val reset=retained.copy(source=current,taskRevision=taskEpoch,editVersion=5,text="Synthetic loaded current task",approved=false,changed=false)
            repo.saveTaskDraft(reset);val restored=repo.taskDrafts(f.recordId).single()
            assertTrue(restored.matches(current,taskEpoch));assertFalse(restored.approved);assertEquals(reset.text,restored.text)
        }
    }
    @Test fun authorityReplacementRemovalExpiryAndSourceDenialHideStoredTaskText() {
        for(kind in listOf("replace","remove","expire","source-denied"))ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();load(f,repo);repo.saveTaskDraft(draft(f))
            when(kind) {
                "replace" ->{f.authority.enroll(f.enrollment());f.server.enqueue(f.json(f.catalogue()));repo.refresh();f.server.enqueue(f.json(f.tasks()));repo.loadTasks(f.recordId);assertTrue(repo.taskDrafts(f.recordId).isEmpty())}
                "remove" ->{f.authority.revoke();assertThrows(ReviewSourceUnavailable::class.java){repo.taskDrafts(f.recordId)}}
                "expire" ->{f.now+=601000;assertThrows(ReviewSourceUnavailable::class.java){repo.taskDrafts(f.recordId)}}
                else ->{f.server.enqueue(f.error(403,"native_review_source_unavailable"));assertThrows(ReviewSourceUnavailable::class.java){repo.open(f.recordId)};assertThrows(ReviewSourceUnavailable::class.java){repo.taskDrafts(f.recordId)}}
            }
        }
    }
    @Test fun uncertainRequestsDoNotRestoreTaskTextOrSendTheDraftOnRestart() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();load(f,repo);repo.saveTaskDraft(draft(f))
            f.local().beginRequest(UUID.randomUUID().toString(),f.source,ReviewOperation.TASK,"{}")
            val restarted=f.repo();f.server.enqueue(f.json(f.catalogue()));restarted.refresh()
            assertTrue(restarted.entries().isEmpty());assertThrows(ReviewSourceUnavailable::class.java){restarted.taskDrafts(f.recordId)}
            assertEquals(1,restarted.receipts().size);assertEquals(3,f.server.requestCount)
        }
    }
    @Test fun taskDocumentBoundsAndSharedCapacityFailWithoutDeletingRetainedInputs() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val repo=f.repo();load(f,repo);val old=draft(f);repo.saveTaskDraft(old)
            assertThrows(IllegalArgumentException::class.java){old.copy(text="x".repeat(2001))}
            assertThrows(IllegalArgumentException::class.java){old.copy(due="x".repeat(129))}
            repeat(ReviewLocalStore.MAX_RECORDS-1){f.local().saveDraft(ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{}",f.now))}
            assertThrows(IllegalArgumentException::class.java){repo.saveTaskDraft(old.copy(id=UUID.randomUUID().toString(),taskId="new-task"))}
            assertEquals(old,repo.taskDrafts(f.recordId).single())
            val invalid=JSONObject(old.document()).put("approved","true").toString()
            assertThrows(Exception::class.java){StoredTaskDraft.decode(ReviewDraft(old.id,old.source,ReviewOperation.TASK,invalid,f.now))}
        }
    }
}
