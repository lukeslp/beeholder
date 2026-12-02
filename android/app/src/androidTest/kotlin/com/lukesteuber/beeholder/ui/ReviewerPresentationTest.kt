package com.lukesteuber.beeholder.ui

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

/** Reviewer-only text presentation: intentionally no corresponding recording or audio-library row. */
class ReviewerPresentationTest {
    @get:Rule val compose = createComposeRule()

    @Test fun reviewerOnlySourceAcknowledgesOnlyAfterItsTextIsVisibleAndNeverUsesAudioFallback() {
        val fixture = Fixture()
        openPrepared(fixture)
        compose.onNodeWithTag("review-source-gate").assertExists()
        compose.runOnIdle { assertEquals(listOf(ReviewAction.PresentWatchSource(ID)), fixture.reviewActions()); fixture.publish(presentation()) }
        compose.waitUntil { fixture.acknowledgements().size == 1 }
        compose.onNodeWithTag("presented-review-segment-1").assertIsDisplayed()
        compose.onNodeWithText("Recording unavailable").assertDoesNotExist()
        compose.runOnIdle {
            assertTrue(fixture.state.value.recordings.isEmpty())
            assertEquals(ReviewAction.AcknowledgeWatchPresentation(ID, RECEIPT), fixture.acknowledgements().single())
            fixture.update { it.copy(operation = ReviewOperation("synthetic-operation", ReviewOperationState.COMPLETE, "Synthetic presentation reported")) }
        }
        compose.waitForIdle()
        compose.runOnIdle {
            assertEquals(1, fixture.acknowledgements().size)
            assertTrue(fixture.actions.none { it is BeeholderAction.Play || it is BeeholderAction.OpenRecording })
        }
    }

    @Test fun aMissingTargetSegmentCannotAcknowledgeAndPagingRetainsLoadedText() {
        val fixture = Fixture()
        openPrepared(fixture)
        compose.runOnIdle { fixture.publish(presentation().copy(segments = presentation().segments.take(1), canLoadMore = true)) }
        compose.onNodeWithTag("review-source-screen").performScrollToKey("review-source-paging")
        compose.onNodeWithTag("more-presented-review-transcript").performScrollTo().performClick()
        compose.runOnIdle {
            assertTrue(fixture.acknowledgements().isEmpty())
            assertEquals(ReviewAction.LoadMoreSourceTranscript(ID), fixture.reviewActions().last())
            fixture.publish(presentation())
        }
        compose.waitUntil { fixture.acknowledgements().size == 1 }
        compose.onNodeWithTag("presented-review-segment-1").assertIsDisplayed()
        compose.onNodeWithTag("review-source-screen").performScrollToKey("review-source-segment-0")
        compose.onNodeWithTag("presented-review-segment-0").assertTextEquals("Synthetic first current segment.")
    }

    @Test fun knownRevocationHidesPreviouslyVisibleSourceAndCannotEmitAnotherReceipt() {
        val fixture = Fixture()
        openPrepared(fixture)
        compose.runOnIdle { fixture.publish(presentation()) }
        compose.waitUntil { fixture.acknowledgements().size == 1 }
        compose.runOnIdle { fixture.update { it.copy(access = AccessState.REVOKED, accessDetail = "Synthetic known revocation") } }
        compose.onNodeWithTag("review-source-gate").assertExists()
        compose.onNodeWithText("Synthetic target current segment.").assertDoesNotExist()
        compose.onNodeWithTag("review-source-screen").assertDoesNotExist()
        compose.runOnIdle { assertEquals(1, fixture.acknowledgements().size) }
    }

    @Test fun deletionAndAuthorityReplacementCannotExposeAStalePublishedDto() {
        val fixture = Fixture()
        openPrepared(fixture)
        compose.runOnIdle { fixture.update { it.copy(recordings = emptyList(), presentedSource = presentation()) } }
        compose.onNodeWithTag("review-source-gate").assertExists()
        compose.onNodeWithText("Synthetic target current segment.").assertDoesNotExist()
        compose.runOnIdle { fixture.update { it.copy(recordings = listOf(recording()), authorityKey = "synthetic-replacement", presentedSource = presentation()) } }
        compose.onNodeWithTag("review-source-gate").assertExists()
        compose.onNodeWithText("Synthetic target current segment.").assertDoesNotExist()
        compose.runOnIdle { assertTrue(fixture.acknowledgements().isEmpty()) }
    }

    private fun openPrepared(fixture: Fixture) {
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-advanced").performClick()
        compose.onNodeWithTag("review-workspace").performScrollToKey("destinations")
        compose.onNodeWithTag("review-tab-watch").performScrollTo().performClick()
        compose.onNodeWithTag("review-workspace").performScrollToKey("watch-prepared")
        compose.onNodeWithTag("present-watch-source").performScrollTo().performClick()
    }
    private class Fixture : BeeholderController {
        val actions = mutableListOf<BeeholderAction>()
        override val state = MutableStateFlow(BeeholderUiState(loading = false, synthetic = true,
            review = ReviewUiState(access = AccessState.READY, authorityKey = "synthetic-original", capabilities = setOf(ReviewCapability.WATCH), recordings = listOf(recording()), selectedId = ID,
                watch = ReviewWatchState(preparedRecordingId = ID, preparedPositionMs = 8000))))
        override fun dispatch(action: BeeholderAction) { actions += action }
        fun update(change: (ReviewUiState) -> ReviewUiState) { state.value = state.value.copy(review = change(state.value.review)) }
        fun publish(value: ReviewSourcePresentation) { update { it.copy(presentedSource = value) } }
        fun reviewActions() = actions.filterIsInstance<BeeholderAction.Review>().map { it.action }
        fun acknowledgements() = reviewActions().filterIsInstance<ReviewAction.AcknowledgeWatchPresentation>()
    }
    private companion object {
        const val ID = "synthetic-reviewer-only"
        const val RECEIPT = "synthetic-open-receipt"
        fun source() = ReviewSource(ID, "a".repeat(64), "b".repeat(64))
        fun recording() = ReviewRecording(source(), "Synthetic current reviewer source", "Synthetic date", 12.0)
        fun presentation() = ReviewSourcePresentation(source(), "Synthetic current reviewer source", "Synthetic current summary", listOf(
            ReviewSegment(0.0, 7.0, "Synthetic first current segment."),
            ReviewSegment(8.0, 12.0, "Synthetic target current segment.")), positionMs = 8000, receiptId = RECEIPT)
    }
}
