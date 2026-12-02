package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class ReviewPresentationFenceTest {
    private val source = ReviewSource("synthetic", "a".repeat(64), "b".repeat(64))
    private val presentation = ReviewSourcePresentation(source, "Synthetic current source", receiptId = "synthetic-receipt")
    private val state = ReviewUiState(access = AccessState.READY, authorityKey = "epoch", capabilities = setOf(ReviewCapability.WATCH), recordings = listOf(ReviewRecording(source, "Synthetic source", "Synthetic date")), presentedSource = presentation)

    @Test fun currentSeparateReviewerPresentationIsPermittedWithoutAPhoneOrHostLibraryRow() {
        assertEquals(presentation, state.visiblePresentation("synthetic", "epoch"))
    }
    @Test fun authorityRemovalReplacementAndRevocationDenyCachedPresentation() {
        assertNull(state.copy(access = AccessState.UNCONFIGURED).visiblePresentation("synthetic", "epoch"))
        assertNull(state.copy(access = AccessState.REVOKED).visiblePresentation("synthetic", "epoch"))
        assertNull(state.copy(authorityKey = "replacement").visiblePresentation("synthetic", "epoch"))
        assertNull(state.copy(capabilities = emptySet()).visiblePresentation("synthetic", "epoch"))
    }
    @Test fun deletionAndEitherSourceIdentityChangeDenyAnOldDto() {
        assertNull(state.copy(recordings = emptyList()).visiblePresentation("synthetic", "epoch"))
        assertNull(state.copy(recordings = listOf(ReviewRecording(source.copy(revision = "c".repeat(64)), "Synthetic", "Synthetic"))).visiblePresentation("synthetic", "epoch"))
        assertNull(state.copy(recordings = listOf(ReviewRecording(source.copy(sourceRevision = "d".repeat(64)), "Synthetic", "Synthetic"))).visiblePresentation("synthetic", "epoch"))
        assertNull(state.visiblePresentation("different", "epoch"))
    }
}
