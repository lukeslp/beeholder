package com.lukesteuber.beeholder.ui

import android.content.Context
import android.os.Build
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.test.core.app.ApplicationProvider
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.ui.debug.SyntheticBeeholderController
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File
import kotlinx.coroutines.flow.MutableStateFlow

class DailyReviewInteractionTest {
    @get:Rule val compose = createComposeRule()
    private fun open() = compose.onNodeWithTag("open-host-demo-seeds").performScrollTo().performClick()
    @Test fun transcriptJumpIsExplicitAndDailyEditorReviewsSpeakerChanges() {
        val controller = SyntheticBeeholderController("daily-review")
        compose.setContent { BeeholderApp(controller) }
        open()
        compose.onNodeWithTag("recording-detail").performScrollToKey("transcript-segment-1")
        compose.onNodeWithText("Speaker unknown").assertExists()
        compose.runOnIdle { assertFalse(controller.actions.any { it is BeeholderAction.Play || it is BeeholderAction.PlayTranscriptSegment }) }
        compose.onNodeWithTag("play-transcript-1").performScrollTo().performClick()
        compose.runOnIdle {
            val action = controller.actions.last() as BeeholderAction.PlayTranscriptSegment
            assertEquals(8_000L, action.positionMs); assertEquals("host-demo-seeds", action.recordingId)
            assertEquals("a".repeat(64), action.source.revision)
        }
        compose.onNodeWithTag("recording-detail").performScrollToKey("transcript")
        compose.onNodeWithTag("daily-review-transcript").performScrollTo().performClick()
        compose.onNodeWithTag("review-workspace").performScrollToKey("transcript-editor")
        compose.onNodeWithTag("begin-transcript-edit").performScrollTo().performClick()
        compose.onNodeWithTag("review-segment-text").performScrollTo().performTextReplacement("Bring the corrected seed packets.")
        compose.onNodeWithTag("review-segment-speaker").performScrollTo().performTextReplacement("Speaker")
        compose.onNodeWithTag("review-segment-speaker").performTextInput(" ")
        compose.onNodeWithTag("review-segment-speaker").performTextInput("A")
        compose.onNodeWithTag("review-speaker-status").performScrollTo().assertTextEquals("Speaker: Speaker A")
        compose.onNodeWithTag("review-speaker-unknown").performScrollTo().performClick()
        compose.onNodeWithTag("review-speaker-status").performScrollTo().assertTextEquals("Speaker unknown")
        compose.onNodeWithTag("review-correction").performScrollTo().performClick()
        compose.onNodeWithText("Save a new corrected revision?").assertExists()
        compose.runOnIdle { assertFalse(controller.actions.any { it is BeeholderAction.Review && it.action is ReviewAction.SaveCorrection }) }
        compose.onNodeWithText("Cancel", useUnmergedTree = true).performClick()
    }

    @Test fun largeTextAndColorSimulationsKeepDailyActionsLabeled() {
        assumeTrue(Build.HARDWARE in setOf("ranchu", "goldfish"))
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        fun shell(cmd: String) = ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(cmd)).bufferedReader().use { it.readText().trim() }
        val enabled = shell("settings get secure accessibility_display_daltonizer_enabled")
        val mode = shell("settings get secure accessibility_display_daltonizer")
        fun setting(key: String, value: String) { shell(if(value=="null") "settings delete secure $key" else "settings put secure $key $value") }
        val controller = SyntheticBeeholderController("daily-review")
        try {
            compose.setContent { CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
                BeeholderApp(controller, Modifier.width(320.dp))
            } }
            compose.onNodeWithTag("recordings-list").performScrollToKey("host-demo-seeds");open()
            compose.onNodeWithTag("recording-detail").performScrollToKey("transcript-segment-1")
            compose.onNodeWithTag("play-transcript-1").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
            val output=File(ApplicationProvider.getApplicationContext<Context>().cacheDir,"synthetic-daily-review").apply {mkdirs()}
            for ((name,value) in listOf("normal" to null,"deuteranopia" to "12","protanopia" to "11","tritanopia" to "13","grayscale" to "0")) {
                if(value!=null) {setting("accessibility_display_daltonizer",value);setting("accessibility_display_daltonizer_enabled","1")}
                compose.waitForIdle()
                compose.onNodeWithTag("play-transcript-1").assertTextContains("Play segment 2", substring=true)
                val bitmap=requireNotNull(automation.takeScreenshot())
                try {File(output,"$name.png").outputStream().use {assertTrue(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it))}} finally {bitmap.recycle()}
            }
        } finally { setting("accessibility_display_daltonizer",mode);setting("accessibility_display_daltonizer_enabled",enabled) }
    }

    @Test fun segmentCorrectionOpensTheChosenPositionInsteadOfTheFirstSegment() {
        val controller = SyntheticBeeholderController("daily-review")
        compose.setContent { BeeholderApp(controller) }; open()
        compose.onNodeWithTag("recording-detail").performScrollToKey("transcript-segment-1")
        compose.onNodeWithTag("review-transcript-1").performScrollTo().performClick()
        compose.onNodeWithTag("review-workspace").performScrollToKey("transcript-editor")
        compose.onNodeWithTag("begin-transcript-edit").performScrollTo().performClick()
        compose.onNodeWithTag("review-segment-text").performScrollTo().assertTextContains("Meet by the gate.")
        compose.onNodeWithTag("review-play-segment").performScrollTo().performClick()
        compose.runOnIdle { assertEquals(8_000L, (controller.actions.last() as BeeholderAction.PlayTranscriptSegment).positionMs) }
    }

    @Test fun selectedTranscriptIsReachableAheadOfALargePhoneArchive() {
        val actions = mutableListOf<BeeholderAction>()
        val host = RecordingItem("host-selected", "Selected host", "Synthetic host date", hostSource=true)
        val fixture = object : BeeholderController {
            override val state = MutableStateFlow(BeeholderUiState(loading=false,synthetic=true,
                recordings=List(80) { RecordingItem("phone-$it", "Synthetic phone $it", "Synthetic date") } + host))
            override fun dispatch(action: BeeholderAction) { actions += action }
        }
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-daily-host-selected").assertIsDisplayed().performClick()
        compose.onNodeWithTag("detail-source-id").assertTextContains("selected",substring=true)
        compose.runOnIdle { assertEquals(BeeholderAction.OpenRecording("host-selected"),actions.last()) }
    }

    @Test fun restartingWithEnrolledAccessOffersAnExplicitCatalogRefresh() {
        val actions = mutableListOf<BeeholderAction>()
        val fixture = object : BeeholderController {
            override val state = MutableStateFlow(BeeholderUiState(loading=false,synthetic=true,
                settings=SettingsStatus(readAccess=AccessState.READY,canRefreshRead=true)))
            override fun dispatch(action: BeeholderAction) { actions += action }
        }
        compose.setContent { BeeholderApp(fixture) }
        compose.runOnIdle { assertTrue(actions.isEmpty()) }
        compose.onNodeWithTag("refresh-daily-transcripts").assertIsDisplayed().performClick()
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.RefreshReadAccess),actions) }
    }
}
