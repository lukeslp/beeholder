package io.github.pablocollantes.releasethebee.service

import org.json.JSONObject
import java.util.UUID

/** Hardware acknowledgement age uses the monotonic clock. Heartbeats never reset it. */
class CollectorEvidence(private val clock:()->Long={System.nanoTime()/1_000_000}) {
    val collectorId=UUID.randomUUID().toString()
    var generation=0L;private set
    private var sequence=0L
    var observations=0L;private set
    var settledObservations=0L;private set
    private var settledCapture="unknown"
    private var settledGeneration=-1L
    private var settledAt:Long?=null
    private var state="stopped"
    private var capture="unknown"
    private var ack:Long?=null
    @Synchronized fun state(next:String) {
        if(next=="connecting" && state!="connecting") generation++
        state=next
        if(next !in setOf("muted","streaming","paused")) {capture="unknown";ack=null}
    }
    @Synchronized fun observed(value:Int) {observations++;capture=when(value){0->"muted";1->"recording";else->"unknown"};ack=if(capture=="unknown") null else clock()}
    @Synchronized fun settled(value:Int) {
        val result=when(value){0->"muted";1->"recording";else->"unknown"}
        if(result=="unknown" || capture()!=result)return
        settledObservations++;settledCapture=result;settledGeneration=generation;settledAt=clock()
    }
    @Synchronized fun settledCheckpoint()=settledObservations
    @Synchronized fun confirms(action:String,afterSettled:Long):Boolean {
        val expected=when(action){"record"->"recording";"mute","connect"->"muted";else->return false}
        return settledObservations>afterSettled && settledGeneration==generation && settledCapture==expected && settledAt?.let {clock()-it<=15_000}==true && capture()==expected
    }
    @Synchronized fun capture()=if(ack!=null && clock()-ack!!<=15_000) capture else "unknown"
    @Synchronized fun message(storageState:String,bytes:Long,sessions:Int,delivery:String,acknowledged:Long,session:String?,ownerDeleteRequired:Int=0,parkedSessions:Int=0,conflicts:org.json.JSONArray=org.json.JSONArray(),deliveryError:String?=null):JSONObject = JSONObject()
        .put("type","device_status").put("version",2).put("delivery_conflicts","durable_session_parking").put("command_confirmation","settled_write_ack").put("command_ack_tracking","independent_state_write").put("connection_cancellation","retired_link_epoch").put("collector_id",collectorId).put("generation",generation).put("sequence",++sequence).put("sent_at_ms",System.currentTimeMillis())
        .put("ble",JSONObject().put("state",state).put("capture",capture()).put("ack_age_ms",ack?.let { clock()-it } ?: JSONObject.NULL))
        .put("storage",JSONObject().put("state",storageState).put("encrypted",true).put("queued_bytes",bytes).put("queued_sessions",sessions))
        .put("delivery",JSONObject().put("state",delivery).put("acknowledged_bytes",acknowledged).put("owner_delete_required",ownerDeleteRequired).put("parked_sessions",parkedSessions).put("conflicts",conflicts).put("conflicts_truncated",parkedSessions>conflicts.length()).put("error",deliveryError ?: JSONObject.NULL)).put("recording_session",session ?: JSONObject.NULL)
}
