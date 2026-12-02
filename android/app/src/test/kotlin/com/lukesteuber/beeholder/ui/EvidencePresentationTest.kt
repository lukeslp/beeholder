package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class EvidencePresentationTest {
    @Test fun `initial presentation asserts neither successful capture nor saved audio`() {
        val state = BeeholderUiState()
        assertEquals(HardwareState.UNKNOWN, state.capture.hardware)
        assertFalse(state.capture.canRecord)
        assertFalse(state.capture.canMute)
        assertFalse(state.connection.canConnect)
        assertTrue(state.recordings.isEmpty())
        assertFalse(state.synthetic)
        assertTrue(state.capture.hardware.label().contains("unconfirmed"))
        assertEquals(TextState.UNKNOWN, TextStatus().state)
        assertEquals("Not loaded", TextStatus().state.label())
    }

    @Test fun `retained raw source does not claim decoded audio or a background job`() {
        val source = RecordingItem("raw", "Raw example", "Today", audio = AudioState.RAW_AVAILABLE, canPlay = true)
        assertEquals("Saved source · tap Play to prepare", source.audio.label())
        assertEquals(0L, source.durationMs)
        assertEquals(TextState.UNKNOWN, source.transcript.state)
        assertEquals(TextState.UNKNOWN, source.summary.state)
        assertNotEquals(AudioState.OFFLINE, source.audio)
        assertNotEquals(AudioState.PREPARING, source.audio)
    }

    @Test fun `pending command preserves the independently observed hardware state`() {
        val pending = CaptureStatus(hardware = HardwareState.MUTED, pending = CaptureRequest.RECORD)
        assertEquals("Muted · confirmed", pending.hardware.label())
        assertEquals(CaptureRequest.RECORD, pending.pending)
    }

    @Test fun `final receipt does not claim uninterrupted playable or transcribed audio`() {
        val item = RecordingItem("one", "Example", "Today", receipt = ReceiptState.COMPLETE,
            phoneSave = PhoneSaveState.INTERRUPTED, audio = AudioState.FAILED,
            transcript = TextStatus(TextState.NO_SPEECH), summary = TextStatus(TextState.FAILED))
        assertFalse(item.canPlay)
        assertEquals("Your Mac received all saved audio", item.receipt.label())
        assertTrue(item.phoneSave.label().contains("interrupted"))
        assertEquals("No decodable audio", item.audio.label())
        assertEquals("No speech recognized", item.transcript.state.label())
        assertEquals("Failed", item.summary.state.label())
        assertFalse(item.canDeleteLocal)
    }

    @Test fun `seek alternatives stop at each source boundary`() {
        assertEquals(0L, seekPosition(4_000, -10_000, 42_000))
        assertEquals(42_000L, seekPosition(40_000, 10_000, 42_000))
        assertEquals(19_000L, seekPosition(9_000, 10_000, 42_000))
        assertEquals(0L, seekPosition(0, -10_000, 0))
    }

    @Test fun `long recordings retain hours in visible playback positions`() {
        assertEquals("0:00.0", formatDuration(-1))
        assertEquals("2:33", formatDuration(153_000))
        assertEquals("3:14:26", formatDuration(11_666_816))
    }

    @Test fun `advanced features and failed gates do not claim ready actions`() {
        assertTrue(defaultAdvancedFeatures.isNotEmpty())
        assertTrue(defaultAdvancedFeatures.none { it.available })
        assertTrue(SettingsStatus().wakeDetail.contains("quality gate"))
        assertEquals(AccessState.UNCONFIGURED, SettingsStatus().readAccess)
    }
}
