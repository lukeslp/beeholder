package io.github.pablocollantes.releasethebee.rtb

import io.github.pablocollantes.releasethebee.service.CollectorEvidence
import org.junit.Assert.*
import org.junit.Test

class CaptureAcknowledgementsTest {
    private fun channel(e:CollectorEvidence)=CaptureAcknowledgements(e::observed,e::settled)

    @Test fun `delayed record ack and old periodic response cannot confirm preempting mute`() {
        val evidence=CollectorEvidence {100};evidence.state("connecting");evidence.state("muted")
        val ack=channel(evidence);ack.observation(RtbProtocol.STATE_MUTE)
        val recordAfter=evidence.settledObservations
        // Record was requested, then Mute became the latest desired state while
        // that write was still outstanding on the serialized BLE handler.
        val muteAfter=evidence.settledObservations
        val latestWanted=false
        ack.observation(RtbProtocol.STATE_RECORDING)
        ack.settledWrite(RtbProtocol.STATE_RECORDING,latestWanted,RtbProtocol.STATE_MUTE)
        assertFalse(evidence.confirms("record",recordAfter))
        assertFalse(evidence.confirms("mute",muteAfter))
        // A pre-existing periodic GET response reports old mute. It updates the
        // displayed hardware truth but cannot acknowledge the pending Mute.
        ack.observation(RtbProtocol.STATE_MUTE)
        assertEquals("muted",evidence.capture())
        assertFalse(evidence.confirms("mute",muteAfter))
        // The actual Mute write ACK settles at the latest desired state.
        ack.observation(RtbProtocol.STATE_MUTE)
        ack.settledWrite(RtbProtocol.STATE_MUTE,latestWanted,RtbProtocol.STATE_MUTE)
        assertTrue(evidence.confirms("mute",muteAfter))
        assertFalse(evidence.confirms("record",recordAfter))
        val settled=evidence.settledObservations
        // A late old Record acknowledgement never becomes a new settled proof
        // after Mute won. The service/server retain terminal identity outcomes.
        ack.settledWrite(RtbProtocol.STATE_RECORDING,latestWanted,RtbProtocol.STATE_MUTE)
        assertEquals(settled,evidence.settledObservations)
        assertFalse(evidence.confirms("record",recordAfter))
        assertFalse(evidence.confirms("mute",settled))
    }

    @Test fun `mute ack after a newer record intent does not confirm mute`() {
        val evidence=CollectorEvidence {100};evidence.state("muted");val ack=channel(evidence)
        val after=evidence.settledObservations
        ack.observation(RtbProtocol.STATE_MUTE)
        ack.settledWrite(RtbProtocol.STATE_MUTE,true,RtbProtocol.STATE_MUTE)
        assertFalse(evidence.confirms("mute",after))
        ack.observation(RtbProtocol.STATE_RECORDING)
        ack.settledWrite(RtbProtocol.STATE_RECORDING,true,RtbProtocol.STATE_MUTE)
        assertTrue(evidence.confirms("record",after))
    }

    @Test fun `generic reads cannot refresh stale write proof or cross connection generation`() {
        var time=100L;val evidence=CollectorEvidence {time};val ack=channel(evidence)
        evidence.state("connecting");evidence.state("muted")
        val after=evidence.settledObservations
        ack.observation(RtbProtocol.STATE_MUTE);ack.settledWrite(RtbProtocol.STATE_MUTE,false,RtbProtocol.STATE_MUTE)
        assertTrue(evidence.confirms("mute",after))
        time+=16_000;ack.observation(RtbProtocol.STATE_MUTE)
        assertEquals("muted",evidence.capture());assertFalse(evidence.confirms("mute",after))
        evidence.state("connecting");evidence.state("muted");ack.observation(RtbProtocol.STATE_MUTE)
        assertFalse(evidence.confirms("mute",after))
        ack.settledWrite(RtbProtocol.STATE_MUTE,false,RtbProtocol.STATE_MUTE)
        assertTrue(evidence.confirms("mute",after))
    }

    @Test fun `already muted still needs a new mute write ack and unsupported sleep is unknown`() {
        val evidence=CollectorEvidence {0};evidence.state("muted");val ack=channel(evidence)
        ack.observation(RtbProtocol.STATE_MUTE);val after=evidence.settledObservations
        ack.observation(RtbProtocol.STATE_MUTE);assertFalse(evidence.confirms("mute",after))
        ack.settledWrite(RtbProtocol.STATE_MUTE,false,RtbProtocol.STATE_MUTE)
        assertTrue(evidence.confirms("mute",after))
        val sleep=RtbProtocol.STATE_SLEEP_SW_VAD
        ack.observation(sleep);ack.settledWrite(sleep,false,sleep)
        assertEquals("unknown",evidence.capture());assertFalse(evidence.confirms("mute",after))
    }

    @Test fun `strict confirmation is an explicit version two capability`() {
        val evidence=CollectorEvidence {0}
        val status=evidence.message("ready",0,0,"connected",0,null)
        assertEquals(2,status.getInt("version"))
        assertEquals("settled_write_ack",status.getString("command_confirmation"))
    }
}
