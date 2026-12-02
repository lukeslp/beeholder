package com.lukesteuber.beeholder.collector

import org.junit.Assert.*
import org.junit.Test

class ShortNoteGateTest {
    private fun permits(running:Boolean=true,ready:Boolean=true,preparing:Boolean=false,pending:Boolean=false,
        wake:Boolean=false,experiment:Boolean=false,muted:Boolean=true,streaming:Boolean=false,note:Boolean=false)=
        ShortNoteGate.accepts(running,ready,preparing,pending,wake,experiment,muted,streaming,note)

    @Test fun `ready muted collector can start and active note can finish`() {
        assertTrue(permits())
        assertTrue(permits(muted=false,streaming=true,note=true))
    }
    @Test fun `busy setup pending writes or unavailable storage cannot admit a note`() {
        assertFalse(permits(running=false));assertFalse(permits(ready=false))
        assertFalse(permits(preparing=true));assertFalse(permits(pending=true))
        assertFalse(permits(wake=true));assertFalse(permits(experiment=true))
    }
    @Test fun `unconfirmed capture and ordinary recording cannot start a note`() {
        assertFalse(permits(muted=false))
        assertFalse(permits(muted=false,streaming=true,note=false))
        assertFalse(permits(muted=true,note=true))
        assertFalse(permits(muted=true,streaming=true))
        assertFalse(permits(ready=false,muted=false,streaming=true,note=true))
    }
}
