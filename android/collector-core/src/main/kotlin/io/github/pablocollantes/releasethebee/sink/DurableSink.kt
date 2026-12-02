package io.github.pablocollantes.releasethebee.sink

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.net.URI
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.concurrent.thread

/** Durable v2 delivery; WebSocket is metadata/control only. Audio is removed only
 * after the receiver reports a persisted matching offset or deletion tombstone. */
class DurableSink(
    private val url: String?,
    private val bearer: String?,
    private val outbox: DiskOutbox,
    private val status: () -> JSONObject,
    private val onStatus: (String) -> Unit,
    private val onEntry: (EntryPush) -> Unit,
    private val onCommand: (JSONObject) -> Unit,
    private val onStorageFailure: () -> Unit,
    private val client: OkHttpClient = OkHttpClient.Builder().connectTimeout(10,TimeUnit.SECONDS).readTimeout(15,TimeUnit.SECONDS).pingInterval(10,TimeUnit.SECONDS).build(),
    private val reconnectIntervalMs:Long = 10_000,
): AudioSink {
    companion object {
        fun validUrl(url:String):Boolean = runCatching {
            val u=URI(url)
            u.userInfo==null && u.fragment==null && u.query==null && (u.rawPath.isNullOrEmpty() || u.rawPath=="/") &&
                !u.host.isNullOrBlank() && ((u.scheme=="wss") || (u.scheme=="ws" && u.host in setOf("127.0.0.1","localhost","[::1]","::1")))
        }.getOrDefault(false)
    }
    @Volatile private var running=false
    @Volatile private var socket:WebSocket?=null
    @Volatile private var requestCall:okhttp3.Call?=null
    @Volatile private var socketOpen=false
    @Volatile var storageState="ready";private set
    @Volatile var deliveryState="waiting";private set
    private val acknowledged=AtomicLong()
    val acknowledgedBytes:Long get()=acknowledged.get()
    @Volatile var deliveryError:String?=null;private set
    private class DeliveryFailure(val kind:String):java.io.IOException(kind)
    private var worker:Thread?=null
    private var heartbeat:Thread?=null
    private val sessions=ArrayList<String>()
    private data class EndIntent(val reason:String,val discard:Boolean)
    private val pendingEnds=linkedMapOf<String,EndIntent>()
    class FinalizationPending:java.io.IOException("Recording end marker is awaiting durable storage")
    private val lock=Object()
    private val connectionLock=Object()
    private var socketGeneration=0L
    private var lastStatus:String?=null
    data class QueueSnapshot(val bytes:Long=0,val sessions:Int=0,val ownerDeleteRequired:Int=0,
        val parked:Int=0,val conflictsJson:String="[]",val recoveryPending:Int=0,val recoveryFailed:Int=0)
    @Volatile var queueSnapshot=QueueSnapshot();private set

    /** Storage workers publish one immutable view; UI/BLE telemetry never takes the queue lock. */
    private fun refreshQueueSnapshot() {
        queueSnapshot=QueueSnapshot(outbox.queuedBytes(),outbox.queuedSessions(),outbox.ownerDeleteRequiredCount(),
            outbox.parkedSessions(),outbox.conflicts().toString(),outbox.recoveryPendingSessions(),outbox.recoveryFailedSessions())
    }

    private fun connectedStatus():String {
        val current=queueSnapshot
        val conflicts=current.parked
        if(conflicts>0)return "connected; delivery review needed for $conflicts recording(s)"
        val review=current.ownerDeleteRequired
        return if(review>0) "connected; notebook deletion needed for $review recording(s)"
        else if(current.recoveryFailed>0) "connected; saved recording recovery needs review"
        else if(current.recoveryPending>0) "connected; recovering saved recordings"
        else if(current.bytes>0) "connected; audio awaiting acknowledgement" else "connected"
    }

    private fun publish(value:String,allowClosed:Boolean=false) {
        val changed=synchronized(connectionLock) {
            if((running || allowClosed) && lastStatus!=value) {lastStatus=value;true} else false
        }
        if(changed)onStatus(value)
    }

    override fun open() {
        check(!running);running=true
        refreshQueueSnapshot()
        worker=thread(name="freebee-durable",isDaemon=true) { loop() }
        heartbeat=thread(name="freebee-status",isDaemon=true) { while(running) {runCatching { sendControl(status()) };try {Thread.sleep(2000)} catch(_:InterruptedException) {break}} }
    }
    override fun sessionStart(s:SessionInfo)=synchronized(lock) {
        try {
            outbox.start(s)
            refreshQueueSnapshot()
            if(s.parentId==null) { sessions.clear() }
            sessions+=s.id
            if(socketOpen) publish(connectedStatus()) else if(url.isNullOrBlank()) publish("phone only; encrypted queue retained")
        } catch(_:Exception) { storageFailure() }
    }
    override fun audio(f:AudioFrame)=synchronized(lock) {
        val id=sessions.lastOrNull() ?: return@synchronized
        try { outbox.append(id,f);refreshQueueSnapshot() } catch(_:Exception) { storageFailure() }
    }
    override fun sessionEnd(s:SessionInfo,reason:String,discard:Boolean)=synchronized(lock) {
        val previous=pendingEnds[s.id]
        if(previous?.discard!=true || discard)pendingEnds[s.id]=EndIntent(reason,discard)
        // Ended audio must no longer be routed to this session, but the end
        // intent remains retryable until its persistence actually succeeds.
        sessions.remove(s.id)
        retryEndsLocked()
        Unit
    }
    override fun close() {
        synchronized(lock) {
            sessions.toList().forEach {id ->
                if(id !in pendingEnds)pendingEnds[id]=EndIntent("collector_stopped",false)
            }
            sessions.clear();retryEndsLocked()
        }
        running=false;requestCall?.cancel()
        synchronized(connectionLock) {socketGeneration++;socketOpen=false;val old=socket;socket=null;old?.cancel()}
        worker?.interrupt();worker?.join(2000);worker=null
        heartbeat?.interrupt();heartbeat?.join(1000);heartbeat=null
        publish("encrypted queue retained",allowClosed=true)
    }
    private fun retryEndsLocked() {
        pendingEnds.toMap().forEach {(id,end) ->
            try {outbox.finish(id,end.reason,end.discard);pendingEnds.remove(id);refreshQueueSnapshot()}
            catch(_:Exception) {storageFailure()}
        }
    }
    fun pendingFinalizations():Int=synchronized(lock) {pendingEnds.size}
    fun requireFinalized()=synchronized(lock) {
        retryEndsLocked()
        if(pendingEnds.isNotEmpty())throw FinalizationPending()
    }
    fun sendControl(message:JSONObject):Boolean = socket?.takeIf { socketOpen }?.send(message.toString())==true
    fun queuedBytes()=queueSnapshot.bytes
    fun queuedSessions()=queueSnapshot.sessions
    fun ownerDeleteRequiredCount()=queueSnapshot.ownerDeleteRequired
    fun parkedSessions()=queueSnapshot.parked
    fun conflicts()=org.json.JSONArray(queueSnapshot.conflictsJson)
    /** Queue retry is separate from microphone/link commands. A conflict identity
     * prevents a delayed retry from unblocking a later conflict on the same flight. */
    internal fun retryDelivery(message:JSONObject):JSONObject? {
        val id=message.optString("id");val session=message.optString("session_id");val conflict=message.optString("conflict_id")
        val pattern=Regex("[A-Za-z0-9_-]{1,64}")
        if(!pattern.matches(id) || !pattern.matches(session) || !pattern.matches(conflict))return null
        val result=JSONObject().put("type","delivery_retry_receipt").put("id",id).put("session_id",session).put("conflict_id",conflict)
        return try {
            val retry=outbox.retryConflict(session,conflict)
            result.put("state",if(retry)"acknowledged" else "failed").put("reason",if(retry)"retry_scheduled" else "stale_conflict")
        } catch(_:Exception) {
            storageFailure();result.put("state","failed").put("reason","storage_unavailable")
        }
    }
    private fun storageFailure() {val first=storageState=="ready";storageState=if(outbox.full()) "full" else "error";publish("encrypted phone storage needs attention; capture stopping");if(first)onStorageFailure()}

    private fun connectSocket() {
        val target=url ?: return
        require(validUrl(target) && !bearer.isNullOrBlank())
        val generation=synchronized(connectionLock) {
            socketOpen=false
            ++socketGeneration
        }
        publish("connecting")
        val created=client.newWebSocket(Request.Builder().url(target).header("Authorization","Bearer $bearer").build(),object:WebSocketListener() {
            // A callback from a cancelled/retired attempt cannot overwrite recovery.
            private fun current()=running && generation==socketGeneration
            override fun onOpen(ws:WebSocket,response:Response) {
                val accepted=synchronized(connectionLock) {
                    if(!current())false else {
                        socket=ws;socketOpen=true;deliveryState=if(queueSnapshot.bytes>0) "waiting" else "connected"
                        if(queueSnapshot.sessions==0)deliveryError=null
                        true
                    }
                }
                if(!accepted) {ws.cancel();return}
                outbox.retryParkedOnReconnect()
                refreshQueueSnapshot()
                if(!current() || socket!==ws)return
                // The authenticated upgrade proves receiver reachability, even when
                // there is no pending audio. It does not acknowledge any audio bytes.
                publish(connectedStatus())
                ws.send("{\"type\":\"hello\",\"protocol\":\"freebee-durable/2\",\"device\":null}")
                ws.send(status().toString())
            }
            override fun onMessage(ws:WebSocket,text:String) {
                synchronized(connectionLock) {if(!current() || socket!==ws || text.length>65536)return}
                val message=runCatching { JSONObject(text) }.getOrNull() ?: return
                when(message.optString("type")) {
                    "device_command" -> onCommand(message)
                    "delivery_retry" -> retryDelivery(message)?.let {sendControl(it)}
                    "entry" -> StreamProtocol.parseServerMessage(text)?.let { entry ->
                        if(entry.status=="deleted") runCatching { outbox.ownerDelete(entry.id) }.onFailure { storageFailure() }
                        onEntry(entry)
                    }
                }
            }
            private fun unavailable(ws:WebSocket,error:String="network") {
                val changed=synchronized(connectionLock) {
                    if(current()) {socketOpen=false;deliveryState="waiting";deliveryError=error;true} else false
                }
                if(changed)publish("unreachable; encrypted audio stays on phone")
            }
            override fun onClosed(ws:WebSocket,code:Int,reason:String) {unavailable(ws)}
            override fun onClosing(ws:WebSocket,code:Int,reason:String) {unavailable(ws);ws.close(1000,null)}
            override fun onFailure(ws:WebSocket,t:Throwable,response:Response?) {unavailable(ws,when(response?.code) {401,403 -> "authentication";in 500..599 -> "server";null -> "network";else -> "http"})}
        })
        synchronized(connectionLock) {
            if(running && generation==socketGeneration) socket=created else created.cancel()
        }
    }
    private fun ingest(batch:DiskOutbox.Batch) {
        val base=URI(url!!)
        val scheme=if(base.scheme=="wss") "https" else "http"
        val endpoint=URI(scheme,null,base.host,base.port,"/freebee/api/ingest",null,null).toString()
        val body=batch.encodedBody.toRequestBody("application/json".toMediaType())
        val call=client.newCall(Request.Builder().url(endpoint).header("Authorization","Bearer $bearer").post(body).build())
        requestCall=call
        call.execute().use { response ->
            if(response.code in setOf(401,403))throw DeliveryFailure("authentication")
            if(response.code>=500)throw DeliveryFailure("server")
            if(!response.isSuccessful && response.code!=409)throw DeliveryFailure("http")
            val input=response.body?.byteStream() ?: throw DeliveryFailure("invalid_ack")
            val bytes=java.io.ByteArrayOutputStream()
            val buffer=ByteArray(2048)
            while(bytes.size()<=16384) {val n=input.read(buffer,0,minOf(buffer.size,16385-bytes.size()));if(n<0)break;bytes.write(buffer,0,n)}
            require(bytes.size()<=16384)
            val raw=bytes.toString(Charsets.UTF_8.name())
            val ack=JSONObject(raw)
            if(response.code==409 && batch.discard && ack.optString("error")=="recording_finalized" && ack.optBoolean("owner_delete_required",false)) {
                outbox.parkOwnerDeletion(batch)
                deliveryState="connected";deliveryError=null
                return
            }
            if(response.code==409 && ack.optString("error") in setOf("session_conflict","offset_conflict")) {
                try {outbox.parkConflict(batch,ack.getString("error"))} catch(error:Exception) {storageFailure();throw error}
                deliveryState="connected";deliveryError=null
                return
            }
            if(!response.isSuccessful) throw DeliveryFailure("http")
            val next=ack.getLong("next_offset")
            val finalized=ack.optBoolean("finalized",false)
            val deleted=ack.optBoolean("deleted",false)
            // The queue owns one bounded slow-verification lane across service
            // lifetimes. A large old final receipt must not stop this worker from
            // delivering a new short recording. Its frozen request remains until
            // the normal source/receipt gate actually commits.
            if(outbox.acknowledgeInBackgroundIfLarge(batch,next,finalized,deleted,raw) {success,advanced ->
                if(success)acknowledged.addAndGet(advanced)
                // Failure quarantines only that queue ID; it cannot turn a valid
                // new capture into a global storage failure.
                runCatching {
                    refreshQueueSnapshot()
                    if(running && socketOpen)publish(connectedStatus())
                }
            }) {
                deliveryState="connected";deliveryError=null
                return
            }
            try {
                acknowledged.addAndGet(outbox.acknowledge(batch,next,finalized,deleted,raw))
            } catch(error:java.io.IOException) {storageFailure();throw error}
            deliveryState="connected";deliveryError=null
            if(storageState!="ready" && !outbox.full()) storageState="ready"
        }
    }
    private fun loop() {
        var nextSocket=0L;var retry=1000L
        while(running) {
            try {
                val now=System.nanoTime()/1_000_000
                if(!url.isNullOrBlank() && !socketOpen && now>=nextSocket) {socket?.cancel();connectSocket();nextSocket=now+reconnectIntervalMs}
                requireFinalized()
                val batch=outbox.nextBatch()
                if(batch!=null && !url.isNullOrBlank()) {
                    ingest(batch);retry=1000
                    publish(connectedStatus())
                } else Thread.sleep(100)
            } catch(_:InterruptedException) {break}
            catch(error:Exception) {
                deliveryError=when(error) {
                    is DeliveryFailure -> error.kind
                    is org.json.JSONException,is IllegalArgumentException -> "invalid_ack"
                    else -> "network"
                }
                deliveryState="waiting"
                publish(if(socketOpen) connectedStatus() else "unreachable; encrypted audio stays on phone")
                try {Thread.sleep(retry)} catch(_:InterruptedException) {break}
                retry=(retry*2).coerceAtMost(30_000)
            } finally {runCatching {refreshQueueSnapshot();if(socketOpen)publish(connectedStatus())}}
        }
        synchronized(connectionLock) {socketGeneration++;socket?.cancel();socketOpen=false}
    }
}
