package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class AudioDetailInteractionTest {
    @get:Rule val compose=createComposeRule()
    @Test fun compactDateHeadingKeepsSourceIdentityWithoutRepeatingTheGeneratedTitle() {
        val fixture=Fixture();show(fixture)
        compose.onNodeWithTag("detail-recording-date").assertTextEquals(DATE).assert(SemanticsMatcher.keyIsDefined(SemanticsProperties.Heading))
        compose.onAllNodesWithText(DATE).assertCountEquals(1)
        compose.onNodeWithText(TITLE).assertDoesNotExist()
        compose.onNodeWithTag("detail-source-id").assertTextEquals("Source ID · $ID")
        compose.runOnIdle {assertEquals(BeeholderAction.OpenRecording(ID),fixture.actions.single())}
    }
    @Test fun unknownOnlyTimingStaysVisibleWithoutClaimingKnownGapsAndSeekKeepsItsExactBounds() {
        val fixture=Fixture();show(fixture);player()
        compose.onNodeWithText("Playable · timing incomplete").assertExists()
        compose.onNodeWithText("Playable with gaps").assertDoesNotExist()
        compose.onNodeWithText("! $UNKNOWN_AUDIO_TIMING_WARNING").assertExists()
        compose.onNodeWithTag("playback-position").assertTextEquals("0:03.7 / 0:03.7")
        compose.onNodeWithTag("seek-slider").performScrollTo().assertContentDescriptionEquals("Playback position for $TITLE")
            .assert(SemanticsMatcher.expectValue(SemanticsProperties.StateDescription,"0:03.7 of 0:03.7"))
        compose.onNodeWithTag("resume-audio").assertDoesNotExist()
        compose.onNodeWithTag("seek-back").performScrollTo().performClick()
        compose.runOnIdle {assertEquals(BeeholderAction.Seek(ID,0),fixture.actions.last())}
        compose.onNodeWithTag("seek-forward").performScrollTo().performClick()
        compose.runOnIdle {assertEquals(BeeholderAction.Seek(ID,3712),fixture.actions.last());assertTrue(fixture.actions.none {it is BeeholderAction.Play})}
    }
    @Test fun anInteriorResumeRemainsExplicitAndPreservesItsMillisecondPosition() {
        val fixture=Fixture().apply {state.value=state.value.copy(recordings=state.value.recordings.map {it.copy(resumePositionMs=1200)},player=PlayerStatus(ID,PlayerState.PAUSED,1200,3712))}
        show(fixture);player()
        compose.onNodeWithTag("resume-audio").performScrollTo().assertTextEquals("Resume at 0:01.2").performClick()
        compose.runOnIdle {assertEquals(BeeholderAction.Play(ID,1200),fixture.actions.last())}
    }
    @Test fun largeTextKeepsTheWarningClockAndPlayerActionsReachable() {
        val fixture=Fixture()
        compose.setContent {CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density,2f)) {BeeholderApp(fixture,Modifier.width(320.dp))}}
        open();player()
        compose.onNodeWithText("! $UNKNOWN_AUDIO_TIMING_WARNING").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("playback-position").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("detail-play").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("seek-back").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
    }
    @Test fun emptyPhoneListAcknowledgesPossibleOlderUploadsWithoutFetchingOrEnrolling() {
        val fixture=Fixture().apply {state.value=state.value.copy(recordings=emptyList(),player=PlayerStatus())}
        compose.setContent {BeeholderApp(fixture)}
        compose.onNodeWithTag("recordings-list").performScrollToKey("empty")
        compose.onNodeWithText("No recordings loaded on this phone").assertExists()
        compose.onNodeWithText("No phone recording is confirmed in this list yet.").assertExists()
        compose.onNodeWithText("Older uploads may already be on your Mac.",substring=true).assertExists()
        compose.onNodeWithText("No saved recording is confirmed yet.").assertDoesNotExist()
        compose.runOnIdle {assertTrue(fixture.actions.isEmpty())}
    }
    private fun show(fixture:Fixture) {compose.setContent {BeeholderApp(fixture)};open()}
    private fun open() {compose.onNodeWithTag("recordings-list").performScrollToKey(ID);compose.onNodeWithTag("open-$ID").performScrollTo().performClick()}
    private fun player() {compose.onNodeWithTag("recording-detail").performScrollToKey("player")}
    private class Fixture:BeeholderController {
        val actions=mutableListOf<BeeholderAction>()
        override val state=MutableStateFlow(BeeholderUiState(loading=false,synthetic=true,
            recordings=listOf(RecordingItem(ID,TITLE,DATE,durationMs=3712,audio=AudioState.TIMING_INCOMPLETE,
                audioDetail="Synthetic retained source",warnings=listOf(UNKNOWN_AUDIO_TIMING_WARNING),resumePositionMs=3712,canPlay=true,canBookmark=true)),
            player=PlayerStatus(ID,PlayerState.ENDED,3712,3712)))
        override fun dispatch(action:BeeholderAction) {actions+=action}
    }
    private companion object {
        const val ID="00000000-0000-0000-0000-00000003453a"
        const val DATE="Nov 5, 2026 · 9:54 PM · synthetic"
        const val TITLE="$DATE · 03453a"
    }
}
