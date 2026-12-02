package com.lukesteuber.beeholder

import androidx.test.platform.app.InstrumentationRegistry
import com.lukesteuber.beeholder.collector.ButtonConfiguration
import com.lukesteuber.beeholder.ui.BeeholderAction
import io.github.pablocollantes.releasethebee.service.AppStatus
import io.github.pablocollantes.releasethebee.service.Recorder
import io.github.pablocollantes.releasethebee.store.Settings
import org.junit.Assert.*
import org.junit.Test

/** Runs only on the explicitly selected synthetic emulator; never connects a Bee. */
class ButtonActionsProductionTest {
    private val instrumentation=InstrumentationRegistry.getInstrumentation()
    private val context=instrumentation.targetContext

    @Test fun disconnectedSavePersistsAtomicallyWithoutStartingCollection() = withController { controller,settings ->
        val desired=ButtonConfiguration(Recorder.Action.NOTHING,Recorder.Action.SUMMARY,60)
        instrumentation.runOnMainSync {controller.dispatch(BeeholderAction.SaveButtonActions(desired))}
        await {controller.state.value.notice=="Button actions saved on this phone."}
        assertEquals(desired,settings.buttonConfiguration())
        assertFalse(AppStatus.snapshot.serviceRunning)
        assertTrue(AppStatus.snapshot.live.isEmpty())
        assertFalse(settings.serviceEnabled)
    }

    @Test fun staleEnabledPresentationCannotSaveAfterCollectorBecomesActive() = withController { controller,settings ->
        val before=settings.buttonConfiguration()
        assertTrue(controller.state.value.settings.canConfigureButtonActions)
        instrumentation.runOnMainSync {
            // A service update can precede the bound observer's presentation update.
            AppStatus.update {it.copy(serviceRunning=true,live=listOf("synthetic-live-source"))}
            controller.dispatch(BeeholderAction.SaveButtonActions(ButtonConfiguration(Recorder.Action.NOTHING,Recorder.Action.NOTHING,120)))
        }
        await {controller.state.value.notice?.startsWith("Disconnect Bee")==true}
        assertEquals(before,settings.buttonConfiguration())
        instrumentation.runOnMainSync {AppStatus.update {it.copy(serviceRunning=false,live=emptyList())}}
    }

    private fun withController(test:(ProductionController,Settings)->Unit) {
        val settings=Settings(context);val original=settings.buttonConfiguration();val wasEnabled=settings.serviceEnabled
        assertFalse("Synthetic emulator must not have an active collector",AppStatus.snapshot.serviceRunning)
        settings.serviceEnabled=false
        var controller:ProductionController?=null
        try {
            instrumentation.runOnMainSync {controller=ProductionController(context)}
            await {controller!!.state.value.settings.canConfigureButtonActions}
            test(controller!!,settings)
        } finally {
            instrumentation.runOnMainSync {AppStatus.update {it.copy(serviceRunning=false,live=emptyList())};controller?.close()}
            check(settings.saveButtonConfiguration(original));settings.serviceEnabled=wasEnabled
        }
    }
    private fun await(condition:()->Boolean) {
        val deadline=System.currentTimeMillis()+15_000
        while(!condition()) {if(System.currentTimeMillis()>deadline)fail("Synthetic controller state did not settle");Thread.sleep(50)}
    }
}
