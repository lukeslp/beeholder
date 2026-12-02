package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.InputModeManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
class HostSourceInteractionTest {
    @get:Rule val compose = createComposeRule()

    @Test fun fileImportUsesOneExplicitUsbChoiceAndNeverPastesAReaderToken() {
        val fixture = HostFixture()
        val choices = mutableListOf<Boolean>()
        compose.setContent { BeeholderApp(fixture, onImportReadAccessFile = { choices += it }) }
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("read-credential").assertDoesNotExist()
        compose.onNodeWithTag("allow-usb-read-origin").performScrollTo().assertIsOff().performClick()
        compose.onNodeWithTag("import-read-access").performScrollTo().performClick()
        compose.onNodeWithTag("allow-usb-read-origin").assertIsOff()
        compose.onNodeWithTag("import-read-access").performClick()
        compose.onNodeWithTag("refresh-read").performScrollTo().performClick()
        compose.onNodeWithTag("remove-read").performScrollTo().performClick()
        compose.runOnIdle {
            assertEquals(listOf(true, false), choices)
            assertEquals(listOf(BeeholderAction.Retention(RetentionAction.Load), BeeholderAction.RefreshReadAccess, BeeholderAction.RevokeReadAccess), fixture.actions)
        }
    }

    @Test fun listDoesNotFetchTextAndHostDownloadRequiresItsOwnAction() {
        val fixture = HostFixture()
        compose.setContent { BeeholderApp(fixture) }
        compose.runOnIdle { assertTrue(fixture.actions.isEmpty()) }
        compose.onNodeWithText("Your Mac received all saved audio").assertDoesNotExist()
        compose.onNodeWithTag("download-host-synthetic").performScrollTo().performClick()
        compose.runOnIdle { assertEquals(BeeholderAction.DownloadHostAudio(HOST_ID), fixture.actions.single()) }
        compose.onNodeWithTag("open-host-synthetic").performScrollTo().performClick()
        compose.runOnIdle { assertEquals(BeeholderAction.OpenRecording(HOST_ID), fixture.actions.last()) }
        compose.onNodeWithTag("recording-detail").performScrollToKey("evidence")
        compose.onNodeWithText("Host source · no phone upload receipt").assertIsDisplayed()
        compose.onNodeWithText("Your Mac received all saved audio").assertDoesNotExist()
    }

    @Test fun downloadProgressKeepsTheExistingOpenActionFocused() {
        val fixture = HostFixture()
        lateinit var inputMode: InputModeManager
        compose.setContent { inputMode = LocalInputModeManager.current; BeeholderApp(fixture) }
        compose.runOnIdle { assertTrue(inputMode.requestInputMode(InputMode.Keyboard)) }
        compose.onNodeWithTag("open-host-synthetic").performScrollTo().performSemanticsAction(SemanticsActions.RequestFocus) { assertTrue(it()) }
        compose.onNodeWithTag("open-host-synthetic").assertIsFocused()
        compose.runOnIdle { fixture.update { it.copy(downloadProgress = "40% · synthetic", phoneSave = PhoneSaveState.SAVING, phoneDetail = "Synthetic download in progress", canDownload = false) } }
        compose.onNodeWithTag("open-host-synthetic").assertIsFocused()
        compose.onNodeWithTag("download-host-synthetic").assertIsNotEnabled()
        compose.onNodeWithTag("download-progress-host-synthetic").assertTextEquals("Download: 40% · synthetic")
        compose.runOnIdle { fixture.update { it.copy(downloadProgress = null, phoneSave = PhoneSaveState.SAVED, phoneDetail = "Synthetic downloaded copy retained", audio = AudioState.OFFLINE, canPlay = true) } }
        compose.onNodeWithTag("open-host-synthetic").assertIsFocused()
        compose.onNodeWithText("Downloaded host copy on this phone").assertExists()
    }

    @Test fun removalReviewsOnlyTheDownloadedCopyAndLeavesHostActionsDistinct() {
        val fixture = HostFixture().apply { update { it.copy(phoneSave = PhoneSaveState.SAVED, phoneDetail = "Synthetic downloaded copy retained", audio = AudioState.OFFLINE, canPlay = true, canDeleteLocal = true) } }
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-host-synthetic").performScrollTo().performClick()
        compose.onNodeWithTag("recording-detail").performScrollToKey("retention")
        compose.onNodeWithTag("pin-recording").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("delete-recording").performScrollTo().performClick()
        compose.onNodeWithText("Remove downloaded copy?").assertIsDisplayed()
        compose.onNodeWithText("The source on your Mac and independently captured phone recordings are unchanged.", substring = true).assertIsDisplayed()
        compose.runOnIdle { assertTrue(fixture.actions.none { it is BeeholderAction.DeleteLocalRecording }) }
        compose.onNodeWithTag("confirm-delete").performClick()
        compose.runOnIdle { assertEquals(BeeholderAction.DeleteLocalRecording(HOST_ID), fixture.actions.last()) }
    }

    @Test fun transcriptPagingIsExplicitAndPreservesAlreadyLoadedText() {
        val fixture = HostFixture().apply { update { it.copy(transcript = TextStatus(TextState.READY, "First synthetic page", "First transcript page."), canLoadMoreTranscript = true) } }
        compose.setContent { BeeholderApp(fixture) }
        compose.runOnIdle { assertTrue(fixture.actions.isEmpty()) }
        compose.onNodeWithTag("open-host-synthetic").performScrollTo().performClick()
        compose.onNodeWithTag("recording-detail").performScrollToKey("transcript")
        compose.onNodeWithTag("load-more-transcript").performScrollTo().performClick()
        compose.runOnIdle {
            assertEquals(BeeholderAction.LoadMoreTranscript(HOST_ID), fixture.actions.last())
            fixture.update { it.copy(transcript = it.transcript.copy(text = "First transcript page.\nSecond transcript page."), canLoadMoreTranscript = false) }
        }
        compose.onNodeWithText("First transcript page.\nSecond transcript page.").assertExists()
        compose.onNodeWithTag("load-more-transcript").assertDoesNotExist()
    }

    @Test fun largeTextKeepsHostDownloadAndTypedImportReachable() {
        val fixture = HostFixture()
        compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
                BeeholderApp(fixture, Modifier.width(320.dp), onImportReadAccessFile = {})
            }
        }
        // At large font sizes the device card can fill the viewport before this lazy row exists.
        compose.onNodeWithTag("recordings-list").performScrollToKey(HOST_ID)
        compose.onNodeWithTag("download-host-synthetic").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("allow-usb-read-origin").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("import-read-access").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("refresh-read").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
    }

    private class HostFixture : BeeholderController {
        val actions = mutableListOf<BeeholderAction>()
        override val state = MutableStateFlow(BeeholderUiState(
            recordings = listOf(RecordingItem(HOST_ID, "Synthetic host recording", "Synthetic date", durationMs = 54_000,
                receipt = ReceiptState.COMPLETE, audio = AudioState.HOST_ONLY, audioDetail = "Synthetic host-only source",
                phoneDetail = "No completed synthetic download", hostSource = true, canDownload = true)),
            settings = SettingsStatus(readAccess = AccessState.READY, readAccessDetail = "Synthetic reader; no real credentials", canEnrollRead = true, canRefreshRead = true),
            loading = false, synthetic = true,
        ))
        override fun dispatch(action: BeeholderAction) { actions += action }
        fun update(change: (RecordingItem) -> RecordingItem) { state.value = state.value.copy(recordings = state.value.recordings.map(change)) }
    }

    private companion object { const val HOST_ID = "host-synthetic" }
}
