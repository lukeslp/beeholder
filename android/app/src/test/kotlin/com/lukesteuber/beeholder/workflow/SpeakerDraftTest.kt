package com.lukesteuber.beeholder.workflow

import com.lukesteuber.beeholder.nativehost.HostTranscriptSegment
import com.lukesteuber.beeholder.nativehost.NativeAuthorityStore
import com.lukesteuber.beeholder.nativereview.ReviewClient
import com.lukesteuber.beeholder.nativereview.ReviewCorrectionChanges
import com.lukesteuber.beeholder.nativereview.ReviewDraft
import com.lukesteuber.beeholder.nativereview.ReviewFixture
import com.lukesteuber.beeholder.nativereview.ReviewOperation
import com.lukesteuber.beeholder.nativereview.ReviewSourceUnavailable
import com.lukesteuber.beeholder.ui.ReviewSegment
import com.lukesteuber.beeholder.ui.ReviewSource
import com.lukesteuber.beeholder.ui.ReviewTranscriptDraft
import com.lukesteuber.beeholder.ui.withSpeakerCorrection
import kotlinx.coroutines.runBlocking
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

class SpeakerDraftTest {
    @get:Rule val temporary = TemporaryFolder()
    private fun draft() = ReviewTranscriptDraft(
        UUID.randomUUID().toString(), ReviewSource("synthetic-review-record", "1".repeat(64), "2".repeat(64)),
        7, "Synthetic title", "Synthetic summary",
        listOf(ReviewSegment(0.0, 1.0, "First synthetic words", "Speaker 1"),
            ReviewSegment(1.0, 2.0, "Second synthetic words", "Speaker 1")),
        changed = true, persisted = true,
    )

    @Test fun ownerLabelIsTrimmedAndChangesOnlyTheSelectedSegment() {
        val before = draft()
        val after = before.withSpeakerCorrection(0, "  Owner-entered speaker  ")
        assertEquals("Owner-entered speaker", after.segments[0].speaker)
        assertEquals(before.segments[0].copy(speaker = "Owner-entered speaker"), after.segments[0])
        assertEquals(before.segments[1], after.segments[1])
        assertEquals(before.source, after.source)
        assertEquals(before.segments[0].startSeconds, after.segments[0].startSeconds, 0.0)
        assertEquals(before.segments[0].endSeconds, after.segments[0].endSeconds, 0.0)
    }

    @Test fun emptyLabelLeavesSpeakerUnknownAndInvalidEditsPreserveTheDraft() {
        val before = draft()
        assertNull(before.withSpeakerCorrection(0, " \t\n ").segments[0].speaker)
        assertEquals("x".repeat(100), before.withSpeakerCorrection(0, "  " + "x".repeat(100) + "  ").segments[0].speaker)
        assertThrows(IllegalArgumentException::class.java) { before.withSpeakerCorrection(0, "x".repeat(101)) }
        assertThrows(IllegalArgumentException::class.java) { before.withSpeakerCorrection(-1, "Synthetic label") }
        assertThrows(IllegalArgumentException::class.java) { before.withSpeakerCorrection(2, "Synthetic label") }
        assertEquals("Speaker 1", before.segments[0].speaker)
    }

    @Test fun currentSpeakerVersionAndUnknownSurviveEncryptedRestart() = runBlocking {
        ReviewFixture(temporary.newFolder()).use { f ->
            val store = f.local()
            val writes = ReviewDraftWrites()
            val before = draft()
            val older = before.withSpeakerCorrection(0, "Synthetic old speaker").copy(editVersion = 8)
            val oldTicket = writes.track(before.id, older.editVersion)
            val current = before.withSpeakerCorrection(0, "Synthetic reviewed speaker").withSpeakerCorrection(1, "").copy(editVersion = 9)
            val currentTicket = writes.track(before.id, current.editVersion)
            assertFalse(writes.write(oldTicket) { store.saveDraft(stored(f, older)) })
            assertTrue(writes.write(currentTicket) { store.saveDraft(stored(f, current)) })

            val restartedAuthority = NativeAuthorityStore.reviewer(f.authRoot, f.key, { f.now })
            val recovered = f.local(restartedAuthority).drafts().single()
            val document = JSONObject(recovered.document)
            assertEquals(9L, document.getLong("edit_version"))
            val restoredSegments = segments(document)
            assertEquals(current.segments, restoredSegments)
            assertEquals("Synthetic reviewed speaker", restoredSegments[0].speaker)
            assertNull(restoredSegments[1].speaker)
            assertTrue(f.localRoot.listFiles()!!.all { !it.readText(Charsets.ISO_8859_1).contains("Synthetic reviewed speaker") })
        }
    }

    @Test fun changedSourceCannotPersistSpeakerEditsOverTheRetainedDraft() {
        ReviewFixture(temporary.newFolder()).use { f ->
            val repository = f.repo()
            f.server.enqueue(f.json(f.catalogue()))
            repository.refresh()
            val retained = stored(f, draft().withSpeakerCorrection(0, "Synthetic retained speaker"))
            repository.saveDraft(retained)
            f.server.enqueue(f.json(f.catalogue().put("recordings", JSONArray().put(f.row(r = "3".repeat(64))))))
            repository.refresh()
            assertThrows(ReviewSourceUnavailable::class.java) {
                repository.saveDraft(retained.copy(document = stored(f, draft().withSpeakerCorrection(0, "Must not replace retained speaker")).document))
            }
            assertEquals(retained.document, f.local().drafts().single().document)
        }
    }

    @Test fun unknownSpeakerUsesExistingCorrectionWireShapeWithExactSourceRevisions() {
        ReviewFixture(temporary.newFolder()).use { f ->
            val edited = draft().withSpeakerCorrection(0, "")
            val request = UUID.randomUUID().toString()
            val payload = ReviewClient(f.authority).correctionBody(f.source,
                ReviewCorrectionChanges(segments = edited.segments.map { HostTranscriptSegment(it.startSeconds, it.endSeconds, it.text, it.speaker) }), request, true)
            assertEquals(f.source.revision, payload.getString("revision"))
            assertEquals(f.source.sourceRevision, payload.getString("source_revision"))
            assertEquals(request, payload.getString("request_id"))
            val rows = payload.getJSONObject("changes").getJSONArray("segments")
            assertFalse(rows.getJSONObject(0).has("speaker"))
            assertEquals("Speaker 1", rows.getJSONObject(1).getString("speaker"))
        }
    }

    private fun stored(f: ReviewFixture, draft: ReviewTranscriptDraft): ReviewDraft {
        val rows = JSONArray()
        draft.segments.forEach { rows.put(JSONObject().put("start", it.startSeconds).put("end", it.endSeconds)
            .put("text", it.text).put("speaker", it.speaker ?: JSONObject.NULL)) }
        val document = JSONObject().put("kind", "transcript").put("edit_version", draft.editVersion)
            .put("title", draft.title).put("summary", draft.summary).put("changed", true)
            .put("changed_fields", JSONArray().put("segments")).put("segments", rows)
        return ReviewDraft(draft.id, f.source, ReviewOperation.CORRECTION, document.toString(), f.now)
    }
}
