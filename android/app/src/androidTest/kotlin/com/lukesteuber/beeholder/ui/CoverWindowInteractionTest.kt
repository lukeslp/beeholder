package com.lukesteuber.beeholder.ui

import android.os.Build
import android.view.KeyEvent
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.ime
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.input.InputModeManager
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.material3.Text
import org.junit.Assert.assertEquals
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.ui.debug.SyntheticBeeholderController
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import kotlinx.coroutines.flow.MutableStateFlow

/** Full production UI, synthetic controller only, on the explicitly selected owned fixture emulator. */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class, androidx.compose.ui.test.ExperimentalTestApi::class)
class CoverWindowInteractionTest {
    @get:Rule val compose = createComposeRule()

    @Before fun requireOwnedEmulator() {
        check(Build.HARDWARE in setOf("ranchu", "goldfish"))
        val ui = InstrumentationRegistry.getInstrumentation().uiAutomation
        val name = ui.executeShellCommand("getprop ro.boot.qemu.avd_name").use {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().readText().trim()
        }
        check(name in setOf("Beeholder_Cover_20261105", "Beeholder_Review_API36"))
    }

    @Test fun directControlsFitAfterScrollNormalText() = directControls(1f)
    @Test fun directControlsFitAfterScrollLargeText() = directControls(2f)
    @Test fun directControlsRemainReachableWithLargeStatusNotice() = directControls(2f, notice = true)

    @Test fun beeControlsAndExpandedDetailsSurviveHeaderResizeWithoutHardwareActions() {
        val fixture = SyntheticBeeholderController()
        val initial = fixture.state.value
        var height by mutableStateOf(320.dp)
        compose.setContent { Box(Modifier.fillMaxSize()) { BeeholderApp(fixture, Modifier.height(height)) } }
        compose.onNodeWithTag("nav-bee").performScrollTo().performClick()
        fullyVisible("toggle-device-details")
        compose.onNodeWithTag("toggle-device-details").performClick()
        fullyVisible("toggle-diagnostics")
        compose.onNodeWithTag("toggle-diagnostics").performClick()
        for (next in listOf(720.dp, 320.dp)) {
            compose.runOnIdle { height = next }
            fullyVisible("toggle-device-details")
            compose.onNodeWithTag("toggle-device-details").assertTextContains("Hide device details")
            fullyVisible("toggle-diagnostics")
            compose.onNodeWithTag("toggle-diagnostics").assertTextContains("Hide diagnostics")
            listOf("record-control", "mute-control", "connect-control", "disconnect-control", "retry-delivery", "open-settings", "nav-bee").forEach(::fullyVisible)
            compose.onNodeWithTag("nav-bee").assertIsSelected()
        }
        compose.runOnIdle {
            assertTrue(fixture.actions.isEmpty())
            assertEquals(initial.capture, fixture.state.value.capture)
            assertEquals(initial.connection, fixture.state.value.connection)
            assertEquals(initial.player, fixture.state.value.player)
        }
    }

    @Test fun settingsDraftSurvivesCompactTallAndImeResize() {
        val fixture = SyntheticBeeholderController()
        var height by mutableStateOf(320.dp)
        var keyboardVisible = false
        compose.setContent {
            val visible = WindowInsets.ime.getBottom(LocalDensity.current) > 0
            SideEffect { keyboardVisible = visible }
            Box(Modifier.fillMaxSize()) { BeeholderApp(fixture, Modifier.height(height)) }
        }
        compose.onNodeWithTag("nav-bee").performScrollTo().performClick()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        compose.onNodeWithTag("open-settings").performScrollTo().performClick()
        compose.onNodeWithTag("receiver-url").performScrollTo().performClick().performTextReplacement("https://synthetic.example.invalid/draft")
        compose.waitUntil(5000) { keyboardVisible }
        compose.runOnIdle { height = 720.dp }
        compose.onNodeWithTag("receiver-url").performScrollTo().assertTextContains("https://synthetic.example.invalid/draft")
        InstrumentationRegistry.getInstrumentation().sendKeyDownUpSync(KeyEvent.KEYCODE_BACK)
        compose.waitUntil(5000) { !keyboardVisible }
        compose.runOnIdle { height = 320.dp }
        compose.onNodeWithTag("receiver-url").performScrollTo().assertTextContains("https://synthetic.example.invalid/draft")
        fullyVisible("back-bee")
        compose.onNodeWithTag("back-bee").performClick()
        compose.onNodeWithTag("bee-screen").assertIsDisplayed()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        fullyVisible("record-control")
        compose.runOnIdle { assertTrue(fixture.actions.none { it is BeeholderAction.ConfigureReceiver }) }
    }

    @Test fun reviewDestinationSurvivesCompactTallResize() {
        val fixture = SyntheticBeeholderController("review")
        var height by mutableStateOf(320.dp)
        compose.setContent { Box(Modifier.fillMaxSize()) { BeeholderApp(fixture, Modifier.height(height)) } }
        compose.onNodeWithTag("open-advanced").performScrollTo().performClick()
        compose.onNodeWithTag("review-workspace").performScrollToKey("destinations")
        compose.onNodeWithTag("review-tab-history").performScrollTo().performClick()
        for (next in listOf(720.dp, 320.dp)) {
            compose.runOnIdle { height = next }
            compose.onNodeWithTag("review-workspace").performScrollToKey("destinations")
            compose.onNodeWithTag("review-tab-history").performScrollTo().assertIsSelected()
        }
    }

    @Test fun recordingReturnFocusIncludesHeaderAndLoadingRows() {
        val delegate = SyntheticBeeholderController()
        val fixture = object : BeeholderController {
            override val state = MutableStateFlow(delegate.state.value.copy(loading = true))
            override fun dispatch(action: BeeholderAction) = delegate.dispatch(action)
        }
        lateinit var inputMode: InputModeManager
        compose.setContent { inputMode = LocalInputModeManager.current; BeeholderApp(fixture, Modifier.height(320.dp)) }
        compose.runOnIdle { assertTrue(inputMode.requestInputMode(InputMode.Keyboard)) }
        for (loading in listOf(true, false)) {
            compose.runOnIdle { fixture.state.value = fixture.state.value.copy(loading = loading) }
            for (id in listOf("demo-garden", "demo-seeds")) {
                compose.onNodeWithTag("recordings-list").performScrollToKey(id)
                compose.onNodeWithTag("open-$id").performScrollTo()
                activateWithKeyboard("open-$id")
                compose.onNodeWithTag("recording-detail").performScrollToIndex(0)
                compose.onNodeWithTag("back-recordings").performScrollTo()
                activateWithKeyboard("back-recordings")
                compose.onNodeWithTag("open-$id").assertIsFocused().assertIsDisplayed()
            }
        }
    }

    @Test fun reviewHeaderCannotAcknowledgeSourceAndResizeDoesNotDuplicateReceipt() {
        val id = "synthetic-cover-source"
        val authority = "synthetic-cover-authority"
        val source = ReviewSource(id, "a".repeat(64), "b".repeat(64))
        val first = ReviewSegment(0.0, 7.0, "Synthetic first segment. ".repeat(80))
        val target = ReviewSegment(8.0, 12.0, "Synthetic target current segment.")
        val presentation = ReviewSourcePresentation(source, "Synthetic reviewer source", "Synthetic summary", listOf(first), positionMs = 8000, receiptId = "synthetic-cover-receipt", canLoadMore = true)
        var state by mutableStateOf(ReviewUiState(access = AccessState.READY, authorityKey = authority, capabilities = setOf(ReviewCapability.WATCH), recordings = listOf(ReviewRecording(source, "Synthetic reviewer source", "Synthetic date", 12.0)), presentedSource = presentation))
        var height by mutableStateOf(320.dp)
        var acknowledged by mutableStateOf(emptyList<String>())
        val actions = mutableListOf<ReviewAction>()
        compose.setContent {
            Box(Modifier.fillMaxSize()) {
                Box(Modifier.height(height)) {
                    BeeholderTheme {
                        ReviewSourceScreen(state, id, authority, acknowledged, { key, action -> acknowledged = acknowledged + key; actions += action }, {},
                            header = if (height < 600.dp) ({ Text("Synthetic common header. ".repeat(100), Modifier.testTag("synthetic-header")) }) else null)
                    }
                }
            }
        }
        compose.onNodeWithTag("synthetic-header").assertIsDisplayed()
        compose.runOnIdle { assertTrue(actions.isEmpty()); height = 720.dp }
        compose.runOnIdle { height = 320.dp; state = state.copy(presentedSource = presentation.copy(segments = listOf(first, target), canLoadMore = false)) }
        compose.waitUntil(5000) { actions.size == 1 }
        compose.onNodeWithTag("presented-review-segment-1").assertIsDisplayed()
        compose.runOnIdle { height = 720.dp }
        compose.runOnIdle { height = 320.dp }
        compose.waitForIdle()
        compose.runOnIdle { assertEquals(listOf(ReviewAction.AcknowledgeWatchPresentation(id, "synthetic-cover-receipt")), actions) }
        compose.runOnIdle { state = state.copy(authorityKey = "synthetic-replacement") }
        compose.onNodeWithTag("review-source-gate").assertExists()
        compose.onNodeWithTag("presented-review-segment-1").assertDoesNotExist()
        compose.runOnIdle { assertEquals(1, actions.size) }
    }

    private fun directControls(scale: Float, notice: Boolean = false) {
        val delegate = SyntheticBeeholderController()
        val fixture = object : BeeholderController {
            override val state = MutableStateFlow(delegate.state.value.copy(notice = if (notice) "Synthetic connection closure is unconfirmed. Capture remains disabled; preserve the queue and recover the collector before reconnecting." else null))
            override fun dispatch(action: BeeholderAction) {
                delegate.dispatch(action)
                state.value = delegate.state.value.copy(notice = state.value.notice ?: delegate.state.value.notice)
            }
        }
        compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, scale)) { BeeholderApp(fixture, Modifier.height(320.dp)) }
        }
        val initial = fixture.state.value
        compose.onNodeWithTag("recordings-list").performScrollToKey("demo-garden")
        fullyVisible("play-demo-garden")
        compose.onNodeWithTag("record-control").assertDoesNotExist()
        compose.onNodeWithTag("recordings-list").performScrollToIndex(0)
        fullyVisible("nav-bee")
        compose.onNodeWithTag("nav-bee").performClick()
        compose.onNodeWithTag("nav-bee").assertIsSelected()
        listOf("record-control", "mute-control", "connect-control", "disconnect-control", "retry-delivery", "toggle-device-details", "toggle-diagnostics").forEach(::fullyVisible)
        compose.onNodeWithTag("toggle-diagnostics").performClick()
        compose.onNodeWithTag("toggle-diagnostics").assertTextContains("Hide diagnostics")
        // Only presentation navigation/expansion; capture, playback and enrollment are never activated.
        fullyVisible("open-settings")
        compose.onNodeWithTag("open-settings").performClick()
        listOf("receiver-url", "import-read-access").forEach(::fullyVisible)
        compose.onNodeWithTag("toggle-diagnostics").assertDoesNotExist()
        fullyVisible("back-bee")
        compose.onNodeWithTag("back-bee").performClick()
        fullyVisible("nav-recordings")
        compose.onNodeWithTag("nav-recordings").performClick()
        compose.onNodeWithTag("recordings-list").performScrollToIndex(0)
        compose.onNodeWithTag("nav-recordings").assertIsSelected()
        fullyVisible("open-advanced")
        compose.onNodeWithTag("open-advanced").performClick()
        listOf("review-setup", "review-tab-review", "review-tab-history", "review-tab-context", "review-tab-watch").forEach { tag ->
            compose.onNodeWithTag("review-workspace").performScrollToKey(if (tag == "review-setup") "workspace-heading" else "destinations")
            fullyVisible(tag)
        }
        compose.runOnIdle {
            assertEquals(initial.capture, fixture.state.value.capture)
            assertEquals(initial.connection, fixture.state.value.connection)
            assertEquals(initial.player, fixture.state.value.player)
            assertTrue(delegate.actions.all { it == BeeholderAction.Retention(RetentionAction.Load) })
        }
    }

    private fun activateWithKeyboard(tag: String) {
        compose.onNodeWithTag(tag).performSemanticsAction(SemanticsActions.RequestFocus) { assertTrue(it()) }
        compose.onNodeWithTag(tag).performKeyInput { pressKey(Key.DirectionCenter) }
    }

    private fun fullyVisible(tag: String) {
        val action = compose.onNodeWithTag(tag)
        val initial = action.fetchSemanticsNode()
        if (initial.boundsInRoot.width < initial.layoutInfo.coordinates.size.width - 1f || initial.boundsInRoot.height < initial.layoutInfo.coordinates.size.height - 1f) action.performScrollTo()
        action.assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.waitForIdle()
        val node = action.fetchSemanticsNode()
        val visible = node.boundsInRoot
        val measured = node.layoutInfo.coordinates.size
        assertTrue("$tag clipped: $visible vs $measured", visible.width >= measured.width - 1f && visible.height >= measured.height - 1f)
    }
}
