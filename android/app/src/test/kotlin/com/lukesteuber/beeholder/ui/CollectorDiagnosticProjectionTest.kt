package com.lukesteuber.beeholder.ui

import io.github.pablocollantes.releasethebee.rtb.RtbLink
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class CollectorDiagnosticProjectionTest {
    @Test fun experimentModeCannotBeRevivedByRetiredOrMalformedDiagnostics() {
        val data=populated().put("muted_initialization_experiment",true)
        assertTrue(CollectorDiagnosticProjection.mutedExperimentActive(true,RtbLink.State.HANDSHAKE,3,data))
        assertFalse(CollectorDiagnosticProjection.mutedExperimentActive(true,RtbLink.State.HANDSHAKE,4,data))
        assertFalse(CollectorDiagnosticProjection.mutedExperimentActive(false,RtbLink.State.HANDSHAKE,3,data))
        assertFalse(CollectorDiagnosticProjection.mutedExperimentActive(true,RtbLink.State.FAILED,3,data))
        assertFalse(CollectorDiagnosticProjection.mutedExperimentActive(true,RtbLink.State.HANDSHAKE,3,data.put("muted_initialization_experiment","true")))
    }
    @Test fun recordReadinessRejectsHandshakePendingAndSettleEvenWithAFreshMute() {
        fun ready(data:JSONObject=populated(),phase:RtbLink.State=RtbLink.State.MUTED)=
            CollectorDiagnosticProjection.recordingReady(true,phase,"muted",3,data)
        assertTrue("Cold nonce absence must not block deliberate manual Record",ready(populated().put("nonce_ready",false)))
        assertFalse(ready(phase=RtbLink.State.HANDSHAKE))
        assertFalse(ready(populated().put("handshake","NONCE")))
        assertFalse(ready(populated().put("state_write_pending",true)))
        assertFalse(ready(populated().put("settle_remaining_ms",1L)))
        for(value in listOf<Any>("0",false,-1,JSONObject.NULL))assertFalse(ready(populated().put("settle_remaining_ms",value)))
        for(key in listOf("handshake","state_write_pending","settle_remaining_ms","muted_initialization_experiment"))assertFalse(ready(populated().apply {remove(key)}))
        assertFalse(ready(populated().put("link_generation",4)))
        assertFalse(ready(populated().put("capture","unknown")))
    }

    @Test fun experimentalRecordRequiresBothSubscriptionsAndCompletedMutedSetup() {
        fun ready(data:JSONObject)=CollectorDiagnosticProjection.recordingReady(true,RtbLink.State.MUTED,"muted",3,data)
        fun prepared()=populated().put("muted_initialization_experiment",true).put("muted_init_phase","ready")
            .put("control_notify_confirmed",true).put("audio_notify_confirmed",true)
        assertTrue(ready(prepared()))
        assertFalse(ready(prepared().put("muted_init_phase","nonce")))
        assertFalse(ready(prepared().put("muted_init_phase","failed")))
        assertFalse(ready(prepared().put("audio_notify_confirmed",false)))
        assertFalse(ready(prepared().put("control_notify_confirmed",false)))
        assertFalse(ready(prepared().put("muted_initialization_experiment","true")))
    }
    private fun values(value:JSONObject=JSONObject(),running:Boolean=true,capture:String="muted",generation:Long=3,link:RtbLink.State=RtbLink.State.MUTED)=
        CollectorDiagnosticProjection.project(running,link,capture,generation,value).associate {it.label to it.value}
    private fun populated()=JSONObject().put("running",true).put("connected",true).put("effective_paused",false).put("wanted_recording",false)
        .put("service_running",true).put("link_generation",3).put("capture","muted")
        .put("handshake",JSONObject.NULL).put("state_write_pending",false).put("nonce_ready",false).put("state_events",7)
        .put("button_events",0).put("last_event_age_ms",1700).put("last_event_gate","settle").put("settle_remaining_ms",0)
        .put("muted_initialization_experiment",false).put("muted_init_phase","idle")
        .put("control_notify_confirmed",true).put("audio_notify_confirmed",true)
        .put("record_state_write_requests",0).put("muted_init_audio_notifications",0)
    @Test fun currentMetadataUsesAnExactPresentationAllowlistWithoutCopyingUnexpectedContent() {
        val secret="synthetic-do-not-display"
        val input=populated().put("token",secret).put("nonce",secret).put("address",secret).put("device_id",secret)
            .put("profile",secret).put("transcript",secret).put("unexpected",JSONObject().put("key",secret))
        val result=values(input)
        assertEquals(setOf("Collector service running","Link phase","Link generation","Fresh hardware capture","Hardware observation age",
            "Link running","Control characteristic present","Effective pause","Desired recording","Handshake step","State write pending",
            "Audio nonce ready","State events","Hold/double-press events (short press uses state events)","Last state/gesture event age",
            "Last state event gate","Settle window remaining","Muted initialization phase","Control notifications confirmed",
            "Audio notifications confirmed","Record state write requests","Audio notifications during muted setup",
            "Muted setup failure phase","Muted setup failure reason","Failed reply payload length"),result.keys)
        assertEquals("Muted",result["Link phase"]);assertEquals("Muted",result["Fresh hardware capture"]);assertEquals("3",result["Link generation"])
        assertEquals("Yes",result["Control characteristic present"]);assertEquals("No",result["Effective pause"])
        assertEquals("None",result["Handshake step"]);assertEquals("No",result["Audio nonce ready"])
        assertEquals("7",result["State events"]);assertEquals("0",result["Hold/double-press events (short press uses state events)"])
        assertEquals("1700 ms",result["Last state/gesture event age"]);assertEquals("Settle window",result["Last state event gate"])
        assertEquals("0 ms",result["Settle window remaining"]);assertEquals("Unknown",result["Hardware observation age"])
        assertEquals("Not selected",result["Muted initialization phase"])
        assertEquals("Yes",result["Control notifications confirmed"]);assertEquals("Yes",result["Audio notifications confirmed"])
        assertEquals("0",result["Record state write requests"]);assertEquals("0",result["Audio notifications during muted setup"])
        assertFalse(result.toString().contains(secret))
    }
    @Test fun absentMalformedAndUnsupportedValuesRemainUnknownWithoutStringCoercion() {
        val unknown=values(capture="synthetic-do-not-display",generation=-1)
        assertTrue(unknown.filterKeys {it !in setOf("Collector service running","Link phase")}.values.all {it=="Unknown"})
        val invalid=JSONObject().put("running",true).put("connected",true).put("service_running",true).put("link_generation",3)
            .put("effective_paused",JSONObject()).put("wanted_recording","false")
            .put("state_write_pending",JSONObject.NULL).put("nonce_ready","synthetic-do-not-display").put("state_events",-1)
            .put("button_events","12").put("last_event_age_ms",1.5).put("last_event_gate","synthetic-do-not-display")
            .put("handshake","synthetic-do-not-display").put("settle_remaining_ms",-1).put("ack_age_ms","500")
        val result=values(invalid,capture="synthetic-do-not-display")
        assertTrue(result.filterKeys {it !in setOf("Collector service running","Link phase","Link generation","Link running","Control characteristic present")}.values.all {it=="Unknown"})
        assertFalse(result.toString().contains("synthetic-do-not-display"))
        for(key in listOf("running","connected","service_running","link_generation")) {
            assertEquals("Unknown",values(populated().put(key,"synthetic-do-not-display"))["Audio nonce ready"])
        }
    }
    @Test fun knownStepsGatesAndMonotonicAgesAreBoundedAndStoppedSnapshotsCannotLookCurrent() {
        assertEquals("Session nonce",values(populated().put("handshake","NONCE"))["Handshake step"])
        assertEquals("Accepted",values(populated().put("last_event_gate","accepted"))["Last state event gate"])
        assertEquals("31 ms",values(populated().put("ack_age_ms",31L))["Hardware observation age"])
        val stopped=values(populated(),running=false,capture="recording")
        assertEquals("No",stopped["Collector service running"])
        assertTrue(stopped.filterKeys {it!="Collector service running"}.values.all {it=="Unknown"})
    }
    @Test fun retiredOrDifferentGenerationSnapshotsDoNotPresentOldConnectedOrNonceState() {
        val stale=populated().put("nonce_ready",true).put("handshake","NONCE")
        for(phase in listOf(RtbLink.State.STOPPED,RtbLink.State.FAILED,RtbLink.State.WAITING,RtbLink.State.SCANNING,RtbLink.State.CONNECTING)) {
            val result=values(stale,link=phase,capture="recording")
            assertEquals("Unknown",result["Control characteristic present"]);assertEquals("Unknown",result["Audio nonce ready"])
            assertEquals("Unknown",result["Handshake step"]);assertEquals("Unknown",result["Fresh hardware capture"])
        }
        val mismatch=values(stale,generation=4)
        assertEquals("4",mismatch["Link generation"]);assertEquals("Unknown",mismatch["State events"]);assertEquals("Unknown",mismatch["Audio nonce ready"])
    }
    @Test fun freshCaptureRequiresAgreementWithTheCurrentlyAgeCheckedDiagnosticObservation() {
        assertEquals("Unknown",values(populated().put("capture","unknown"),capture="muted")["Fresh hardware capture"])
        assertEquals("Unknown",values(populated().apply {remove("capture")},capture="muted")["Fresh hardware capture"])
        assertEquals("Unknown",values(populated().put("capture","recording"),capture="muted")["Fresh hardware capture"])
        assertEquals("Unknown",values(populated().put("capture",JSONObject.NULL),capture="muted")["Fresh hardware capture"])
        assertEquals("Unknown",values(populated().put("capture",true),capture="muted")["Fresh hardware capture"])
        assertEquals("Unknown",values(populated().put("capture","synthetic-do-not-display"),capture="synthetic-do-not-display")["Fresh hardware capture"])
        assertEquals("Muted",values(populated(),capture="muted")["Fresh hardware capture"])
        assertEquals("Recording",values(populated().put("capture","recording"),capture="recording")["Fresh hardware capture"])
    }
    @Test fun stoppedLinkOrAbsentControlCannotPresentDetailedStateEvenWhenTypedPhaseIsMuted() {
        for(key in listOf("running","connected")) {
            val result=values(populated().put(key,false).put("nonce_ready",true).put("handshake","NONCE"))
            assertEquals("Yes",result["Collector service running"]);assertEquals("Muted",result["Link phase"])
            assertEquals("3",result["Link generation"])
            assertTrue(result.filterKeys {it !in setOf("Collector service running","Link phase","Link generation")}.values.all {it=="Unknown"})
        }
    }
    @Test fun mainCaptureMappingCannotEnableRecordFromARetainedMutedSnapshot() {
        fun hardware(diagnostics:JSONObject,capture:String="muted",running:Boolean=true,generation:Long=3,link:RtbLink.State=RtbLink.State.MUTED)=
            CollectorDiagnosticProjection.freshHardwareState(running,link,capture,generation,diagnostics)
        assertEquals(HardwareState.MUTED,hardware(populated()))
        assertEquals(HardwareState.RECORDING,hardware(populated().put("capture","recording"),capture="recording",link=RtbLink.State.STREAMING))
        // A stale AppStatus.captureState cannot become fresh evidence or satisfy the
        // main Record gate's HardwareState.MUTED check after evidence expires.
        assertEquals(HardwareState.UNKNOWN,hardware(populated().put("capture","unknown")))
        assertEquals(HardwareState.UNKNOWN,hardware(populated().apply {remove("capture")}))
        assertEquals(HardwareState.UNKNOWN,hardware(populated().put("capture","recording")))
        assertEquals(HardwareState.UNKNOWN,hardware(populated(),capture="unknown"))
        assertEquals(HardwareState.UNKNOWN,hardware(populated(),running=false))
        assertEquals(HardwareState.UNKNOWN,hardware(populated(),generation=4))
        assertEquals(HardwareState.UNKNOWN,hardware(populated(),link=RtbLink.State.STOPPED))
        for(key in listOf("running","connected","service_running"))assertEquals(HardwareState.UNKNOWN,hardware(populated().put(key,false)))
    }
    private fun failedSetup()=populated().put("running",false).put("connected",false).put("capture","unknown")
        .put("muted_initialization_experiment",true).put("muted_init_phase","failed")
        .put("muted_init_failure_phase","pre_mute").put("muted_init_failure_reason","malformed_ack")
        .put("muted_init_failure_payload_length",1)
    @Test fun failedSetupRetainsBoundedFactsWithoutPresentingLiveHardwareReadiness() {
        val data=failedSetup();val result=values(data,capture="unknown",link=RtbLink.State.FAILED)
        assertEquals("Unknown",result["Fresh hardware capture"]);assertEquals("Unknown",result["Audio nonce ready"])
        assertEquals("Failed; readiness unconfirmed",result["Muted initialization phase"])
        assertEquals("Confirming initial mute",result["Muted setup failure phase"])
        assertEquals("Unsupported mute reply shape",result["Muted setup failure reason"])
        assertEquals("1",result["Failed reply payload length"])
        assertEquals("0",result["Record state write requests"]);assertEquals("0",result["Audio notifications during muted setup"])
        assertFalse(CollectorDiagnosticProjection.recordingReady(true,RtbLink.State.FAILED,"unknown",3,data))
    }
    @Test fun oldOrOrdinaryLinksCannotReviveAnExperimentalFailureSnapshot() {
        for(data in listOf(failedSetup().put("link_generation",2),failedSetup().put("service_running",false),
            failedSetup().put("muted_initialization_experiment",false),failedSetup().put("muted_init_phase","ready"))) {
            val result=values(data,capture="unknown",link=RtbLink.State.FAILED)
            for(label in listOf("Muted setup failure phase","Muted setup failure reason","Failed reply payload length","Record state write requests"))assertEquals("Unknown",result[label])
        }
        assertEquals("Unknown",values(failedSetup(),running=false,link=RtbLink.State.FAILED)["Muted setup failure reason"])
        assertEquals("Unknown",values(failedSetup(),link=RtbLink.State.MUTED)["Muted setup failure reason"])
    }
    @Test fun failureMetadataNeverCopiesUnknownStringsOrCoercesPayloadLengths() {
        val secret="synthetic-do-not-display"
        for(key in listOf("muted_init_failure_phase","muted_init_failure_reason")) {
            val result=values(failedSetup().put(key,secret),capture="unknown",link=RtbLink.State.FAILED)
            assertEquals("Unknown",result["Muted setup failure reason"]);assertFalse(result.toString().contains(secret))
        }
        for(value in listOf<Any>("1",true,-1,1.5,513,JSONObject.NULL))assertEquals("Unknown",
            values(failedSetup().put("muted_init_failure_payload_length",value),capture="unknown",link=RtbLink.State.FAILED)["Failed reply payload length"])
    }
}
