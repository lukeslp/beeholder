package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class AudioDetailPresentationTest {
    @Test fun shortClockShowsTenthsWithoutRoundingPastTheVerifiedClock() {
        listOf(-1L to "0:00.0",0L to "0:00.0",99L to "0:00.0",100L to "0:00.1",
            999L to "0:00.9",1000L to "0:01.0",3712L to "0:03.7",59999L to "0:59.9").forEach { (value,label) ->assertEquals(label,formatDuration(value)) }
    }
    @Test fun minuteHourAndLongRecordingFormatsStayStable() {
        listOf(60000L to "1:00",61999L to "1:01",153000L to "2:33",3599999L to "59:59",
            3600000L to "1:00:00",11666816L to "3:14:26").forEach {(value,label)->assertEquals(label,formatDuration(value))}
    }
    @Test fun unknownTimingIsSeparateFromKnownSilenceAndMixedCasesKeepBothMeanings() {
        assertEquals(AudioState.OFFLINE,decodedAudioState(false,false))
        assertEquals(AudioState.TIMING_INCOMPLETE,decodedAudioState(false,true))
        assertEquals("Playable · timing incomplete",decodedAudioState(false,true).label())
        assertEquals(AudioState.WITH_GAPS,decodedAudioState(true,false))
        assertEquals(AudioState.WITH_GAPS,decodedAudioState(true,true))
        assertTrue(UNKNOWN_AUDIO_TIMING_WARNING.contains("duration is unknown"))
        assertFalse(UNKNOWN_AUDIO_TIMING_WARNING.contains("framing",ignoreCase=true))
        assertFalse(UNKNOWN_AUDIO_TIMING_WARNING.contains("truncated",ignoreCase=true))
        assertFalse(UNKNOWN_AUDIO_TIMING_WARNING.contains("internal",ignoreCase=true))
    }
    @Test fun resumeNeedsAVerifiedInteriorPositionAndDoesNotOfferAnEndedPosition() {
        assertTrue(showResume(1200,3712,false))
        assertTrue(showResume(3711,3712,false))
        assertFalse(showResume(0,3712,false));assertFalse(showResume(-1,3712,false))
        assertFalse(showResume(3712,3712,false));assertFalse(showResume(4000,3712,false))
        assertFalse(showResume(1200,3712,true));assertFalse(showResume(1200,0,false))
    }
}
