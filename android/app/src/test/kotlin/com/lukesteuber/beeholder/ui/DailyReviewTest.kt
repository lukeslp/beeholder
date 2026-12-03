package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class DailyReviewTest {
    private val source = ReviewSource("selected", "revision", "audio-revision")
    private val item = RecordingItem("host-selected", "Selected", "Today", durationMs = 20_000,
        hostSource = true, hostOrigin = "https://selected.invalid", transcriptSource = source, canPlay = true)
    @Test fun readerAndReviewerMustMatchOriginAndBothRevisions() {
        val state = ReviewUiState(access = AccessState.READY, origin = item.hostOrigin,
            capabilities = setOf(ReviewCapability.CORRECTIONS), recordings = listOf(ReviewRecording(source, "Selected", "Today")))
        assertNotNull(item.reviewSource(state))
        assertNull(item.reviewSource(state.copy(origin = "https://other.invalid")))
        assertNull(item.copy(transcriptSource = source.copy(revision = "new")).reviewSource(state))
        assertNull(item.copy(transcriptSource = source.copy(sourceRevision = "other-audio")).reviewSource(state))
        assertNull(item.reviewSource(state.copy(access = AccessState.REVOKED)))
        assertNull(item.reviewSource(state.copy(capabilities = emptySet())))
    }
    @Test fun audioNeedsIndependentReadyCopyAndBoundedPosition() {
        assertTrue(item.canPlaySegment(source, item.hostOrigin, 8_125))
        assertFalse(item.copy(canPlay = false).canPlaySegment(source, item.hostOrigin, 8_125))
        assertFalse(item.canPlaySegment(source.copy(revision = "old"), item.hostOrigin, 8_125))
        assertFalse(item.canPlaySegment(source, "https://other.invalid", 8_125))
        assertFalse(item.canPlaySegment(source, item.hostOrigin, 20_000))
        assertFalse(item.canPlaySegment(source, item.hostOrigin, -1))
    }
    @Test fun fractionalStartIsRetainedAndMalformedTimesCannotJump() {
        assertEquals(8_125L, segmentPositionMs(ReviewSegment(8.125, 12.0, "Synthetic")))
        for (segment in listOf(ReviewSegment(Double.NaN, 1.0, ""), ReviewSegment(-1.0, 1.0, ""), ReviewSegment(2.0, 1.0, ""), ReviewSegment(0.0, Double.POSITIVE_INFINITY, ""))) assertNull(segmentPositionMs(segment))
    }
}
