package com.lukesteuber.beeholder.ui

import io.github.pablocollantes.releasethebee.service.Recorder
import org.junit.Assert.*
import org.junit.Test

class ButtonActionsPresentationTest {
    @Test fun currentValidLimitIsPreservedAlongsideUsualChoices() {
        assertEquals(listOf(15, 30, 45, 60, 120), buttonDurationOptions(45))
        assertEquals(listOf(5, 15, 30, 60, 120), buttonDurationOptions(5))
        assertEquals(listOf(15, 30, 60, 120, 300), buttonDurationOptions(300))
        assertEquals(listOf(15, 30, 60, 120), buttonDurationOptions(0))
    }
    @Test fun labelsDescribeDifferentHoldAndDoublePressSemantics() {
        assertEquals("Record / mute", buttonActionLabel(Recorder.Action.SUMMARY, false))
        assertEquals("Record while held", buttonActionLabel(Recorder.Action.SUMMARY, true))
        assertEquals("Short note while held", buttonActionLabel(Recorder.Action.COMMAND, true))
        assertEquals("No app action", buttonActionLabel(Recorder.Action.NOTHING, false))
    }
}
