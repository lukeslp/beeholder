package io.github.pablocollantes.releasethebee.service
import org.junit.Assert.*
import org.junit.Test

class CollectorEvidenceTest {
    @Test fun `heartbeats never renew capture acknowledgements`() {
        var time=0L;val e=CollectorEvidence {time}
        e.state("connecting");e.state("muted")
        assertEquals("unknown",e.capture())
        val before=e.observations;e.observed(0);assertTrue(e.observations>before);assertEquals("muted",e.capture())
        time=16_000
        val pulse=e.message("ready",1,1,"connected",0,null)
        assertEquals("unknown",pulse.getJSONObject("ble").getString("capture"))
        assertEquals(16000,pulse.getJSONObject("ble").getLong("ack_age_ms"))
        e.observed(0);assertEquals("muted",e.capture())
    }
    @Test fun `a new BLE generation drops old state and unsupported sleep stays unknown`() {
        val e=CollectorEvidence {100}
        e.state("connecting");e.observed(1);e.state("streaming")
        assertEquals("recording",e.capture());val old=e.generation
        e.state("waiting");assertEquals("unknown",e.capture())
        e.state("connecting");assertEquals(old+1,e.generation)
        e.state("muted");e.observed(4);assertEquals("unknown",e.capture())
    }
    @Test fun `pending owner deletion is content free delivery metadata`() {
        val e=CollectorEvidence {0}
        assertEquals(2,e.message("ready",0,2,"connected",1,null,2).getJSONObject("delivery").getInt("owner_delete_required"))
    }

    @Test fun `conflict metadata is additive bounded and preserves delivery state vocabulary`() {
        val e=CollectorEvidence {0}
        val rows=org.json.JSONArray().put(org.json.JSONObject().put("session_id","synthetic").put("conflict_id","fixture"))
        val status=e.message("ready",2,18,"connected",4,null,0,18,rows,"authentication")
        assertEquals("durable_session_parking",status.getString("delivery_conflicts"))
        val delivery=status.getJSONObject("delivery")
        assertEquals("connected",delivery.getString("state"));assertEquals(18,delivery.getInt("parked_sessions"))
        assertTrue(delivery.getBoolean("conflicts_truncated"));assertEquals("authentication",delivery.getString("error"))
        assertEquals(1,delivery.getJSONArray("conflicts").length())
    }

}
