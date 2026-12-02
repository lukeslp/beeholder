package com.lukesteuber.beeholder.ui

import androidx.compose.foundation.layout.width
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.Modifier
import androidx.compose.ui.input.InputMode
import androidx.compose.ui.focus.FocusManager
import androidx.compose.ui.input.InputModeManager
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.LocalInputModeManager
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import com.lukesteuber.beeholder.ui.debug.SyntheticBeeholderController
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test
import java.util.UUID

/** Synthetic actions only: no production controller, content resolver, device, credential or service. */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
class ReviewerInteractionTest {
    @get:Rule val compose = createComposeRule()
    private lateinit var editorFocus: FocusManager

    @Test fun reviewerImportHasItsOwnDefaultOffUsbChoiceAndRemovalReview() {
        val controller = fixture()
        val flags = mutableListOf<Boolean>()
        compose.setContent { BeeholderApp(controller, onImportReviewAccessFile = { flags += it }) }
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("review-credential").assertDoesNotExist()
        compose.onNodeWithTag("allow-usb-review-origin").performScrollTo().assertIsOff().performClick()
        compose.onNodeWithTag("import-review-access").performScrollTo().performClick()
        compose.onNodeWithTag("allow-usb-review-origin").assertIsOff()
        compose.onNodeWithTag("import-review-access").performClick()
        compose.onNodeWithTag("remove-review-access").performScrollTo().performClick()
        compose.runOnIdle { assertEquals(listOf(true, false), flags); assertTrue(reviewActions(controller).isEmpty()) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        compose.runOnIdle {
            assertEquals(listOf(ReviewAction.RemoveAccess), reviewActions(controller))
            assertTrue(controller.actions.none { it == BeeholderAction.RevokeReadAccess || it is BeeholderAction.ConfigureReceiver })
        }
    }

    @Test fun choosingAndLoadingTasksNeverFetchesAllTranscripts() {
        val controller = fixture()
        show(controller)
        compose.runOnIdle { assertTrue(controller.actions.isEmpty()) }
        chooseRecording()
        scroll("task-heading")
        compose.onNodeWithTag("load-review-tasks").performScrollTo().performClick()
        scroll("task-synthetic-task")
        compose.onNodeWithTag("task-text-synthetic-task").assertTextContains("Bring seed packets")
        compose.runOnIdle {
            assertEquals(listOf(ReviewAction.SelectRecording(ID), ReviewAction.LoadTasks(ID)), reviewActions(controller))
            assertNull(controller.state.value.review.draft)
        }
    }

    @Test fun segmentDraftKeepsExactTimesAcrossLateReadsTabsAndRecordingSelection() {
        val controller = fixture()
        show(controller); chooseRecording(); beginEdit()
        compose.onNodeWithTag("review-segment-text").performScrollTo().performTextReplacement("Keep my edited seed text.")
        compose.runOnIdle { controller.updateReviewForTest { state -> state.copy(recordings = state.recordings.map { it.copy(title = "Late refreshed title") }) } }
        compose.onNodeWithTag("review-segment-text").assertTextContains("Keep my edited seed text.")
        tab("history"); tab("review")
        scroll("transcript-editor")
        compose.onNodeWithTag("review-segment-text").performScrollTo().assertTextContains("Keep my edited seed text.")
        scroll("recording-choice")
        compose.onNodeWithTag("choose-review-recording").performScrollTo().performClick()
        scroll("choice-demo-garden")
        compose.onNodeWithTag("select-review-demo-garden").performScrollTo().performClick()
        scroll("transcript-editor")
        compose.onNodeWithTag("return-review-draft").performScrollTo().performClick()
        scroll("transcript-editor")
        compose.onNodeWithTag("review-segment-text").performScrollTo().assertTextContains("Keep my edited seed text.")
        compose.runOnIdle {
            val segment = controller.state.value.review.draft!!.segments.first()
            assertEquals(0.0, segment.startSeconds, 0.0); assertEquals(7.0, segment.endSeconds, 0.0)
            assertEquals("speaker-1", segment.speaker)
            assertTrue(reviewActions(controller).none { it is ReviewAction.SaveCorrection })
        }
    }

    @Test fun correctionIsWrittenOnlyAfterReviewAndUsesTheExactDraftVersion() {
        val controller = fixture()
        show(controller); chooseRecording(); beginEdit()
        compose.onNodeWithTag("review-segment-text").performScrollTo().performTextReplacement("Reviewed correction.")
        val draft = controller.state.value.review.draft!!
        compose.onNodeWithTag("review-correction").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.SaveCorrection }) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        compose.runOnIdle {
            val save = reviewActions(controller).filterIsInstance<ReviewAction.SaveCorrection>().single()
            assertEquals(draft.id, save.draftId); assertEquals(draft.editVersion, save.editVersion)
            assertEquals(draft.source, save.mutation.source); assertTrue(save.mutation.reviewed)
            UUID.fromString(save.mutation.requestId)
            assertNull(controller.state.value.review.draft)
            assertTrue(controller.actions.none { it is BeeholderAction.Play })
        }
    }

    @Test fun aDraftChangeAfterReviewDisablesThatSaveAndConflictReloadIsDeliberate() {
        val controller = fixture()
        show(controller); chooseRecording(); beginEdit()
        compose.onNodeWithTag("review-segment-text").performScrollTo().performTextReplacement("First draft.")
        compose.onNodeWithTag("review-correction").performScrollTo().performClick()
        compose.runOnIdle { controller.updateReviewForTest { it.copy(draft = it.draft!!.copy(editVersion = it.draft.editVersion + 1, title = "Late changed draft")) } }
        compose.onNodeWithTag("confirm-reviewed-action").assertIsNotEnabled()
        compose.onNodeWithTag("cancel-reviewed-action").performClick()
        compose.runOnIdle { controller.updateReviewForTest { it.copy(canMutate = false, draft = it.draft!!.copy(conflict = "Synthetic source conflict; draft retained")) } }
        compose.onNodeWithTag("review-correction").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("reload-review-draft").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.ReloadDraft || it is ReviewAction.SaveCorrection }) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).last() is ReviewAction.ReloadDraft); assertNull(controller.state.value.review.draft!!.conflict) }
    }

    @Test fun historyPayloadLoadsOnOpenAndCopyOnlyStagesTheCurrentEditor() {
        val controller = fixture()
        show(controller); chooseRecording(); tab("history")
        scroll("history-heading")
        compose.onNodeWithTag("load-review-history").performScrollTo().performClick()
        compose.runOnIdle { assertNull(controller.state.value.review.historyDetail) }
        scroll("version-synthetic-history")
        compose.onNodeWithTag("open-history-synthetic-history").performScrollTo().performClick()
        scroll("history-copy")
        compose.onNodeWithTag("copy-history-transcript").performScrollTo().performClick()
        tab("review"); scroll("transcript-editor")
        compose.onNodeWithTag("review-segment-text").performScrollTo().assertTextContains("Historical synthetic seed text.")
        compose.runOnIdle {
            val draft = controller.state.value.review.draft!!
            assertEquals("synthetic-history", draft.fromHistory)
            assertEquals(controller.state.value.review.recordings.first().source, draft.source)
            assertTrue(reviewActions(controller).none { it is ReviewAction.SaveCorrection })
        }
    }

    @Test fun taskDraftSurvivesTabsAndAChangedSourceRequiresExplicitResetBeforeReview() {
        val controller = fixture()
        show(controller); chooseRecording(); scroll("task-heading")
        compose.onNodeWithTag("load-review-tasks").performScrollTo().performClick()
        scroll("task-synthetic-task")
        compose.onNodeWithTag("task-text-synthetic-task").performScrollTo().performTextReplacement("Keep this task draft.")
        tab("history"); tab("review"); scroll("task-synthetic-task")
        compose.onNodeWithTag("task-text-synthetic-task").performScrollTo().assertTextContains("Keep this task draft.")
        // Drop the whole workspace as well as the virtualized row, then return to the same authority.
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("open-advanced").performClick()
        scroll("task-synthetic-task")
        compose.onNodeWithTag("task-text-synthetic-task").performScrollTo().assertTextContains("Keep this task draft.")
        compose.runOnIdle { controller.updateReviewForTest { state -> state.copy(recordings = state.recordings.map { if (it.source.recordingId == ID) it.copy(source = it.source.copy(revision = "9".repeat(64))) else it }) } }
        compose.onNodeWithTag("review-task-synthetic-task").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("reload-task-synthetic-task").performScrollTo().performClick()
        val reset = compose.runOnIdle {
            assertEquals(ReviewAction.ResetTaskDraft(ID, "synthetic-task"), reviewActions(controller).last())
            val state = controller.state.value.review
            state.taskDrafts.single { it.taskId == "synthetic-task" }.also {
                assertEquals(state.recordings.single { row -> row.source.recordingId == ID }.source, it.source)
                assertEquals(state.tasks.single().taskRevision, it.taskRevision)
                assertEquals("Bring seed packets", it.text); assertNull(it.conflict); assertTrue(it.persisted)
            }
        }
        compose.onNodeWithTag("task-text-synthetic-task").performScrollTo().assertTextContains("Bring seed packets").performTextReplacement("Deliberately reset task.")
        val reviewed = compose.runOnIdle {
            assertEquals(ReviewAction.EditTaskText(reset.source, "synthetic-task", reset.taskRevision, "Deliberately reset task."), reviewActions(controller).last())
            controller.state.value.review.taskDrafts.single { it.id == reset.id }.also {
                assertEquals(reset.source, it.source); assertTrue(it.editVersion > reset.editVersion)
                assertEquals("Deliberately reset task.", it.text); assertTrue(it.persisted); assertNull(it.storageError)
            }
        }
        // Finish text input before scrolling to the review button. A retained IME from
        // an earlier test must not consume this click or move the tall lazy row.
        compose.runOnIdle { editorFocus.clearFocus(force = true) }
        compose.waitForIdle()
        compose.onNodeWithTag("review-task-synthetic-task").performScrollTo().assertIsDisplayed().assertIsEnabled().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.SaveTask }) }
        compose.onNodeWithTag("confirm-reviewed-action").assertIsDisplayed().assertIsEnabled().performClick()
        compose.runOnIdle {
            val save = reviewActions(controller).filterIsInstance<ReviewAction.SaveTask>().single()
            assertEquals("9".repeat(64), save.mutation.source.revision)
            assertEquals("Deliberately reset task.", save.text); assertFalse(save.approved)
            assertEquals(reviewed.id, save.draftId); assertEquals(reviewed.editVersion, save.editVersion)
        }
    }

    @Test fun rangeEditorRejectsNonFiniteBoundsAndSavingAssertionsRequiresReview() {
        val controller = fixture()
        show(controller); chooseRecording(); tab("context"); scroll("context-heading")
        compose.onNodeWithTag("load-review-context").performScrollTo().performClick()
        scroll("episode-editor")
        compose.onNodeWithTag("edit-range-synthetic-range").performScrollTo().performClick()
        compose.onNodeWithTag("range-start").performScrollTo().performTextReplacement("NaN")
        compose.onNodeWithTag("confirm-reviewed-action").assertIsNotEnabled()
        compose.onNodeWithTag("range-start").performScrollTo().performTextReplacement("2.5")
        compose.onNodeWithTag("range-end").performScrollTo().performTextReplacement("11.5")
        compose.onNodeWithTag("range-label").performScrollTo().performTextReplacement("Reviewed assertion")
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        compose.onNodeWithTag("review-episodes").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.SaveEpisodes }) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        compose.runOnIdle {
            val save = reviewActions(controller).filterIsInstance<ReviewAction.SaveEpisodes>().single()
            assertTrue(save.mutation.reviewed)
            val episode = controller.state.value.review.episodes!!.episodes.single()
            assertEquals(2.5, episode.startSeconds, 0.0); assertEquals(11.5, episode.endSeconds, 0.0)
            assertEquals("Reviewed assertion", episode.label)
        }
    }

    @Test fun selectedObservationsRequireExactPreviewAndEvidenceSendsNoInference() {
        val controller = fixture()
        show(controller); chooseRecording(); tab("context")
        scroll("context-heading")
        compose.onNodeWithTag("load-review-context").performScrollTo().performClick()
        scroll("context-import")
        compose.onNodeWithTag("import-context-file").performScrollTo().performClick()
        compose.onNodeWithTag("context-observation-0").performScrollTo().assertIsOff()
        compose.onNodeWithTag("context-observation-1").performScrollTo().assertIsOff()
        compose.onNodeWithTag("preview-context-import").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("context-observation-0").performScrollTo().performClick()
        compose.onNodeWithTag("preview-context-import").performScrollTo().performClick()
        compose.onAllNodesWithText("measured_at: unknown").onFirst().assertExists()
        compose.onNodeWithTag("review-context-import").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.SaveContextImport }) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        scroll("evidence-builder")
        compose.onNodeWithTag("evidence-question").performScrollTo().performTextReplacement("What evidence is supplied?")
        compose.onNodeWithTag("evidence-question").assertTextContains("What evidence is supplied?")
        // Commit editing before tapping the checkbox; IME movement must not consume selection.
        compose.runOnIdle {editorFocus.clearFocus(force=true)}
        compose.onNodeWithTag("evidence-range-synthetic-range").performScrollTo().assertIsDisplayed().assertIsOff().performClick()
        compose.onNodeWithTag("evidence-range-synthetic-range").assertIsOn()
        compose.onNodeWithTag("build-evidence-preview").performScrollTo().performClick()
        scroll("exact-evidence")
        compose.onNodeWithTag("evidence-no-inference").performScrollTo().assertIsDisplayed()
        compose.runOnIdle {
            val preview = reviewActions(controller).filterIsInstance<ReviewAction.PreviewEvidence>().single()
            assertEquals(listOf("synthetic-range"), preview.episodeIds); assertTrue(preview.contextIds.isEmpty()); assertFalse(preview.includeLabels)
            assertEquals(setOf(0), (reviewActions(controller).filterIsInstance<ReviewAction.SelectObservation>().filter { it.selected }.map { it.index }).toSet())
        }
    }

    @Test fun watchPreviewRequiresExplicitConfirmAndPreparationNeverAutoplays() {
        val controller = fixture()
        show(controller); chooseRecording(); tab("watch")
        scroll("watch-import")
        compose.onNodeWithTag("import-watch-file").performScrollTo().performClick()
        scroll("watch-preview")
        compose.onNodeWithTag("watch-exact-bounds").assertTextContains("8.0–12.0 seconds", substring = true)
        compose.runOnIdle { controller.updateReviewForTest { it.copy(watch = it.watch.copy(preview = it.watch.preview!!.copy(canConfirm = false), error = "Synthetic grant expired or revoked")) } }
        compose.onNodeWithTag("review-watch-open").performScrollTo().assertIsNotEnabled()
        compose.onNodeWithTag("review-watch-bookmark").performScrollTo().assertIsNotEnabled()
        compose.runOnIdle { controller.updateReviewForTest { it.copy(watch = it.watch.copy(preview = it.watch.preview!!.copy(canConfirm = true), error = null)) } }
        compose.onNodeWithTag("review-watch-open").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).none { it is ReviewAction.ConfirmWatch }) }
        compose.onNodeWithTag("confirm-reviewed-action").performClick()
        scroll("watch-prepared")
        compose.onNodeWithTag("present-watch-source").performScrollTo().assertIsDisplayed()
        compose.runOnIdle {
            val confirm = reviewActions(controller).filterIsInstance<ReviewAction.ConfirmWatch>().single()
            assertEquals(ReviewWatchEffect.OPEN, confirm.effect); assertTrue(confirm.mutation.reviewed)
            assertTrue(reviewActions(controller).none { it is ReviewAction.PresentWatchSource })
            assertTrue(controller.actions.none { it is BeeholderAction.Play })
        }
        compose.onNodeWithTag("present-watch-source").performClick()
        compose.runOnIdle { assertEquals(1, reviewActions(controller).filterIsInstance<ReviewAction.PresentWatchSource>().size); assertTrue(controller.actions.none { it is BeeholderAction.Play }) }
    }

    @Test fun operationReceiptKeepsExistingKeyboardFocusAndUncertainWritesStayBlocked() {
        val controller = fixture()
        lateinit var mode: InputModeManager
        compose.setContent { mode = LocalInputModeManager.current; BeeholderApp(controller) }
        compose.onNodeWithTag("open-advanced").performClick(); chooseRecording(); scroll("task-heading")
        compose.runOnIdle { assertTrue(mode.requestInputMode(InputMode.Keyboard)) }
        compose.onNodeWithTag("load-review-tasks").performScrollTo().performSemanticsAction(SemanticsActions.RequestFocus) { assertTrue(it()) }
        compose.onNodeWithTag("load-review-tasks").assertIsFocused()
        compose.runOnIdle { controller.updateReviewForTest { it.copy(operation = ReviewOperation("synthetic-operation", ReviewOperationState.COMPLETE, "Synthetic receipt")) } }
        compose.onNodeWithTag("load-review-tasks").assertIsFocused()
        compose.runOnIdle { controller.updateReviewForTest { it.copy(canMutate = false, operation = ReviewOperation("synthetic-operation", ReviewOperationState.UNCERTAIN, "Synthetic uncertain write; no retry")) } }
        scroll("transcript-editor")
        compose.onNodeWithTag("begin-transcript-edit").performScrollTo().assertIsNotEnabled()
        scroll("review-operation")
        compose.onNodeWithTag("inspect-review-operation").performScrollTo().performClick()
        compose.runOnIdle { assertTrue(reviewActions(controller).last() is ReviewAction.InspectOperation); assertTrue(reviewActions(controller).none { it is ReviewAction.SaveCorrection }) }
    }

    @Test fun largeTextKeepsEditorReviewContextWatchAndTypedImportReachable() {
        val controller = fixture()
        compose.setContent {
            CompositionLocalProvider(LocalDensity provides Density(LocalDensity.current.density, 2f)) {
                BeeholderApp(controller, Modifier.width(320.dp), onImportReviewAccessFile = {}, onImportContextFile = {}, onImportWatchFile = {})
            }
        }
        compose.onNodeWithTag("open-advanced").performClick(); chooseRecording(); beginEdit()
        compose.onNodeWithTag("review-segment-text").performScrollTo().assertIsDisplayed().performTextReplacement("Large text correction.")
        compose.onNodeWithTag("review-correction").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp).performClick()
        compose.onNodeWithTag("confirm-reviewed-action").assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("cancel-reviewed-action").performClick()
        tab("context"); scroll("context-import")
        compose.onNodeWithTag("import-context-file").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        tab("watch"); scroll("watch-import")
        compose.onNodeWithTag("import-watch-file").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("open-settings").performClick()
        compose.onNodeWithTag("allow-usb-review-origin").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
        compose.onNodeWithTag("import-review-access").performScrollTo().assertIsDisplayed().assertHeightIsAtLeast(48.dp)
    }

    private fun fixture() = SyntheticBeeholderController("review")
    private fun show(controller: SyntheticBeeholderController) {
        compose.setContent {
            val focus = LocalFocusManager.current
            SideEffect { editorFocus = focus }
            BeeholderApp(controller, onImportContextFile = { controller.dispatch(BeeholderAction.Review(ReviewAction.ImportContextFile(it, "synthetic://context"))) }, onImportWatchFile = { controller.dispatch(BeeholderAction.Review(ReviewAction.ImportWatchFile(it, "synthetic://watch"))) }) }
        compose.onNodeWithTag("open-advanced").performClick()
    }
    private fun chooseRecording() { scroll("choice-$ID"); compose.onNodeWithTag("select-review-$ID").performScrollTo().performClick() }
    private fun beginEdit() { scroll("transcript-editor"); compose.onNodeWithTag("begin-transcript-edit").performScrollTo().performClick() }
    private fun scroll(key: String) { compose.onNodeWithTag("review-workspace").performScrollToKey(key) }
    private fun tab(name: String) { scroll("destinations"); compose.onNodeWithTag("review-tab-$name").performScrollTo().performClick() }
    private fun reviewActions(controller: SyntheticBeeholderController) = controller.actions.filterIsInstance<BeeholderAction.Review>().map { it.action }
    private companion object { const val ID = "demo-seeds" }
}
