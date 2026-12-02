package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.InputModeManager
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsFocused
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.assertIsNotSelected
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performKeyInput
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToKey
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.semantics.SemanticsActions
import com.lukesteuber.beeholder.ui.debug.SyntheticBeeholderController
import android.view.KeyEvent
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test

@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class, androidx.compose.ui.test.ExperimentalTestApi::class)
class BeeholderInteractionTest {
    @get:Rule val compose = createComposeRule()

    @Test fun mutedConnectExperimentRequiresDeviceDetailsAndItsOwnExplicitAction() {
        val fixture=SyntheticBeeholderController()
        compose.setContent {BeeholderApp(fixture)}
        compose.onNodeWithTag("connect-muted-experiment").assertDoesNotExist()
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("connect-muted-experiment").assertDoesNotExist()
        compose.onNodeWithTag("toggle-device-details").performScrollTo().performClick()
        compose.onNodeWithTag("connect-muted-experiment").performScrollTo().assertIsEnabled()
        compose.runOnIdle {assertTrue(fixture.actions.isEmpty())}
        compose.onNodeWithTag("connect-muted-experiment").performClick()
        compose.runOnIdle {assertEquals(listOf(BeeholderAction.ConnectMutedInitializationExperiment),fixture.actions)}
    }

    @Test fun mutedConnectExperimentCannotBeStartedFromAnActiveConnection() {
        val fixtureState=MutableStateFlow(BeeholderUiState(loading=false,connection=ConnectionStatus(link=LinkState.CONNECTED,canConnect=false,canDisconnect=true)))
        val actions=mutableListOf<BeeholderAction>()
        val controller=object:BeeholderController {
            override val state=fixtureState
            override fun dispatch(action:BeeholderAction) {actions+=action}
        }
        compose.setContent {BeeholderApp(controller)}
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("toggle-device-details").performScrollTo().performClick()
        compose.onNodeWithTag("connect-muted-experiment").performScrollTo().assertIsNotEnabled()
        compose.runOnIdle {assertTrue(actions.isEmpty())}
    }

    @Test fun failedMutedSetupKeepsFailureFactsReadableAndRecordDisabled() {
        val data=org.json.JSONObject().put("service_running",true).put("link_generation",7)
            .put("running",false).put("connected",false).put("capture","unknown")
            .put("muted_initialization_experiment",true).put("muted_init_phase","failed")
            .put("muted_init_failure_phase","pre_mute").put("muted_init_failure_reason","malformed_ack")
            .put("muted_init_failure_payload_length",1).put("record_state_write_requests",0).put("muted_init_audio_notifications",0)
        val diagnostics=CollectorDiagnosticProjection.project(true,io.github.pablocollantes.releasethebee.rtb.RtbLink.State.FAILED,"unknown",7,data)
        val actions=mutableListOf<BeeholderAction>()
        val controller=object:BeeholderController {
            override val state=MutableStateFlow(BeeholderUiState(loading=false,settings=SettingsStatus(diagnostics=diagnostics)))
            override fun dispatch(action:BeeholderAction) {actions+=action}
        }
        compose.setContent {BeeholderApp(controller)}
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("record-control").assertIsNotEnabled()
        compose.onNodeWithTag("toggle-diagnostics").performScrollTo().performClick()
        compose.onNodeWithText("Unsupported mute reply shape").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("Failed reply payload length").performScrollTo().assertIsDisplayed()
        compose.runOnIdle {assertTrue(actions.isEmpty())}
    }

    @Test fun unknownHardwareKeepsUnsafeActionsDisabled() {
        val controller = object : BeeholderController {
            override val state = MutableStateFlow(BeeholderUiState(loading = false))
            override fun dispatch(action: BeeholderAction) = Unit
        }
        compose.setContent { BeeholderApp(controller) }
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("record-control").assertIsNotEnabled()
        compose.onNodeWithTag("mute-control").assertIsNotEnabled()
        compose.onNodeWithText("Microphone unconfirmed").assertIsDisplayed()
    }

    @Test fun captureRequestDoesNotInventHardwareAcknowledgement() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("record-control").performClick()
        compose.onNodeWithText("Record requested · waiting for confirmation").assertIsDisplayed()
        compose.onNodeWithTag("hardware-status").assertIsDisplayed()
        compose.runOnIdle {
            assertEquals(HardwareState.UNKNOWN, fixture.state.value.capture.hardware)
            assertEquals(BeeholderAction.Record, fixture.actions.last())
        }
    }

    @Test fun savedAudioPlaysBeforeTranscriptionAndSeekHasButtonAlternatives() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        // The default phone viewport must expose latest Play without a preliminary scroll.
        compose.onNodeWithTag("play-demo-garden").assertIsDisplayed().assertIsEnabled().performClick()
        compose.onNodeWithTag("open-demo-garden").performScrollTo().performClick()
        compose.onNodeWithTag("seek-forward").performScrollTo().performClick()
        compose.runOnIdle {
            assertTrue(fixture.actions.any { it is BeeholderAction.Play && it.recordingId == "demo-garden" })
            assertEquals(BeeholderAction.Seek("demo-garden", 34_000), fixture.actions.last())
            assertEquals(TextState.WAITING, fixture.state.value.recordings.first().transcript.state)
        }
    }

    @Test fun credentialTypingCannotDispatchCaptureCommands() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("receiver-url").performScrollTo().performTextInput("record-muted.example")
        compose.onNodeWithTag("collector-credential").performScrollTo().performTextInput("rcdm")
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.Retention(RetentionAction.Load)), fixture.actions) }
    }

    @Test fun durableReceiptUpdatePreservesTheExistingActionFocus() {
        val fixture = SyntheticBeeholderController()
        setKeyboardContent(fixture)
        compose.onNodeWithTag("play-demo-garden").performScrollTo()
        focusAction("play-demo-garden")
        compose.runOnIdle { fixture.receiveForTest("demo-garden") }
        compose.onNodeWithTag("play-demo-garden").assertIsFocused()
    }

    @Test fun returningFromDetailRestoresTheRecordingOpener() {
        val fixture = SyntheticBeeholderController()
        setKeyboardContent(fixture)
        compose.onNodeWithTag("recordings-list").performScrollToKey("demo-seeds")
        compose.onNodeWithTag("open-demo-seeds").performScrollTo()
        activateWithKeyboard("open-demo-seeds")
        activateWithKeyboard("back-recordings")
        compose.onNodeWithTag("open-demo-seeds").assertIsDisplayed().assertIsFocused()
    }

    @Test fun largeTextKeepsDirectControlsAndSettingsReachable() {
        val fixture = SyntheticBeeholderController("interrupted")
        compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
                BeeholderApp(fixture, Modifier.width(320.dp))
            }
        }
        compose.onNodeWithTag("nav-bee").assertHeightIsAtLeast(48.dp).performClick()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        listOf("record-control", "mute-control", "connect-control", "disconnect-control").forEach {
            compose.onNodeWithTag(it).performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        }
        compose.onNodeWithTag("toggle-diagnostics").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("receiver-url").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("import-read-access").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("toggle-diagnostics").assertDoesNotExist()
        compose.onNodeWithTag("back-bee").assertIsDisplayed().performClick()
        compose.onNodeWithTag("bee-screen").assertIsDisplayed()
    }

    @Test fun deletePhoneCopyRequiresExplicitReviewAndConfirmation() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("recordings-list").performScrollToKey("demo-seeds")
        compose.onNodeWithTag("open-demo-seeds").performScrollTo().performClick()
        compose.onNodeWithTag("recording-detail").performScrollToKey("retention")
        compose.onNodeWithTag("delete-recording").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(fixture.actions.none { it is BeeholderAction.DeleteLocalRecording }) }
        compose.onNodeWithText("Keep recording").performClick()
        compose.runOnIdle { assertEquals(2, fixture.state.value.recordings.size) }
        compose.onNodeWithTag("delete-recording").performClick()
        compose.onNodeWithTag("confirm-delete").performClick()
        compose.runOnIdle { assertEquals(1, fixture.state.value.recordings.size) }
    }

    @Test fun recordingsAreTheDefaultAndDoNotContainHardwareControls() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("nav-recordings").assertIsSelected()
        compose.onNodeWithTag("nav-bee").assertIsNotSelected()
        compose.onNodeWithTag("recordings-list").assertIsDisplayed()
        listOf("record-control", "mute-control", "connect-control", "disconnect-control", "retry-delivery", "toggle-diagnostics").forEach {
            compose.onNodeWithTag(it).assertDoesNotExist()
        }
        compose.onNodeWithTag("play-demo-garden").assertIsDisplayed()
        compose.runOnIdle { assertTrue(fixture.actions.isEmpty()) }
    }

    @Test fun sectionNavigationAndDeviceDetailsLeaveCaptureAndPlaybackUntouched() {
        val fixture = SyntheticBeeholderController()
        fixture.dispatch(BeeholderAction.Play("demo-garden"))
        val initial = fixture.state.value
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-bee").performClick()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        compose.onNodeWithTag("nav-recordings").assertIsNotSelected()
        compose.onNodeWithTag("toggle-device-details").performScrollTo().performClick()
        compose.onNodeWithTag("toggle-diagnostics").performScrollTo().performClick()
        compose.onNodeWithTag("nav-recordings").performClick()
        compose.onNodeWithTag("nav-recordings").assertIsSelected()
        compose.onNodeWithTag("recordings-list").assertIsDisplayed()
        compose.runOnIdle {
            assertEquals(listOf(BeeholderAction.Play("demo-garden")), fixture.actions)
            assertEquals(initial.capture, fixture.state.value.capture)
            assertEquals(initial.connection, fixture.state.value.connection)
            assertEquals(initial.player, fixture.state.value.player)
        }
    }

    @Test fun beeSectionDispatchesOnlyTheExplicitlyChosenHardwareActions() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("connect-control").performScrollTo().performClick()
        compose.onNodeWithTag("disconnect-control").performScrollTo().performClick()
        compose.onNodeWithTag("record-control").performScrollTo().performClick()
        compose.onNodeWithTag("mute-control").performScrollTo().performClick()
        compose.onNodeWithTag("retry-delivery").performScrollTo().performClick()
        compose.runOnIdle {
            assertEquals(listOf(BeeholderAction.Connect, BeeholderAction.Disconnect, BeeholderAction.Record,
                BeeholderAction.Mute, BeeholderAction.RetryDelivery), fixture.actions)
            assertEquals(HardwareState.UNKNOWN, fixture.state.value.capture.hardware)
        }
    }

    @Test fun androidBackReturnsFromSettingsToBeeThenToRecordingsWithoutCaptureActions() {
        val fixture = SyntheticBeeholderController()
        var hostView:android.view.View?=null
        compose.setContent {hostView=androidx.compose.ui.platform.LocalView.current;BeeholderApp(fixture)}
        fun windowState():String {
            var result="window unavailable"
            compose.runOnIdle {hostView?.let {view ->result="focus=${view.hasWindowFocus()}, ime=${view.rootWindowInsets?.isVisible(android.view.WindowInsets.Type.ime())}"}}
            return result
        }
        fun backTo(tag:String) {
            try {compose.waitUntil(timeoutMillis=5_000) {
                var focused=false
                compose.runOnIdle {focused=hostView?.hasWindowFocus()==true}
                focused
            }} catch(error:Throwable) {throw AssertionError("Android Back fixture has no focused window: ${windowState()}",error)}
            val before=windowState()
            InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
            try {compose.waitUntil(timeoutMillis=5_000) {
                runCatching {compose.onNodeWithTag(tag).assertIsDisplayed()}.isSuccess
            }} catch(error:Throwable) {
                val screens=listOf("bee-screen","back-bee","recordings-list").associateWith {screen ->
                    runCatching {compose.onNodeWithTag(screen).assertIsDisplayed()}.isSuccess
                }
                throw AssertionError("Android Back destination $tag missing; before $before; after ${windowState()}; screens=$screens",error)
            }
        }
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("back-bee").assertIsDisplayed()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        backTo("bee-screen")
        compose.onNodeWithTag("bee-screen").assertIsDisplayed()
        compose.onNodeWithTag("back-bee").assertDoesNotExist()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        backTo("recordings-list")
        compose.onNodeWithTag("recordings-list").assertIsDisplayed()
        compose.onNodeWithTag("nav-recordings").assertIsSelected()
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.Retention(RetentionAction.Load)), fixture.actions) }
    }

    @Test fun switchingFromDetailThroughBeeRestoresTheRecordingOpener() {
        val fixture = SyntheticBeeholderController()
        setKeyboardContent(fixture)
        compose.onNodeWithTag("recordings-list").performScrollToKey("demo-seeds")
        compose.onNodeWithTag("open-demo-seeds").performScrollTo()
        activateWithKeyboard("open-demo-seeds")
        activateWithKeyboard("nav-bee")
        activateWithKeyboard("nav-recordings")
        compose.onNodeWithTag("open-demo-seeds").assertIsDisplayed().assertIsFocused()
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.OpenRecording("demo-seeds")), fixture.actions) }
    }

    @Test fun settingsBackReturnsToTheSameRecordingRatherThanTheLibrary() {
        val fixture = SyntheticBeeholderController()
        compose.setContent { BeeholderApp(fixture) }
        compose.onNodeWithTag("open-demo-garden").performScrollTo().performClick()
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("back-recording").assertIsDisplayed().performClick()
        compose.onNodeWithTag("recording-detail").assertIsDisplayed()
        compose.onNodeWithTag("back-recordings").performClick()
        compose.onNodeWithTag("open-demo-garden").assertIsDisplayed()
        compose.runOnIdle {
            assertEquals(listOf(BeeholderAction.OpenRecording("demo-garden"), BeeholderAction.Retention(RetentionAction.Load)), fixture.actions)
        }
    }

    private fun setKeyboardContent(controller: BeeholderController) {
        lateinit var inputMode: InputModeManager
        compose.setContent {
            inputMode = LocalInputModeManager.current
            BeeholderApp(controller)
        }
        compose.runOnIdle {
            assertTrue("The fixture must enter real keyboard input mode", inputMode.requestInputMode(InputMode.Keyboard))
            assertEquals(InputMode.Keyboard, inputMode.inputMode)
        }
    }

    private fun focusAction(tag: String) {
        compose.onNodeWithTag(tag).performSemanticsAction(SemanticsActions.RequestFocus) { request ->
            assertTrue("Keyboard focus request for $tag must succeed", request())
        }
        compose.onNodeWithTag(tag).assertIsFocused()
    }

    private fun activateWithKeyboard(tag: String) {
        focusAction(tag)
        compose.onNodeWithTag(tag).performKeyInput { keyDown(Key.Enter); keyUp(Key.Enter) }
    }
}
