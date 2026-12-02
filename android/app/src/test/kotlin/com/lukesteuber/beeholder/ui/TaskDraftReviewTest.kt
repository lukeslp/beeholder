package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class TaskDraftReviewTest {
    private val source=ReviewSource("synthetic-task-record","1".repeat(64),"2".repeat(64))
    private fun draft()=ReviewTaskDraft("synthetic-draft",source,"synthetic-task","3".repeat(64),7,"Entered text","",true,changed=true,persisted=true)
    @Test fun anEncryptedDraftRequiresItsExactReviewedIdentityVersionAndBase() {
        val d=draft();d.requireReviewedTask(source,d.taskRevision,d.id,7,true)
        for(pair in listOf(null to null,d.id to null,null to 7L,"different" to 7L,d.id to 6L))
            assertThrows(IllegalArgumentException::class.java){d.requireReviewedTask(source,d.taskRevision,pair.first,pair.second,true)}
        assertThrows(IllegalArgumentException::class.java){d.requireReviewedTask(source.copy(revision="4".repeat(64)),d.taskRevision,d.id,7,true)}
        assertThrows(IllegalArgumentException::class.java){d.requireReviewedTask(source,"5".repeat(64),d.id,7,true)}
    }
    @Test fun oldCallersRemainCompatibleOnlyWithNoEnteredOrEncryptedInputs() {
        val loaded=draft().copy(changed=false,persisted=false)
        loaded.requireReviewedTask(source,loaded.taskRevision,null,null,false)
        assertThrows(IllegalArgumentException::class.java){loaded.requireReviewedTask(source,loaded.taskRevision,null,null,true)}
        assertThrows(IllegalArgumentException::class.java){draft().requireReviewedTask(source,draft().taskRevision,null,null,false)}
    }
    @Test fun storageFailurePendingPersistenceAndConflictCannotReviveAnApproval() {
        for(d in listOf(draft().copy(persisted=false),draft().copy(storageError="Synthetic storage failure"),draft().copy(conflict="Task changed")))
            assertThrows(IllegalArgumentException::class.java){d.requireReviewedTask(source,d.taskRevision,d.id,d.editVersion,true)}
        val current=draft().copy(taskRevision="6".repeat(64),editVersion=8,approved=false,changed=false,persisted=true)
        current.requireReviewedTask(source,current.taskRevision,current.id,8,true)
        assertFalse(current.approved)
    }
}
