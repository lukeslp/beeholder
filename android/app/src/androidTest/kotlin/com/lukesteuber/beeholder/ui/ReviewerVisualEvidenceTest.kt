package com.lukesteuber.beeholder.ui

import android.content.Context
import android.os.Build
import android.os.ParcelFileDescriptor
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.core.app.ApplicationProvider
import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.ui.debug.SyntheticBeeholderController
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test
import java.io.File

/** Render evidence only; fixture state never resolves collector, owner, network or model services.
 * Temporary display simulation belongs only to an explicitly selected Android emulator. */
class ReviewerVisualEvidenceTest {
    @get:Rule val compose=createComposeRule()
    private val automation get()=InstrumentationRegistry.getInstrumentation().uiAutomation
    private fun shell(command:String)=ParcelFileDescriptor.AutoCloseInputStream(automation.executeShellCommand(command)).bufferedReader().use {it.readText().trim()}
    private fun setting(key:String,value:String) {shell(if(value=="null")"settings delete secure $key" else "settings put secure $key $value")}
    private fun save(name:String) {
        compose.waitForIdle()
        val context=ApplicationProvider.getApplicationContext<Context>()
        val output=File(context.cacheDir,"synthetic-review-visuals").apply {mkdirs()}
        val bitmap=requireNotNull(automation.takeScreenshot())
        try {File(output,"$name.png").outputStream().use {check(bitmap.compress(android.graphics.Bitmap.CompressFormat.PNG,100,it))}}
        finally {bitmap.recycle()}
    }
    private fun scroll(key:String)=compose.onNodeWithTag("review-workspace").performScrollToKey(key)
    private fun tab(name:String) {scroll("destinations");compose.onNodeWithTag("review-tab-$name").performScrollTo().performClick()}
    @Test fun syntheticReviewSurfacesRetainExplicitTextDuringDisplaySimulation() {
        assumeTrue("Visual display simulation is emulator-only",Build.HARDWARE in setOf("ranchu","goldfish"))
        val controller=SyntheticBeeholderController("review")
        val originalEnabled=shell("settings get secure accessibility_display_daltonizer_enabled")
        val originalMode=shell("settings get secure accessibility_display_daltonizer")
        try {
            compose.setContent {BeeholderApp(controller,
                onImportContextFile={controller.dispatch(BeeholderAction.Review(ReviewAction.ImportContextFile(it,"synthetic://context")))},
                onImportWatchFile={controller.dispatch(BeeholderAction.Review(ReviewAction.ImportWatchFile(it,"synthetic://watch")))})}
            compose.onNodeWithTag("open-advanced").performClick()
            scroll("choice-demo-seeds");compose.onNodeWithTag("select-review-demo-seeds").performScrollTo().performClick()
            scroll("transcript-editor");compose.onNodeWithTag("begin-transcript-edit").performScrollTo().performClick()
            compose.onNodeWithTag("review-segment-text").performScrollTo().assertIsDisplayed();save("corrections")
            tab("history");scroll("history-heading");compose.onNodeWithTag("load-review-history").performScrollTo().performClick();save("history")
            tab("context");scroll("context-import");compose.onNodeWithTag("import-context-file").performScrollTo().performClick();save("context")
            tab("watch");scroll("watch-import");compose.onNodeWithTag("import-watch-file").performScrollTo().performClick()
            scroll("watch-preview");compose.onNodeWithTag("watch-exact-bounds").performScrollTo().assertTextContains("8.0–12.0 seconds",substring=true)
            save("watch")
            for((name,mode) in listOf("deuteranopia" to "12","protanopia" to "11","tritanopia" to "13","grayscale" to "0")) {
                setting("accessibility_display_daltonizer",mode);setting("accessibility_display_daltonizer_enabled","1")
                assertEquals(mode,shell("settings get secure accessibility_display_daltonizer"))
                android.os.SystemClock.sleep(200)
                compose.onNodeWithTag("watch-exact-bounds").assertTextContains("8.0–12.0 seconds",substring=true)
                save("watch-$name")
            }
        } finally {
            setting("accessibility_display_daltonizer",originalMode)
            setting("accessibility_display_daltonizer_enabled",originalEnabled)
        }
    }
}
