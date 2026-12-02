package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.InputModeManager
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.lukesteuber.beeholder.collector.ButtonConfiguration
import io.github.pablocollantes.releasethebee.service.Recorder
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class, ExperimentalTestApi::class)
class ButtonActionsInteractionTest {
    @get:Rule val compose = createComposeRule()

    @Test fun configurationRequiresExplicitSaveAndNeverDispatchesCapture() {
        val fixture = Fixture(); show(fixture); settings()
        select("double-press-summary"); select("hold-nothing"); select("short-note-limit-60")
        compose.runOnIdle { assertTrue(fixture.actions.none { it is BeeholderAction.SaveButtonActions }) }
        compose.onNodeWithTag("save-button-actions").performScrollTo().performClick()
        compose.runOnIdle {
            assertEquals(listOf(BeeholderAction.Retention(RetentionAction.Load),
                BeeholderAction.SaveButtonActions(ButtonConfiguration(Recorder.Action.SUMMARY, Recorder.Action.NOTHING, 60))), fixture.actions)
        }
        compose.onNodeWithTag("save-button-actions").assertIsNotEnabled()
    }

    @Test fun uncertainPersistenceOffersExplicitRetryEvenWithoutChangingAssignments() {
        val fixture=Fixture()
        fixture.state.value=fixture.state.value.copy(settings=fixture.state.value.settings.copy(buttonActionsNeedSave=true))
        show(fixture);settings()
        compose.onNodeWithTag("button-actions-save-uncertain").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("save-button-actions").performScrollTo().assertIsEnabled().performClick()
        compose.runOnIdle {assertEquals(ButtonConfiguration(),(fixture.actions.last() as BeeholderAction.SaveButtonActions).configuration)}
    }

    @Test fun statusRefreshDoesNotResetUnsavedAssignments() {
        val fixture = Fixture(); show(fixture); settings(); select("double-press-nothing"); select("short-note-limit-60")
        compose.runOnIdle { fixture.state.value = fixture.state.value.copy(notice = "Synthetic delivery status changed",
            settings = fixture.state.value.settings.copy(receiverDetail = "Synthetic connected receiver")) }
        compose.onNodeWithTag("double-press-nothing").performScrollTo().assertIsSelected()
        compose.onNodeWithTag("short-note-limit-60").performScrollTo().assertIsSelected()
        compose.onNodeWithTag("save-button-actions").performScrollTo().assertIsEnabled()
        compose.runOnIdle { assertTrue(fixture.actions.none { it is BeeholderAction.SaveButtonActions }) }
    }

    @Test fun lockedConfigurationRemainsReadableButCannotBeChangedOrSaved() {
        val fixture = Fixture(false); show(fixture); settings()
        compose.onNodeWithTag("double-press-nothing").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("hold-command").performScrollTo().assertIsSelected().assertIsNotEnabled()
        compose.onNodeWithTag("save-button-actions").performScrollTo().assertIsNotEnabled()
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.Retention(RetentionAction.Load)), fixture.actions) }
    }

    @Test fun largeTextKeepsChoicesAndSaveReachableWithNamedRadioState() {
        val fixture = Fixture()
        compose.setContent { CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
            BeeholderApp(fixture, Modifier.width(320.dp))
        } }
        settings()
        listOf("double-press-summary", "double-press-command", "double-press-nothing", "hold-summary", "hold-command", "hold-nothing",
            "short-note-limit-15", "short-note-limit-120", "save-button-actions").forEach { tag ->
            compose.onNodeWithTag(tag).performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        }
        compose.onNodeWithTag("hold-nothing").assertContentDescriptionEquals("Press and hold: No app action")
        compose.onNodeWithTag("double-press-command").performScrollTo().assertIsSelected()
        saveSyntheticPreview("button-actions-large-text")
    }

    @Test fun keyboardCanSelectAndSaveWithoutTimedGesture() {
        val fixture = Fixture(); lateinit var mode: InputModeManager
        compose.setContent { mode = LocalInputModeManager.current; BeeholderApp(fixture) }
        compose.runOnIdle { assertTrue(mode.requestInputMode(InputMode.Keyboard)) }
        settings(); keyboard("double-press-nothing"); keyboard("save-button-actions")
        compose.runOnIdle { assertEquals(Recorder.Action.NOTHING, fixture.state.value.settings.buttonActions.doublePress) }
    }

    @Test fun shortNoteHasExplicitStartAndFinishButtonsWithNoNavigationSideEffect() {
        val fixture = Fixture(); show(fixture)
        compose.onNodeWithTag("nav-bee").performClick()
        compose.runOnIdle { assertTrue(fixture.actions.isEmpty()) }
        compose.onNodeWithTag("start-short-note").performScrollTo().assertIsEnabled().performClick()
        compose.onNodeWithTag("finish-short-note").performScrollTo().assertIsEnabled().performClick()
        compose.runOnIdle { assertEquals(listOf(BeeholderAction.ToggleShortNote, BeeholderAction.ToggleShortNote), fixture.actions) }
    }

    private fun show(fixture: Fixture) { compose.setContent { BeeholderApp(fixture) } }
    private fun settings() { compose.onNodeWithTag("open-settings").assertIsDisplayed().performClick() }
    private fun select(tag: String) { compose.onNodeWithTag(tag).performScrollTo().performClick() }
    private fun keyboard(tag: String) {
        compose.onNodeWithTag(tag).performScrollTo().performSemanticsAction(SemanticsActions.RequestFocus) { assertTrue(it()) }
        compose.onNodeWithTag(tag).performKeyInput { pressKey(Key.DirectionCenter) }
    }
    private fun saveSyntheticPreview(name: String) {
        if (android.os.Build.HARDWARE !in setOf("ranchu", "goldfish")) return
        compose.waitForIdle()
        val context = androidx.test.core.app.ApplicationProvider.getApplicationContext<android.content.Context>()
        val output = java.io.File(context.cacheDir, "synthetic-review-visuals").apply { mkdirs() }
        val bitmap = requireNotNull(androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot())
        try { java.io.File(output, "$name.png").outputStream().use { check(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG, 100, it)) } }
        finally { bitmap.recycle() }
    }
    private class Fixture(configurable: Boolean = true): BeeholderController {
        override val state = MutableStateFlow(BeeholderUiState(loading = false, synthetic = true,
            connection = ConnectionStatus(link = LinkState.DISCONNECTED),
            capture = CaptureStatus(canStartShortNote = true),
            settings = SettingsStatus(buttonActions = ButtonConfiguration(), canConfigureButtonActions = configurable)))
        val actions = mutableListOf<BeeholderAction>()
        override fun dispatch(action: BeeholderAction) {
            actions += action
            when (action) {
                is BeeholderAction.SaveButtonActions -> state.value = state.value.copy(settings = state.value.settings.copy(buttonActions = action.configuration))
                BeeholderAction.ToggleShortNote -> state.value = state.value.copy(capture = state.value.capture.copy(
                    canStartShortNote = state.value.capture.canFinishShortNote, canFinishShortNote = !state.value.capture.canFinishShortNote))
                else -> Unit
            }
        }
    }
}
