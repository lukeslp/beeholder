package com.lukesteuber.beeholder.nativereview

import com.lukesteuber.beeholder.nativehost.*
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

class ReviewLocalStoreTest {
    @get:Rule val temporary=TemporaryFolder()
    @Test fun completeDraftAndUncertainReceiptSurviveProcessRestartWithoutPlaintext() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val store=f.local();val draft=ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"Synthetic unsaved correction\",\"segments\":[]}",f.now)
            store.saveDraft(draft);val request=UUID.randomUUID().toString()
            store.beginRequest(request,f.source,ReviewOperation.CORRECTION,"{\"changes\":{\"title\":\"Synthetic unsaved correction\"}}")
            store.finishRequest(request,ReviewOutcome.UNCERTAIN)
            val restart=NativeAuthorityStore.reviewer(f.authRoot,f.key,{f.now});val recovered=f.local(restart)
            assertEquals(draft.document,recovered.drafts().single().document)
            assertEquals(ReviewOutcome.UNCERTAIN,recovered.receipts().single().outcome)
            assertTrue(f.localRoot.listFiles()!!.all {!it.readText(Charsets.ISO_8859_1).contains("Synthetic unsaved correction")})
            assertFalse(ReviewDocument.parse(draft.document).toString().contains("Synthetic"));assertFalse(draft.toString().contains("Synthetic"))
        }
    }
    @Test fun requestIdentityCannotSilentlyRepeatOrChangeArgumentsAfterRestart() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val id=UUID.randomUUID().toString();val body="{\"title\":\"Synthetic pending\"}";val store=f.local()
            store.beginRequest(id,f.source,ReviewOperation.CORRECTION,body)
            val duplicate=assertThrows(ReviewRequestAlreadyAttempted::class.java){f.local().beginRequest(id,f.source,ReviewOperation.CORRECTION,body)}
            assertEquals(ReviewOutcome.SENT,duplicate.receipt.outcome)
            assertThrows(IllegalArgumentException::class.java){store.beginRequest(id,f.source,ReviewOperation.CORRECTION,"{\"title\":\"different\"}")}
            store.finishRequest(id,ReviewOutcome.CONFIRMED,"{\"state\":\"complete\"}")
            assertThrows(IllegalArgumentException::class.java){store.finishRequest(id,ReviewOutcome.UNCERTAIN)}
        }
    }
    @Test fun replacementAndRevocationFenceOnlyReviewDerivedDrafts() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val store=f.local();val source=f.source
            store.saveDraft(ReviewDraft(UUID.randomUUID().toString(),source,ReviewOperation.EPISODES,"{\"trip_label\":\"Synthetic draft\"}",f.now))
            val capture=java.io.File(f.root,"capture-untouched").apply {writeText("synthetic capture sentinel")}
            f.authority.enroll(f.enrollment());assertTrue(store.drafts().isEmpty())
            assertThrows(NativeReadUnavailable::class.java){store.saveDraft(ReviewDraft(UUID.randomUUID().toString(),source,ReviewOperation.CORRECTION,"{}",f.now))}
            f.authority.revoke();assertThrows(NativeReadUnavailable::class.java){store.drafts()}
            store.clearReviewData();assertTrue(f.localRoot.listFiles()!!.isEmpty());assertEquals("synthetic capture sentinel",capture.readText())
        }
    }
    @Test fun tamperAndOversizedDraftFailWithoutReplacingEarlierDurableEdit() {
        ReviewFixture(temporary.newFolder()).use {f ->
            val store=f.local();val draft=ReviewDraft(UUID.randomUUID().toString(),f.source,ReviewOperation.CORRECTION,"{\"title\":\"kept\"}",f.now)
            store.saveDraft(draft)
            assertThrows(IllegalArgumentException::class.java){store.saveDraft(draft.copy(document="{\"title\":\""+"x".repeat(ReviewLocalStore.MAX_DOCUMENT_BYTES)+"\"}"))}
            assertEquals(draft.document,store.drafts().single().document)
            val file=f.localRoot.listFiles()!!.single();file.writeBytes(file.readBytes().also {it[it.lastIndex]=(it.last().toInt() xor 1).toByte()})
            assertThrows(Exception::class.java){store.drafts()}
        }
    }
}
