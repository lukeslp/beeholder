package io.github.pablocollantes.releasethebee.sink

import okhttp3.OkHttpClient
import okhttp3.WebSocketListener
import okhttp3.WebSocket
import okhttp3.Response
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.Dispatcher
import okhttp3.mockwebserver.RecordedRequest
import okhttp3.mockwebserver.MockResponse
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger
import javax.crypto.KeyGenerator

class DurableSinkTest {
    @get:Rule val temp=TemporaryFolder()
    private fun queue()=DiskOutbox(temp.newFolder(),KeyGenerator.getInstance("AES").apply{init(256)}.generateKey())
    private fun metadata()=JSONObject().put("type","device_status").put("version",2)

    @Test fun `published queue telemetry never waits for a disk held queue monitor`() {
        val q=queue();val sink=DurableSink(null,null,q,::metadata,{},{},{},{})
        val entered=CountDownLatch(1);val release=CountDownLatch(1)
        val pool=java.util.concurrent.Executors.newFixedThreadPool(2)
        try {
            sink.open()
            val storage=pool.submit {synchronized(q) {entered.countDown();check(release.await(5,TimeUnit.SECONDS))}}
            assertTrue(entered.await(5,TimeUnit.SECONDS))
            val status=pool.submit<Long> {
                assertEquals(0,sink.queuedSessions());assertEquals(0,sink.ownerDeleteRequiredCount())
                assertEquals(0,sink.parkedSessions());assertEquals(0,sink.conflicts().length())
                sink.queuedBytes()
            }
            assertEquals(0L,status.get(500,TimeUnit.MILLISECONDS).toLong())
            release.countDown();storage.get(5,TimeUnit.SECONDS)
        } finally {release.countDown();sink.close();pool.shutdownNow()}
    }

    @Test fun `delivery retries preserve persisted audio and only matching ack removes it`() {
        val server=MockWebServer();val tries=AtomicInteger();val completed=CountDownLatch(1);val statusSeen=CountDownLatch(1)
        server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest):MockResponse {
                if(request.path=="/")return MockResponse().withWebSocketUpgrade(object:WebSocketListener(){
                    override fun onMessage(ws:WebSocket,text:String){if(JSONObject(text).optString("type")=="device_status")statusSeen.countDown()}
                })
                assertEquals("Bearer synthetic-collector-for-tests",request.getHeader("Authorization"))
                val body=JSONObject(request.body.readUtf8())
                if(tries.incrementAndGet()==1)return MockResponse().setResponseCode(503)
                val frames=body.getJSONArray("frames");var offset=body.getLong("offset")
                for(i in 0 until frames.length())offset+=java.util.Base64.getDecoder().decode(frames.getJSONObject(i).getString("data")).size
                if(body.getBoolean("final"))completed.countDown()
                return MockResponse().setBody(JSONObject().put("next_offset",offset).put("finalized",body.getBoolean("final")).toString())
            }
        }
        server.start()
        val q=queue();q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(31,1234,"fixture audio".toByteArray()));q.finish("sample","muted")
        val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic-collector-for-tests",q,::metadata,{}, {}, {}, {},client)
        try {
            sink.open();assertTrue(statusSeen.await(5,TimeUnit.SECONDS));assertTrue(completed.await(7,TimeUnit.SECONDS))
            val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(3)
            while(q.queuedSessions()>0 && System.nanoTime()<until)Thread.sleep(10)
            assertEquals(0,q.queuedBytes());assertEquals(0,q.queuedSessions());assertTrue(tries.get()>=2)
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }
    @Test fun `bad acknowledgement never deletes audio and secure URL validation rejects exposure`() {
        val server=MockWebServer();server.dispatcher=object:Dispatcher(){override fun dispatch(r:RecordedRequest)=
            if(r.path=="/")MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
            else MockResponse().setBody("{\"next_offset\":999,\"finalized\":true}")}
        server.start();val q=queue();q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(1,1,byteArrayOf(1,2)));q.finish("sample","muted")
        val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{}, {}, {}, {},client)
        try {sink.open();Thread.sleep(600);assertEquals(2,q.queuedBytes())}
        finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
        assertTrue(DurableSink.validUrl("wss://private.example/"));assertTrue(DurableSink.validUrl("ws://127.0.0.1:8740/"))
        assertFalse(DurableSink.validUrl("ws://192.168.1.20:8740/"));assertFalse(DurableSink.validUrl("wss://user:secret@private.example/"))
        assertFalse(DurableSink.validUrl("wss://private.example/?token=bad"));assertFalse(DurableSink.validUrl("https://private.example/"))
    }
    @Test fun `receiver recovery clears prior error even with no queued audio`() {
        val server=MockWebServer();val attempts=AtomicInteger();val recovered=CountDownLatch(1)
        val statuses=java.util.concurrent.CopyOnWriteArrayList<String>()
        server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest):MockResponse {
                assertEquals("/",request.path)
                if(attempts.incrementAndGet()==1)return MockResponse().setResponseCode(503)
                return MockResponse().withWebSocketUpgrade(object:WebSocketListener(){
                    override fun onMessage(ws:WebSocket,text:String) {
                        if(JSONObject(text).optString("type")=="device_status") recovered.countDown()
                    }
                })
            }
        }
        server.start();val q=queue();val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{statuses+=it}, {}, {}, {},client,100)
        try {
            sink.open();assertTrue(recovered.await(5,TimeUnit.SECONDS))
            assertTrue(statuses.any {it.startsWith("unreachable")})
            assertEquals("connected",statuses.last())
            assertEquals("connected",sink.deliveryState)
            assertEquals(0,sink.acknowledgedBytes)
            assertEquals(0,q.queuedSessions())
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
        assertEquals("encrypted queue retained",statuses.last())
    }

    @Test fun `reachable control channel does not claim unacknowledged audio delivered`() {
        val server=MockWebServer();val failed=CountDownLatch(1)
        server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest)=if(request.path=="/")MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
            else {failed.countDown();MockResponse().setResponseCode(503)}
        }
        server.start();val q=queue();q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(1,1,byteArrayOf(1,2)))
        val statuses=java.util.concurrent.CopyOnWriteArrayList<String>();val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{statuses+=it},{},{},{},client)
        try {
            sink.open();assertTrue(failed.await(5,TimeUnit.SECONDS));Thread.sleep(200)
            assertEquals(2,q.queuedBytes());assertEquals(0,sink.acknowledgedBytes)
            assertEquals("connected; audio awaiting acknowledgement",statuses.last())
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }

    @Test fun `lost response while capture grows retries identical request and counts bytes once`() {
        val server=MockWebServer();val firstSeen=CountDownLatch(1);val posts=AtomicInteger()
        val frozen=java.util.concurrent.atomic.AtomicReference<String>();val committed=AtomicInteger()
        server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest):MockResponse {
                if(request.path=="/")return MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
                val raw=request.body.readUtf8();val body=JSONObject(raw);val n=posts.incrementAndGet()
                val frames=body.getJSONArray("frames");var next=body.getLong("offset")
                for(i in 0 until frames.length())next+=java.util.Base64.getDecoder().decode(frames.getJSONObject(i).getString("data")).size
                if(n==1) {frozen.set(raw);committed.addAndGet(next.toInt());firstSeen.countDown()}
                else if(body.getLong("offset")==0L && raw!=frozen.get()) return MockResponse().setResponseCode(409)
                else if(body.getLong("offset")>0)committed.addAndGet((next-body.getLong("offset")).toInt())
                val reply=MockResponse().setBody(JSONObject().put("next_offset",next).put("finalized",body.getBoolean("final")).toString())
                return if(n==1)reply.setBodyDelay(700,TimeUnit.MILLISECONDS) else reply
            }
        }
        server.start();val q=queue();q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(31,1,byteArrayOf(1)))
        val client=OkHttpClient.Builder().readTimeout(150,TimeUnit.MILLISECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{},{},{},{},client)
        try {
            sink.open();assertTrue(firstSeen.await(5,TimeUnit.SECONDS))
            q.append("sample",AudioFrame(62,2,byteArrayOf(2)));q.finish("sample","muted")
            val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(8)
            while((q.queuedSessions()>0 || sink.acknowledgedBytes<2) && System.nanoTime()<until)Thread.sleep(10)
            assertEquals(0,q.queuedSessions());assertTrue(posts.get()>=3)
            assertEquals(2,committed.get());assertEquals(2,sink.acknowledgedBytes)
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }
    @Test fun `receiver deletion acknowledgement does not count discarded request bytes as delivered`() {
        val server=MockWebServer();server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest)=if(request.path=="/")MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
            else MockResponse().setBody("{\"next_offset\":0,\"finalized\":true,\"deleted\":true}")
        }
        server.start();val q=queue();q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(1,1,byteArrayOf(1,2)));q.finish("sample","muted")
        val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{},{},{},{},client)
        try {
            sink.open();val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(5)
            while(q.queuedSessions()>0 && System.nanoTime()<until)Thread.sleep(10)
            assertEquals(0,q.queuedSessions());assertEquals(0,sink.acknowledgedBytes)
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }

    @Test fun `finalized discard conflict parks metadata while other uploads continue then owner deletion clears it`() {
        val server=MockWebServer();val ownerDeleted=java.util.concurrent.atomic.AtomicBoolean(false)
        val otherReceived=CountDownLatch(1);val clock=java.util.concurrent.atomic.AtomicLong(0)
        server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest):MockResponse {
                if(request.path=="/")return MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
                val body=JSONObject(request.body.readUtf8());val id=body.getJSONObject("session").getString("id")
                if(id=="parked") {
                    assertTrue(body.getBoolean("discard"));assertEquals(0,body.getJSONArray("frames").length())
                    return if(ownerDeleted.get())MockResponse().setBody("{\"next_offset\":0,\"finalized\":true,\"deleted\":true}")
                    else MockResponse().setResponseCode(409).setBody("{\"error\":\"recording_finalized\",\"owner_delete_required\":true}")
                }
                assertEquals("other",id)
                val frames=body.getJSONArray("frames");var next=body.getLong("offset")
                for(i in 0 until frames.length())next+=java.util.Base64.getDecoder().decode(frames.getJSONObject(i).getString("data")).size
                if(body.getBoolean("final"))otherReceived.countDown()
                return MockResponse().setBody(JSONObject().put("next_offset",next).put("finalized",body.getBoolean("final")).put("deleted",false).toString())
            }
        }
        server.start();val q=DiskOutbox(temp.newFolder(),KeyGenerator.getInstance("AES").apply{init(256)}.generateKey(),clock={clock.get()})
        q.start(SessionInfo("parked","synthetic",1000));q.append("parked",AudioFrame(1,1,byteArrayOf(1)));q.finish("parked","deleted",true)
        val statuses=java.util.concurrent.CopyOnWriteArrayList<String>();val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{statuses+=it},{},{},{},client)
        try {
            sink.open();val parkedUntil=System.nanoTime()+TimeUnit.SECONDS.toNanos(5)
            while(q.ownerDeleteRequiredCount()==0 && System.nanoTime()<parkedUntil)Thread.sleep(10)
            assertEquals(1,q.ownerDeleteRequiredCount());assertEquals(0,q.queuedBytes())
            q.start(SessionInfo("other","synthetic",1001));q.append("other",AudioFrame(2,2,byteArrayOf(2)));q.finish("other","muted")
            assertTrue(otherReceived.await(5,TimeUnit.SECONDS))
            val until=System.nanoTime()+TimeUnit.SECONDS.toNanos(5)
            while((q.queuedSessions()>1 || sink.acknowledgedBytes<1) && System.nanoTime()<until)Thread.sleep(10)
            assertEquals(1,q.queuedSessions());assertEquals(1,sink.acknowledgedBytes)
            assertEquals("connected",sink.deliveryState)
            assertTrue(statuses.last().startsWith("connected; notebook deletion"))
            ownerDeleted.set(true);clock.set(30_001)
            val clearedUntil=System.nanoTime()+TimeUnit.SECONDS.toNanos(5)
            while(q.queuedSessions()>0 && System.nanoTime()<clearedUntil)Thread.sleep(10)
            assertEquals(0,q.queuedSessions());assertEquals(0,q.ownerDeleteRequiredCount())
            assertEquals(1,sink.acknowledgedBytes)
        } finally {sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }

    @Test fun `audio request cannot begin before frozen request directory commit returns`() {
        val staged=CountDownLatch(1);val release=CountDownLatch(1);val received=CountDownLatch(1)
        val intercept=java.util.concurrent.atomic.AtomicBoolean(true)
        val q=DiskOutbox(temp.newFolder(),KeyGenerator.getInstance("AES").apply{init(256)}.generateKey(),syncDirectory={ changed ->
            if(java.io.File(changed,"flight.enc").exists() && intercept.getAndSet(false)) {
                staged.countDown();check(release.await(5,TimeUnit.SECONDS))
            }
        })
        q.start(SessionInfo("sample","synthetic",1000));q.append("sample",AudioFrame(1,1,byteArrayOf(1)));q.finish("sample","muted")
        val server=MockWebServer();server.dispatcher=object:Dispatcher() {
            override fun dispatch(request:RecordedRequest)=if(request.path=="/")MockResponse().withWebSocketUpgrade(object:WebSocketListener(){})
            else {received.countDown();MockResponse().setBody("{\"next_offset\":1,\"finalized\":true,\"deleted\":false}")}
        }
        server.start();val client=OkHttpClient.Builder().readTimeout(2,TimeUnit.SECONDS).build()
        val sink=DurableSink(server.url("/").toString().replace("http:","ws:"),"synthetic",q,::metadata,{},{},{},{},client)
        try {
            sink.open();assertTrue(staged.await(5,TimeUnit.SECONDS))
            assertFalse(received.await(150,TimeUnit.MILLISECONDS))
            release.countDown();assertTrue(received.await(5,TimeUnit.SECONDS))
        } finally {release.countDown();sink.close();client.dispatcher.executorService.shutdown();client.connectionPool.evictAll();server.shutdown()}
    }

}
