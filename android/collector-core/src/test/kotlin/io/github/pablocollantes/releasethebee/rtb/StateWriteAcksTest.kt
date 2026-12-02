package io.github.pablocollantes.releasethebee.rtb

import io.github.pablocollantes.releasethebee.service.CollectorEvidence
import org.junit.Assert.*
import org.junit.Test

class StateWriteAcksTest {
    private fun evidence()=CollectorEvidence {100}.also {it.state("connecting");it.state("muted")}
    private fun channel(e:CollectorEvidence)=CaptureAcknowledgements(e::observed,e::settled)

    @Test fun `early audio starts capture but actual record ack still confirms pending record`() {
        val writes=StateWriteAcks();val e=evidence();val ack=channel(e)
        val after=e.settledCheckpoint()
        val record=writes.begin(RtbProtocol.STATE_RECORDING)
        // This is the early streaming observation. Starting the stream may clear
        // its handshake step, but must leave this separate ACK ticket alive.
        ack.observation(RtbProtocol.STATE_RECORDING)
        assertSame(record,writes.pending);assertFalse(e.confirms("record",after))
        val received=writes.take(record.generation)!!
        ack.observation(received.target);ack.settledWrite(received.target,true,RtbProtocol.STATE_MUTE)
        assertTrue(e.confirms("record",after));assertNull(writes.pending)
    }

    @Test fun `early audio then mute defers new write until old record ack and confirms only actual mute ack`() {
        val writes=StateWriteAcks();val e=evidence();val ack=channel(e)
        val after=e.settledCheckpoint();val record=writes.begin(RtbProtocol.STATE_RECORDING)
        ack.observation(RtbProtocol.STATE_RECORDING)
        val latestWanted=false
        // Intent can change while the write remains outstanding. A second state
        // write is forbidden until the current one is consumed or retired.
        assertThrows(IllegalStateException::class.java){writes.begin(RtbProtocol.STATE_MUTE)}
        ack.observation(RtbProtocol.STATE_MUTE) // old periodic GET is not an ACK
        assertSame(record,writes.pending);assertFalse(e.confirms("mute",after))
        val old=writes.take(record.generation)!!
        ack.observation(old.target);ack.settledWrite(old.target,latestWanted,RtbProtocol.STATE_MUTE)
        assertFalse(e.confirms("record",after));assertFalse(e.confirms("mute",after))
        val mute=writes.begin(RtbProtocol.STATE_MUTE)
        ack.observation(RtbProtocol.STATE_MUTE) // another generic observation
        assertFalse(e.confirms("mute",after))
        val current=writes.take(mute.generation)!!
        ack.observation(current.target);ack.settledWrite(current.target,latestWanted,RtbProtocol.STATE_MUTE)
        assertTrue(e.confirms("mute",after));assertFalse(e.confirms("record",after))
    }

    @Test fun `duplicate ack while idle and previous connection ack cannot renew proof`() {
        val writes=StateWriteAcks();val e=evidence();val ack=channel(e)
        val first=writes.begin(RtbProtocol.STATE_MUTE);val received=writes.take(first.generation)!!
        ack.observation(received.target);ack.settledWrite(received.target,false,RtbProtocol.STATE_MUTE)
        val settled=e.settledObservations
        assertNull(writes.take(first.generation));assertEquals(settled,e.settledObservations)
        writes.retire();val newer=writes.begin(RtbProtocol.STATE_MUTE)
        assertNull(writes.take(first.generation));assertSame(newer,writes.pending)
        assertFalse(e.confirms("mute",settled))
        assertEquals(newer,writes.take(newer.generation))
    }

    @Test fun `state write timeout retires ticket and recovery explicitly cancels unconfirmed recording`() {
        val writes=StateWriteAcks();val e=evidence();val ack=channel(e)
        val after=e.settledCheckpoint();val record=writes.begin(RtbProtocol.STATE_RECORDING)
        ack.observation(RtbProtocol.STATE_RECORDING) // audio, not confirmation
        val expired=writes.timeout(record)!!
        assertFalse(expired.recordOnRecovery);assertNull(writes.pending)
        assertFalse(e.confirms("record",after));assertNull(writes.take(record.generation))
        // Teardown/reconnect establishes a new GATT generation. Its cold Mute is
        // distinct from the old Record; a late old callback cannot consume it.
        val cold=writes.begin(RtbProtocol.STATE_MUTE)
        assertNull(writes.take(record.generation));assertSame(cold,writes.pending)
        assertNull(writes.timeout(record));assertSame(cold,writes.pending)
        val received=writes.take(cold.generation)!!
        ack.observation(received.target);ack.settledWrite(received.target,expired.recordOnRecovery,RtbProtocol.STATE_MUTE)
        assertTrue(e.confirms("mute",after));assertFalse(e.confirms("record",after))
    }

    @Test fun `mute timeout also retires the connection without claiming success`() {
        val writes=StateWriteAcks();val e=evidence();val ack=channel(e)
        val after=e.settledCheckpoint();val mute=writes.begin(RtbProtocol.STATE_MUTE)
        ack.observation(RtbProtocol.STATE_MUTE)
        assertFalse(e.confirms("mute",after))
        val expired=writes.timeout(mute)!!
        assertFalse(expired.recordOnRecovery);assertNull(writes.take(mute.generation))
        assertFalse(e.confirms("mute",after))
    }

    @Test fun `independent acknowledgement tracking is explicitly advertised`() {
        val status=evidence().message("ready",0,0,"connected",0,null)
        assertEquals("settled_write_ack",status.getString("command_confirmation"))
        assertEquals("independent_state_write",status.getString("command_ack_tracking"))
    }
}
