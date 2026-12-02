package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.nativehost.NativeReadUnavailable
import com.lukesteuber.beeholder.nativereview.*
import kotlinx.coroutines.*
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.nio.channels.FileChannel
import java.nio.file.StandardOpenOption
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

class TaskDraftPersistenceRaceTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun resetWaitsForEncryptedWriteAndOldQueuedTaskCannotResurrectAfterReset() = runBlocking {
        ReviewFixture(temporary.newFolder()).use {f ->
            val block=AtomicBoolean(false);val entered=CountDownLatch(1);val release=CountDownLatch(1)
            val local=f.local(sync={dir ->if(block.compareAndSet(true,false)){entered.countDown();check(release.await(5,TimeUnit.SECONDS))};FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}})
            val repo=f.repo(local);f.server.enqueue(f.json(f.catalogue()));repo.refresh();f.server.enqueue(f.json(f.tasks()));repo.loadTasks(f.recordId)
            val initial=StoredTaskDraft(StoredTaskDraft.id(f.source,"synthetic-task"),f.source,"synthetic-task","3".repeat(64),1,"Synthetic retained task","",true,true)
            repo.saveTaskDraft(initial)
            val writes=ReviewDraftWrites();val old=writes.track(initial.id,2)
            try {
                block.set(true)
                val saving=async(Dispatchers.IO) {writes.write(old) {repo.saveTaskDraft(initial.copy(editVersion=2,text="Synthetic old queued edit"))}}
                assertTrue(withContext(Dispatchers.IO){entered.await(3,TimeUnit.SECONDS)})
                writes.invalidate(initial.id)
                val resetting=async(Dispatchers.IO) {writes.remove {repo.discardDraft(initial.id)}}
                val queued=async(Dispatchers.IO) {writes.write(old) {repo.saveTaskDraft(initial.copy(editVersion=2,text="Must never resurrect"))}}
                release.countDown();saving.await();resetting.await();assertFalse(queued.await());assertFalse(writes.isCurrent(old))
                val fresh=writes.track(initial.id,3)
                assertTrue(writes.write(fresh) {repo.saveTaskDraft(initial.copy(editVersion=3,text="Synthetic loaded current task",approved=false,changed=false))})
                val restored=repo.taskDrafts(f.recordId).single();assertEquals(3L,restored.editVersion);assertEquals("Synthetic loaded current task",restored.text);assertFalse(restored.approved)
            } finally {release.countDown()}
        }
    }
    @Test fun replacementWhileTaskFsyncIsBlockedCannotPublishThatDraftIntoTheNewScope() = runBlocking {
        ReviewFixture(temporary.newFolder()).use {f ->
            val block=AtomicBoolean(false);val entered=CountDownLatch(1);val release=CountDownLatch(1)
            val local=f.local(sync={dir ->if(block.compareAndSet(true,false)){entered.countDown();check(release.await(5,TimeUnit.SECONDS))};FileChannel.open(dir.toPath(),StandardOpenOption.READ).use {it.force(true)}})
            val repo=f.repo(local);f.server.enqueue(f.json(f.catalogue()));repo.refresh();f.server.enqueue(f.json(f.tasks()));repo.loadTasks(f.recordId)
            val old=StoredTaskDraft(StoredTaskDraft.id(f.source,"synthetic-task"),f.source,"synthetic-task","3".repeat(64),1,"Synthetic old authority task","",true,true)
            try {
                block.set(true)
                val saving=async(Dispatchers.IO) {assertThrows(NativeReadUnavailable::class.java){repo.saveTaskDraft(old)}}
                assertTrue(withContext(Dispatchers.IO){entered.await(3,TimeUnit.SECONDS)})
                f.authority.enroll(f.enrollment());val replacement=f.source
                assertNotEquals(old.id,StoredTaskDraft.id(replacement,"synthetic-task"))
                release.countDown();saving.await()
                f.server.enqueue(f.json(f.catalogue()));repo.refresh();f.server.enqueue(f.json(f.tasks()));repo.loadTasks(f.recordId)
                assertTrue(repo.taskDrafts(f.recordId).isEmpty())
            } finally {release.countDown()}
        }
    }
}
