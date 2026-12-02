package io.github.pablocollantes.releasethebee.sink

import okhttp3.OkHttpClient
import okhttp3.WebSocketListener
import okhttp3.WebSocket
import okhttp3.Response
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.SocketPolicy
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference
import javax.crypto.KeyGenerator

class ConflictDeliveryTest {
    @get:Rule val temp=TemporaryFolder()
    private fun queue()=DiskOutbox(temp.newFolder(),KeyGenerator.getInstance("AES").apply{init(256)}.generateKey())
    private fun record(q:DiskOutbox,id:String,started:Long) {
        q.start(SessionInfo(id,"synthetic",started));q.append(id,AudioFrame(1,1,byteArrayOf(1,2)));q.finish(id,"muted")
    }
    private fun await(predicate:()->Boolean) {
        val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(5)
        while(!predicate() && System.nanoTime()<until)Thread.sleep(10)
        assertTrue(predicate())
    }

    @Test fun `allowlisted conflicts permit other sessions and authenticated explicit retry replays exact body`() {
        for(reason in listOf("session_conflict","offset_conflict")) {
            val server=MockWebServer();val count=AtomicInteger();val allowed=AtomicBoolean(false)
            val socket=AtomicReference<WebSocket>();val receipt=AtomicReference<JSONObject>();val received=CountDownLatch(1)
            val bodies=java.util.concurrent.CopyOnWriteArrayList<String>()
            server.dispatcher=object:Dispatcher() {
                override fun dispatch(request:RecordedRequest):MockResponse {
                    if(request.path=="/")return MockResponse().withWebSocketUpgrade(object:WebSocketListener(){
                        override fun onOpen(ws:WebSocket,response:Response) {socket.set(ws)}
                        override fun onMessage(ws:WebSocket,text:String) {
                            val message=JSONObject(text)
                            if(message.optString("type")=="delivery_retry_receipt") {receipt.set(message);received.countDown()}
                        }
                    })
                    val raw=request.body.readUtf8();val body=JSONObject(raw)
                    if(body.getJSONObject("session").getString("id")=="parked") {
                        bodies+=raw;count.incrementAndGet()
                        if(!allowed.get())return MockResponse().setResponseCode(409).setBody(JSONObject().put("error",reason).toString())
                    }
                    return MockResponse().setBody("{\"next_offset\":2,\"finalized\":true}")
                }
            }
            server.start();val q=queue();record(q,"parked",1);record(q,"other",2)
            val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
            val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,
                {JSONObject().put("type","device_status")},{},{},{error("retry must not route as hardware command")},{},client)
            try {
                sink.open();await {q.parkedSessions()==1 && q.queuedSessions()==1 && sink.acknowledgedBytes==2L && socket.get()!=null}
                q.retryParkedOnReconnect();Thread.sleep(1150)
                assertEquals(1,count.get());assertEquals(2,q.queuedBytes());assertEquals("connected",sink.deliveryState);assertNull(sink.deliveryError)
                val token=q.conflicts().getJSONObject(0).getString("conflict_id")
                allowed.set(true)
                socket.get().send(JSONObject().put("type","delivery_retry").put("id","retry_1").put("session_id","parked").put("conflict_id",token).toString())
                assertTrue(received.await(5,TimeUnit.SECONDS));assertEquals("acknowledged",receipt.get().getString("state"))
                assertEquals("retry_1",receipt.get().getString("id"));assertEquals("parked",receipt.get().getString("session_id"))
                assertEquals(token,receipt.get().getString("conflict_id"));assertEquals("retry_scheduled",receipt.get().getString("reason"))
                await {q.queuedSessions()==0 && sink.acknowledgedBytes==4L}
                assertEquals(2,count.get());assertEquals(bodies[0],bodies[1]);assertEquals(0,q.parkedSessions())
            } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
        }
    }

    @Test fun `global authentication server network invalid ack and unknown conflict failures never park sessions`() {
        val cases=listOf(
            "authentication" to MockResponse().setResponseCode(401),
            "authentication" to MockResponse().setResponseCode(403),
            "server" to MockResponse().setResponseCode(503),
            "network" to MockResponse().setSocketPolicy(SocketPolicy.DISCONNECT_AFTER_REQUEST),
            "invalid_ack" to MockResponse().setBody("not-json"),
            "invalid_ack" to MockResponse().setBody("{\"next_offset\":999,\"finalized\":true}"),
            "http" to MockResponse().setResponseCode(409).setBody("{\"error\":\"unrecognized_conflict\"}")
        )
        for((error,response) in cases) {
            val server=MockWebServer();server.dispatcher=object:Dispatcher() {
                override fun dispatch(request:RecordedRequest)=if(request.path=="/")MockResponse().withWebSocketUpgrade(object:WebSocketListener(){}) else response
            }
            server.start();val q=queue();record(q,"sample",1);val frozen=q.nextBatch()!!
            val client=OkHttpClient.Builder().readTimeout(500,TimeUnit.MILLISECONDS).retryOnConnectionFailure(false).build()
            val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,{JSONObject()},{},{},{},{},client)
            try {
                sink.open();await {sink.deliveryError==error}
                assertEquals("waiting",sink.deliveryState);assertEquals(0,q.parkedSessions());assertEquals(2,q.queuedBytes())
                assertEquals(0,sink.acknowledgedBytes);assertEquals(frozen.encodedBody,q.nextBatch()!!.encodedBody)
            } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
        }
    }
}
