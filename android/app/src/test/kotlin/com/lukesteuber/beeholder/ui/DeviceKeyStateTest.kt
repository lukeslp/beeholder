package com.lukesteuber.beeholder.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class DeviceKeyStateTest {
    @Test fun `nothing is claimed before the stored slot has been read`() {
        // Startup defaults must not flash "unreadable" or offer import.
        for (readable in listOf(true, false)) for (occupied in listOf(true, false))
            assertEquals(DeviceKeyState.CHECKING, deviceKeyState(loaded = false, readable = readable, slotOccupied = occupied))
    }

    @Test fun `a readable key is enrolled`() {
        assertEquals(DeviceKeyState.ENROLLED, deviceKeyState(loaded = true, readable = true, slotOccupied = true))
    }

    @Test fun `an occupied slot that doesn't read is kept, not offered for import`() {
        assertEquals(DeviceKeyState.UNREADABLE, deviceKeyState(loaded = true, readable = false, slotOccupied = true))
    }

    @Test fun `only a checked, empty slot is open for import`() {
        assertEquals(DeviceKeyState.EMPTY, deviceKeyState(loaded = true, readable = false, slotOccupied = false))
    }

    @Test fun `settings default to checking`() {
        assertEquals(DeviceKeyState.CHECKING, SettingsStatus().deviceKey)
        assertEquals(false, SettingsStatus().canImportDeviceKey)
    }
}
