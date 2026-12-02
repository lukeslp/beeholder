package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.MutableStateFlow
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class RetentionInteractionTest {
    @get:Rule val compose=createComposeRule()
    @Test fun settingsLoadAndPolicySaveCannotRequestCleanupAndStartWithNoChosenLifetime() {
        val fixture=Fixture();compose.setContent {BeeholderApp(fixture)}
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("retention-keep").performScrollTo().assertIsSelected()
        compose.onNodeWithTag("retention-age").assertIsNotSelected()
        compose.onNodeWithTag("retention-hours").assertDoesNotExist()
        compose.onNodeWithTag("review-retention-rule").performScrollTo().performClick()
        compose.runOnIdle {assertEquals(listOf(RetentionAction.Load,RetentionAction.ReviewPolicy()),fixture.actions)}
        compose.onNodeWithTag("confirm-retention-policy").performClick()
        compose.runOnIdle {
            assertEquals(RetentionAction.SavePolicy("synthetic-policy"),fixture.actions.last())
            assertTrue(fixture.actions.none {it is RetentionAction.ConfirmCleanup || it==RetentionAction.PreviewCleanup})
        }
    }
    @Test fun ageEntryAndCleanupEachRequireTheirOwnReview() {
        lateinit var editorFocus:androidx.compose.ui.focus.FocusManager
        val fixture=Fixture();compose.setContent {editorFocus=LocalFocusManager.current;BeeholderApp(fixture)}
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("retention-age").performScrollTo().performClick()
        compose.onNodeWithTag("review-retention-rule").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("retention-hours").performScrollTo().performTextInput("36")
        compose.onNodeWithTag("retention-hours").assertTextContains("36")
        // Finish input before scrolling; a previous test's IME must not consume review.
        compose.runOnIdle {editorFocus.clearFocus(force=true)}
        compose.onNodeWithTag("review-retention-rule").performScrollTo().assertIsEnabled().assertIsDisplayed().performClick()
        compose.runOnIdle {
            assertEquals(RetentionAction.ReviewPolicy(36),fixture.actions.last())
            assertTrue(fixture.actions.none {it is RetentionAction.SavePolicy || it is RetentionAction.ConfirmCleanup})
            assertEquals("Synthetic reviewed age: 36 hours",fixture.state.value.retention.policyPreview!!.label)
        }
        compose.onNodeWithTag("confirm-retention-policy").assertIsEnabled().assertIsDisplayed().performClick()
        compose.runOnIdle {assertEquals(RetentionAction.SavePolicy("synthetic-policy"),fixture.actions.last())}
        compose.onNodeWithTag("preview-retention-cleanup").performScrollTo().performClick()
        compose.onNodeWithTag("retention-cleanup-count").assertTextEquals("1 eligible phone copy · 123 bytes of source audio")
        compose.runOnIdle {assertTrue(fixture.actions.none {it is RetentionAction.ConfirmCleanup})}
        saveSyntheticPreview()
        compose.onNodeWithTag("confirm-retention-cleanup").performClick()
        compose.runOnIdle {assertEquals(RetentionAction.ConfirmCleanup("synthetic-cleanup"),fixture.actions.last())}
    }
    @Test fun largeTextKeepsPolicyAndCleanupReviewReachableWithoutChoosingAnAge() {
        val fixture=Fixture();compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density,2f)) {BeeholderApp(fixture,Modifier.width(320.dp))}
        }
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("retention-keep").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("review-retention-rule").performScrollTo().assertIsDisplayed().performClick()
        compose.onNodeWithTag("confirm-retention-policy").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("cancel-retention-review").performClick()
        compose.onNodeWithTag("preview-retention-cleanup").performScrollTo().assertIsDisplayed().performClick()
        compose.onNodeWithTag("confirm-retention-cleanup").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("cancel-retention-review").performClick()
        compose.runOnIdle {assertTrue(fixture.actions.none {it is RetentionAction.ConfirmCleanup || it is RetentionAction.SavePolicy})}
    }
    private fun saveSyntheticPreview() {
        if(android.os.Build.HARDWARE !in setOf("ranchu","goldfish"))return
        compose.waitForIdle()
        val context=androidx.test.core.app.ApplicationProvider.getApplicationContext<android.content.Context>()
        val folder=java.io.File(context.cacheDir,"synthetic-review-visuals").apply {mkdirs()}
        val bitmap=requireNotNull(androidx.test.platform.app.InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot())
        try {java.io.File(folder,"retention-review.png").outputStream().use {check(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it))}}
        finally {bitmap.recycle()}
    }
    private class Fixture:BeeholderController {
        val actions=mutableListOf<RetentionAction>()
        override val state=MutableStateFlow(BeeholderUiState(loading=false,synthetic=true))
        override fun dispatch(action:BeeholderAction) {
            if(action !is BeeholderAction.Retention)return
            actions+=action.action
            val current=state.value.retention
            val changed=when(val request=action.action) {
                RetentionAction.Load -> current.copy(loaded=true,policyLabel="Keep until I delete",canReviewPolicy=true,canPreviewCleanup=true)
                is RetentionAction.ReviewPolicy -> current.copy(policyPreview=RetentionPolicyPreview("synthetic-policy",if(request.keepHours==null)"Keep until I delete" else "Synthetic reviewed age: ${request.keepHours} hours"))
                is RetentionAction.SavePolicy -> current.copy(policyPreview=null,notice="Synthetic rule saved; no actual storage operation")
                RetentionAction.PreviewCleanup -> current.copy(cleanupPreview=RetentionCleanupPreview("synthetic-cleanup","Synthetic rule",listOf(RetentionCopy("synthetic-phone-copy","Synthetic date",123,"Synthetic receipt date")),123,true))
                is RetentionAction.ConfirmCleanup -> current.copy(cleanupPreview=null,notice="Synthetic confirmation only; no actual audio was removed")
                RetentionAction.CancelPreview -> current.copy(policyPreview=null,cleanupPreview=null)
            }
            state.value=state.value.copy(retention=changed)
        }
    }
}
