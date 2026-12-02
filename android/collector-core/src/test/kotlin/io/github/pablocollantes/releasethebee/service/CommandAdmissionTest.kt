package io.github.pablocollantes.releasethebee.service

import org.junit.Assert.*
import org.junit.Test

class CommandAdmissionTest {
    @Test fun `only a new safety command may bypass the persisted identity lookup`() {
        for(action in listOf("mute","disarm_wake","stop")) {
            assertTrue(CommandAdmission.earlySafetyMute(action,false))
            assertFalse(CommandAdmission.earlySafetyMute(action,true))
        }
        for(action in listOf("record","connect","arm_wake")) {
            assertFalse(CommandAdmission.earlySafetyMute(action,false))
            assertFalse(CommandAdmission.earlySafetyMute(action,true))
        }
    }
    @Test fun `disconnect intent cancels deferred Connect before hardware generation changes`() {
        val pending=CommandAdmission("connect",4,10,1000)
        assertEquals("superseded",pending.rejection(4,11,1100,true,true))
    }
    @Test fun `intent is checked again when the durable requested receipt finishes`() {
        for(action in listOf("record","connect","arm_wake")) {
            val pending=CommandAdmission(action,4,10,1000)
            assertNull(pending.rejection(4,10,1100,true,true)) // lookup completed
            assertEquals("superseded",pending.rejection(4,11,1200,true,true)) // owner Mute/Stop during write
        }
    }
    @Test fun `expired activation cannot run after a slow command file operation`() {
        for(action in listOf("record","connect","arm_wake")) {
            val pending=CommandAdmission(action,4,10,1000)
            assertNull(pending.rejection(4,10,20999,true,true))
            assertEquals("timeout",pending.rejection(4,10,21000,true,true))
        }
    }
    @Test fun `retired service queue or generation cannot execute a delayed command`() {
        for(action in listOf("record","connect","arm_wake","mute","stop")) {
            val pending=CommandAdmission(action,4,10,1000)
            assertEquals("hardware_unknown",pending.rejection(5,10,1100,true,true))
            assertEquals("hardware_unknown",pending.rejection(4,10,1100,false,true))
            assertEquals("hardware_unknown",pending.rejection(4,10,1100,true,false))
        }
    }
}
