package com.lukesteuber.beeholder.collector

import org.junit.Assert.*
import org.junit.Test

class ConnectExperimentConsentTest {
    private fun select(gate:ConnectExperimentConsent) {
        assertTrue(gate.acceptLocalStart(gate.localRequest(true)))
    }
    @Test fun oneLocalSelectionAuthorizesExactlyOneNewLink() {
        val gate=ConnectExperimentConsent(true);select(gate)
        assertTrue(gate.consumeForNewLink());assertFalse(gate.consumeForNewLink())
    }
    @Test fun replayingAnAlreadyAcceptedStartCannotArmAnotherLink() {
        val gate=ConnectExperimentConsent(true);val request=gate.localRequest(true)
        assertTrue(gate.acceptLocalStart(request));assertTrue(gate.consumeForNewLink())
        assertFalse(gate.acceptLocalStart(request));assertFalse(gate.consumeForNewLink())
    }
    @Test fun aRequestWithoutAnAcceptedStartCannotBeDeferredAcrossLinkCreation() {
        val gate=ConnectExperimentConsent(true);val request=gate.localRequest(true)
        assertFalse(gate.consumeForNewLink());assertFalse(gate.acceptLocalStart(request))
    }
    @Test fun networkConnectAfterExperimentalLinkCannotReuseItsSelection() {
        val gate=ConnectExperimentConsent(true);select(gate);assertTrue(gate.consumeForNewLink())
        gate.ordinaryConnect();assertFalse(gate.consumeForNewLink())
    }
    @Test fun networkStopThenConnectCannotReviveExperimentalAuthority() {
        val gate=ConnectExperimentConsent(true);select(gate);assertTrue(gate.consumeForNewLink())
        gate.ordinaryConnect();gate.ordinaryConnect();assertFalse(gate.consumeForNewLink())
    }
    @Test fun delayedExperimentalStartIsRejectedAfterOrdinaryConnectOrStop() {
        val gate=ConnectExperimentConsent(true);val old=gate.localRequest(true)
        gate.ordinaryConnect();assertFalse(gate.acceptLocalStart(old));assertFalse(gate.consumeForNewLink())
    }
    @Test fun replacingLocalSelectionDoesNotAllowAnOlderStartToConsumeTheNewerOne() {
        val gate=ConnectExperimentConsent(true);val old=gate.localRequest(true);val current=gate.localRequest(false)
        assertFalse(gate.acceptLocalStart(old));assertTrue(gate.acceptLocalStart(current));assertFalse(gate.consumeForNewLink())
    }
    @Test fun aBusyDiscardedStartDoesNotRemainAvailableForALaterLink() {
        val gate=ConnectExperimentConsent(true);val request=gate.localRequest(true)
        gate.discardLocalStart(request);assertFalse(gate.acceptLocalStart(request));assertFalse(gate.consumeForNewLink())
    }
    @Test fun productionOrOrdinaryStartsNeverSelectTheExperiment() {
        val production=ConnectExperimentConsent(false);select(production);assertFalse(production.consumeForNewLink())
        val normal=ConnectExperimentConsent(true);assertTrue(normal.acceptLocalStart(normal.localRequest(false)))
        assertFalse(normal.consumeForNewLink())
    }
    @Test fun bootStickyAndReloadClearAnUnconsumedLocalSelection() {
        val gate=ConnectExperimentConsent(true);select(gate);gate.ordinaryConnect()
        assertFalse(gate.consumeForNewLink())
    }
}
