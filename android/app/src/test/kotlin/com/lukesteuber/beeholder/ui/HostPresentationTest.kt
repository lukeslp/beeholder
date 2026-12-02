package com.lukesteuber.beeholder.ui

import org.junit.Assert.*
import org.junit.Test

class HostPresentationTest {
    @Test fun `downloaded host source never inherits capture or upload receipt labels`() {
        val host = RecordingItem("host-example", "Host example", "Date unavailable", hostSource = true,
            phoneSave = PhoneSaveState.SAVED, receipt = ReceiptState.COMPLETE)
        assertEquals("Downloaded host copy on this phone", host.storageLabel())
        assertEquals("Host source · no phone upload receipt", host.receiptLabel())
        val capture = host.copy(id = "local", hostSource = false)
        assertEquals("Saved on phone", capture.storageLabel())
        assertEquals("Your Mac received all saved audio", capture.receiptLabel())
    }

    @Test fun `host download requests distinguish first retry and repair`() {
        val host = RecordingItem("host-example", "Host example", "Date unavailable", hostSource = true)
        assertEquals("Download host audio", host.downloadActionLabel())
        assertEquals("Retry audio download", host.copy(phoneSave = PhoneSaveState.INTERRUPTED).downloadActionLabel())
        assertEquals("Retry audio download", host.copy(audio = AudioState.FAILED).downloadActionLabel())
        assertEquals("Repair downloaded audio", host.copy(phoneSave = PhoneSaveState.SAVED).downloadActionLabel())
    }

    @Test fun `localhost permission is explicit and defaults off on both import paths`() {
        assertFalse(BeeholderAction.ImportReadAccess("content://synthetic/enrollment.json").allowLoopbackUsb)
        assertFalse(BeeholderAction.EnrollReadAccess("synthetic-json").allowLoopbackUsb)
        assertTrue(SettingsStatus().canEnrollRead)
        assertFalse(SettingsStatus().canRefreshRead)
    }

    @Test fun `host capabilities default unavailable until the controller supplies evidence`() {
        val host = RecordingItem("host-example", "Host example", "Date unavailable", hostSource = true)
        assertFalse(host.canPlay)
        assertFalse(host.canDownload)
        assertNull(host.downloadProgress)
        assertFalse(host.canPin)
        assertFalse(host.canBookmark)
        assertFalse(host.canLoadMoreTranscript)
        assertFalse(host.canDeleteLocal)
    }
}
