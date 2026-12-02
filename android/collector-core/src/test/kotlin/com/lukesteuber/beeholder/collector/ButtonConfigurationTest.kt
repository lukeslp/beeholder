package com.lukesteuber.beeholder.collector

import io.github.pablocollantes.releasethebee.service.Recorder.Action
import org.junit.Assert.*
import org.junit.Test

class ButtonConfigurationTest {
    @Test fun `legacy assignments and an uncommon valid time limit round trip`() {
        val legacy=mapOf("double_press" to "NOTHING","hold" to "SUMMARY","command_max_s" to 47,
            "unrelated" to "preserved outside this object")
        val value=ButtonConfiguration.fromPreferences(legacy)
        assertEquals(Action.NOTHING,value.doublePress)
        assertEquals(Action.SUMMARY,value.hold)
        assertEquals(47,value.commandMaxSeconds)
        assertEquals(value,ButtonConfiguration.fromPreferences(value.preferenceValues()))
        assertEquals(setOf("double_press","hold","command_max_s"),value.preferenceValues().keys)
    }
    @Test fun `malformed fields do not erase independent valid fields`() {
        val value=ButtonConfiguration.fromPreferences(mapOf("double_press" to "UNKNOWN","hold" to "NOTHING","command_max_s" to "30"))
        assertEquals(ButtonConfiguration(Action.NOTHING,Action.NOTHING,30),value)
        assertEquals(ButtonConfiguration(),ButtonConfiguration.fromPreferences(emptyMap<String,Any>()))
        assertEquals(Action.NOTHING,ButtonConfiguration.fromPreferences(mapOf("hold" to 3)).hold)
    }
    @Test fun `out of range legacy limits use the bounded default`() {
        for (limit in listOf(-1,0,4,301,Int.MAX_VALUE))
            assertEquals(30,ButtonConfiguration.fromPreferences(mapOf("command_max_s" to limit)).commandMaxSeconds)
        for (limit in listOf(5,15,30,60,120,300))assertEquals(limit,ButtonConfiguration(commandMaxSeconds=limit).commandMaxSeconds)
    }
    @Test fun `new invalid duration cannot be serialized for saving`() {
        for (limit in listOf(4,301)) {
            try {ButtonConfiguration(commandMaxSeconds=limit);fail("invalid limit accepted")}
            catch (_:IllegalArgumentException) { }
        }
    }

    @Test fun `successful commit saves once and reports success`() {
        var memory=ButtonConfiguration(Action.NOTHING,Action.NOTHING,47)
        val desired=ButtonConfiguration(Action.SUMMARY,Action.COMMAND,60)
        val attempts=mutableListOf<ButtonConfiguration>()
        assertTrue(ButtonConfiguration.saveWithRollback(desired,{memory}) {value ->attempts+=value;memory=value;true})
        assertEquals(desired,memory);assertEquals(listOf(desired),attempts)
    }

    @Test fun `failed commit that changes memory restores prior settings and reports failure`() {
        val previous=ButtonConfiguration(Action.NOTHING,Action.SUMMARY,47)
        var memory=previous
        val desired=ButtonConfiguration(Action.COMMAND,Action.NOTHING,60)
        val attempts=mutableListOf<ButtonConfiguration>()
        val saved=ButtonConfiguration.saveWithRollback(desired,{memory}) {value ->
            attempts+=value;memory=value;attempts.size==2
        }
        assertFalse(saved);assertEquals(previous,memory);assertEquals(listOf(desired,previous),attempts)
    }

    @Test fun `rollback failure is uncertainty even if in memory values look restored`() {
        val previous=ButtonConfiguration(Action.NOTHING,Action.NOTHING,47)
        var memory=previous
        val desired=ButtonConfiguration(Action.SUMMARY,Action.COMMAND,60)
        val attempts=mutableListOf<ButtonConfiguration>()
        try {
            ButtonConfiguration.saveWithRollback(desired,{memory}) {value ->attempts+=value;memory=value;false}
            fail("Uncertain disk state reported as a normal failure")
        } catch (_:ButtonConfiguration.PersistenceUncertain) { }
        assertEquals(listOf(desired,previous),attempts)
        assertEquals(previous,memory)
    }

    @Test fun `throwing mutation gets one rollback attempt and never reports saved`() {
        val previous=ButtonConfiguration(Action.NOTHING,Action.SUMMARY,47)
        var memory=previous;var attempts=0
        val desired=ButtonConfiguration(Action.COMMAND,Action.NOTHING,60)
        assertFalse(ButtonConfiguration.saveWithRollback(desired,{memory}) {value ->
            memory=value;attempts++;if(attempts==1)throw java.io.IOException("synthetic") else true
        })
        assertEquals(2,attempts);assertEquals(previous,memory)
    }
}
