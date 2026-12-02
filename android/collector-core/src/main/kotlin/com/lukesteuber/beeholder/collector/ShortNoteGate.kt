package com.lukesteuber.beeholder.collector

/** Admission for a local note request; this never confirms a hardware transition. */
object ShortNoteGate {
    fun accepts(serviceRunning: Boolean, storageReady: Boolean, preparing: Boolean,
        commandPending: Boolean, wakeOnly: Boolean, experimentalSetup: Boolean,
        hardwareMuted: Boolean, streaming: Boolean, commandOpen: Boolean): Boolean =
        serviceRunning && storageReady && !preparing && !commandPending && !wakeOnly && !experimentalSetup &&
            (hardwareMuted && !streaming && !commandOpen || !hardwareMuted && streaming && commandOpen)
}
